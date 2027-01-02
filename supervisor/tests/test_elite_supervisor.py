import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import elite_supervisor as supervisor


class EliteSupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.active = self.root / "version" / "v5.10.7.6"
        self.active.mkdir(parents=True)
        (self.root / "current").symlink_to(self.active, target_is_directory=True)
        old = self.root / "version" / "v5.10.7.3"
        old.mkdir(parents=True)
        (self.root / ".env").write_text("DB_PATH=../v5.10.7.3/paper_trading.sqlite3\n", encoding="utf-8")
        # dashboard resolves a relative DB_PATH against the active version directory.
        self.paper_path = self.active / ".." / "v5.10.7.3" / "paper_trading.sqlite3"
        self.paper_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.paper_path)
        con.executescript("""
            CREATE TABLE trades(entry_build_version TEXT, exit_ts TEXT, pnl REAL);
            INSERT INTO trades VALUES('5.10.7.6','2026-12-29T00:00:00+00:00',2.0);
            CREATE TABLE state(qty REAL);
            INSERT INTO state VALUES(0);
            CREATE TABLE market_mtf_decision_snapshots(
              app_version TEXT, timeframe TEXT, decision_candle_close_ms INTEGER, source_candle_close_ms INTEGER, recorded_at TEXT,
              status TEXT, source_lag_minutes REAL, gate_passed INTEGER
            );
            INSERT INTO market_mtf_decision_snapshots VALUES(
              '5.10.7.6','1h',1798502400000,1798502400000,'2026-12-29T00:00:00+00:00','OK',0,1
            );
        """)
        con.close()
        self.forward_path = self.root / "strategies" / "forward_paper.sqlite3"
        self.forward_path.parent.mkdir(parents=True)
        con = sqlite3.connect(self.forward_path)
        con.execute("CREATE TABLE strategy_positions(strategy_key TEXT,status TEXT,pnl_usdt REAL,exit_ts TEXT)")
        con.execute("INSERT INTO strategy_positions VALUES('CURRENT_GATE','CLOSED',-1,'2026-12-29T00:00:00+00:00')")
        con.commit()
        con.close()
        self.monitor_path = self.root / "monitoring_history.sqlite3"
        con = sqlite3.connect(self.monitor_path)
        con.execute("CREATE TABLE monitor_samples(ts REAL,dashboard_pid INTEGER,bot_pid INTEGER,scan_last_at TEXT,scan_scanned INTEGER,scan_universe INTEGER,scan_api_errors INTEGER,monitor_error TEXT)")
        con.execute("INSERT INTO monitor_samples VALUES(1798502520,100,101,'2026-12-29T00:02:00+00:00',4,4,0,NULL)")
        con.commit()
        con.close()
        (self.active / "market_scan_status.json").write_text(json.dumps({
            "updated_at": "2026-12-29T00:02:00+00:00", "scanned_symbols": 4,
            "total_symbols": 4, "cycle_complete": True,
        }), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_report_flags_version_db_mismatch_and_keeps_metrics_version_scoped(self):
        now = datetime(2026, 12, 29, 0, 2, 30, tzinfo=timezone.utc)
        with patch.object(supervisor, "_service_state", return_value="active"):
            report = supervisor.collect_report(self.root, now)
        self.assertEqual(report["active_version"], "5.10.7.6")
        self.assertEqual(report["paper"]["active_version_closed_trades"], 1)
        self.assertEqual(report["paper"]["active_version_realized_pnl_usdt"], 2.0)
        self.assertTrue(any("PAPER DB" in item["message"] for item in report["checks"]))
        self.assertEqual(report["paper"]["active_version_mtf_24h"]["non_ok"], 0)

    def test_sqlite_connection_is_query_only(self):
        con = supervisor._readonly_db(self.forward_path)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM strategy_positions")
        finally:
            con.close()

    def test_report_writer_emits_markdown_and_json(self):
        result = {"overall": "OK", "generated_at": "now", "active_version": "5.10.7.6", "checks": []}
        json_path, md_path = supervisor.write_report(result, self.root)
        self.assertTrue(json_path.exists())
        self.assertIn("Elite Supervisor", md_path.read_text(encoding="utf-8"))
        history = self.root / "supervisor" / "reports" / "position_watch_history.jsonl"
        self.assertEqual(len(history.read_text(encoding="utf-8").splitlines()), 1)

    def test_open_position_report_uses_mark_price_and_flags_countertrend(self):
        path = self.root / "position_watch.sqlite3"
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE state(
              symbol TEXT,qty REAL,entry REAL,stop REAL,target REAL,margin REAL,
              leverage REAL,direction TEXT,entry_fee REAL,entry_ts TEXT,exit_policy TEXT,
              exit_be_triggered INTEGER,exit_trailing_active INTEGER
            );
            INSERT INTO state VALUES(
              'TESTUSDT',2,100,103,NULL,20,10,'SHORT',0.11,
              '2026-12-29T00:00:00+00:00','BE_TRAIL_3STAGE_V1',0,0
            );
            CREATE TABLE position_risk(
              symbol TEXT,updated_at TEXT,mark_price REAL,liquidation_price REAL,
              distance_pct REAL,status TEXT
            );
            INSERT INTO position_risk VALUES(
              'TESTUSDT','2026-12-29T00:04:30+00:00',101,110,8.9,'SAFE'
            );
            CREATE TABLE market_snapshots(
              ts TEXT,symbol TEXT,price REAL,ema20 REAL,ema50 REAL,ema200 REAL,
              rsi REAL,adx REAL,macd_hist REAL,atr REAL,volume_ratio REAL,action TEXT,gate_passed INTEGER
            );
            INSERT INTO market_snapshots VALUES(
              '2026-12-29T00:04:00+00:00','TESTUSDT',101,100,99,98,
              55,20,0.2,1,1,'HOLD',0
            );
            CREATE TABLE trade_ohlc_bars(symbol TEXT,candle_ts TEXT,open REAL,high REAL,low REAL,close REAL);
            INSERT INTO trade_ohlc_bars VALUES('TESTUSDT','2026-12-29T00:00:00+00:00',100,101,99,101);
            CREATE TABLE market_candles(symbol TEXT,candle_ts TEXT,open REAL,high REAL,low REAL,close REAL);
            INSERT INTO market_candles VALUES('TESTUSDT','2026-12-29T00:15:00+00:00',101,102,100,102);
            CREATE TABLE market_mtf_candles(
              symbol TEXT,timeframe TEXT,candle_open_ms INTEGER,candle_close_ms INTEGER,
              open REAL,high REAL,low REAL,close REAL,volume REAL,first_seen_ts TEXT
            );
            INSERT INTO market_mtf_candles VALUES(
              'TESTUSDT','1h',1798498800000,1798502399999,100,102,99,101,1000,
              '2026-12-29T00:00:01+00:00'
            );
        """)
        con.commit()
        con.close()

        now = datetime(2026, 12, 29, 0, 5, 0, tzinfo=timezone.utc)
        metrics = supervisor._paper_metrics(path, "5.10.7.6", now)
        self.assertEqual(metrics["open_positions"], 1)
        position = metrics["open_position_details"][0]
        self.assertEqual(position["symbol"], "TESTUSDT")
        self.assertEqual(position["mark_price"], 101)
        self.assertAlmostEqual(position["estimated_net_usdt"], -2.2211, places=4)
        self.assertTrue(position["short_term_countertrend"])
        self.assertFalse(position["stop_crossed_by_mark"])
        self.assertEqual(position["latest_mtf_closed"]["1h"]["close"], 101)
        self.assertEqual(position["latest_15m_bar"]["source"], "market_candles")


if __name__ == "__main__":
    unittest.main()
