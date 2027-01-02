"""Regression tests for the PAPER capital chart and its price snapshots."""
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import ai_paper_trader as bot
import dashboard


class EquityChartTests(unittest.TestCase):
    now = 1800000000

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "paper.sqlite3"
        self.con = sqlite3.connect(path)
        self.addCleanup(self.con.close)
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE decisions(ts TEXT, equity REAL, reason TEXT, action TEXT);
            CREATE TABLE app_meta(key TEXT PRIMARY KEY, value TEXT);
        """)
        for ctx in (patch.object(dashboard, "DB_PATH", path),
                    patch.object(dashboard, "_equity_cache", {}),
                    patch.object(dashboard, "_ensure_monitor_collector"),
                    patch.object(dashboard.time, "time", return_value=self.now)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.client = dashboard.app.test_client()

    def record(self, age, value, reason="LOCAL", action="HOLD"):
        ts = datetime.fromtimestamp(self.now - age, timezone.utc).isoformat()
        self.con.execute("INSERT INTO decisions VALUES(?,?,?,?)", (ts, value, reason, action))
        self.con.commit()

    def history(self, period="ALL"):
        result = self.client.get("/api/equity-history?range=" + period)
        self.assertEqual(result.status_code, 200)
        return result.get_json()

    def test_partial_legacy_marks_only_are_removed(self):
        self.record(100, 372)
        self.record(90, 364.78, "HULL 5m HULL_FILTERED: stale", "SELL")
        self.record(80, 364.78, "HULL 15m BLOCKED: limit", "BUY")
        self.record(70, 364.78, "THREE-STAGE TRAILING", "UPDATE")
        self.record(60, 350)  # real drawdown
        self.assertEqual([p["value"] for p in self.history()["points"]], [372, 350])
        self.con.execute("INSERT INTO app_meta VALUES('legacy_equity_last_rowid','5')")
        self.record(40, 355, "HULL 5m OPENED: aligned", "BUY")
        self.record(30, None)
        self.assertEqual(self.history()["last"]["value"], 355)
        self.record(20, 356)
        self.record(20, 357)
        self.assertEqual(self.history()["last"]["value"], 357)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM decisions").fetchone()[0], 9)

    def test_full_windows_and_no_old_data_substitution(self):
        day = 86400
        self.record(15 * day, 200)
        self.record(8 * day, 300)
        self.record(6 * day, 400)
        self.record(2 * day, 370)
        for period, days, first in [("ALL", 15, 200), ("1m", 30, 200), ("7d", 7, 300)]:
            data = self.history(period)
            self.assertEqual(data["window_end"] - data["window_start"], days * day)
            self.assertEqual(data["first"]["value"], first)
            self.assertEqual(data["last"]["value"], 370)
        self.assertEqual(self.history("1m")["first"]["time"], self.now - 15 * day)
        self.assertEqual(self.history("1d")["points"], [])
        self.assertEqual(self.client.get("/api/equity-history?range=bad").status_code, 400)

    def test_dense_curve_retains_edges_and_extrema(self):
        rows = [{"time": i, "value": 300} for i in range(69000)]
        rows[113]["value"] = 220
        rows[114]["value"] = 401
        result, step = dashboard._equity_samples(rows, 0, len(rows) - 1)
        self.assertEqual(step, 69)
        self.assertLessEqual(len(result), 2002)
        self.assertEqual((result[0], result[-1]), (rows[0], rows[-1]))
        self.assertIn(rows[113], result)
        self.assertIn(rows[114], result)
        times = [r["time"] for r in result]
        self.assertEqual(times, sorted(set(times)))

    def test_decision_values_all_open_symbols_or_skips_snapshot(self):
        self.con.executescript("""
            CREATE TABLE portfolio(id, cash);
            INSERT INTO portfolio VALUES(1, 300);
            CREATE TABLE state(symbol, qty, entry, margin, entry_fee, direction, strategy_source);
            INSERT INTO state VALUES('AAA', 1, 100, 10, 0, 'LONG', 'MAIN');
            INSERT INTO state VALUES('BBB', 2, 50, 10, 0, 'SHORT', 'MAIN');
        """)
        quotes = {"AAA": 103, "BBB": 48}
        with patch.object(bot, "_ticker_cache", quotes), patch.object(bot, "_ticker_cache_at", self.now):
            self.assertAlmostEqual(bot._decision_equity(self.con), 327 - 199 * bot.BYBIT_TAKER_FEE_RATE)
            with patch.object(bot, "_ticker_cache_at", 0):
                self.assertIsNone(bot._decision_equity(self.con))
            del quotes["BBB"]
            self.assertIsNone(bot._decision_equity(self.con))
            self.assertIsNotNone(bot.portfolio_equity(self.con, quotes))
