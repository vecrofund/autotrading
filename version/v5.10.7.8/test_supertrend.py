"""Supertrend Pine v4 parity, chart warm-up and closed-bar scanner integration."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ai_paper_trader as bot
import dashboard
import hull_alpha_strategy
import indicators
import strategy_forward
from test_hull_alpha_strategy import sample_candles


class SupertrendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for ctx in (patch.object(strategy_forward, "_paths", return_value=(root / "forward.db", root / "cfg.json")),
                    patch.object(dashboard, "DB_PATH", root / "paper.db"),
                    patch.object(bot, "DB_PATH", root / "paper.db"),
                    patch.object(bot, "SYMBOLS", ["XRPUSDT"]),
                    patch.object(dashboard, "_ensure_monitor_collector")):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_wilder_seed_strict_crosses_and_ratchet(self):
        # Ten flat candles seed ATR=2 and up=94. Equality cannot flip the trend.
        close = [100] * 10 + [94, 93, 92, 102]
        st = indicators.pine_supertrend([x + 1 for x in close], [x - 1 for x in close], close)
        self.assertEqual(st[:9], [None] * 9)
        self.assertEqual(st[9], dict(direction="UP", value=94, signal=None))
        self.assertEqual(st[10], st[9])
        self.assertEqual(st[11]["signal"], "SELL")
        self.assertAlmostEqual(st[11]["value"], 93 + 3 * 2.45)
        self.assertAlmostEqual(st[12]["value"], 92 + 3 * 2.405)
        self.assertEqual(st[13]["signal"], "BUY")
        self.assertAlmostEqual(st[13]["value"], 102 - 3 * 3.2645)

    def test_sma_alternative_source_and_config_validation(self):
        cfg = strategy_forward.update_hull_config(dict(st_period=2, st_multiplier=1.5,
            st_source="CLOSE", st_change_atr=False, st_show_signals=False, st_highlight=False))
        self.assertEqual(cfg["settings"]["st_source"], "CLOSE")
        bars = dict(high=[102, 102, 102], low=[98, 98, 98], close=[101, 101, 101])
        values = indicators.configured_supertrend(bars, strategy_forward.load_config())
        self.assertEqual(values[:2], [None, None])
        self.assertEqual(values[-1]["value"], 95)
        for change in (dict(st_period=0), dict(st_source="BAD"), dict(st_highlight=1)):
            with self.assertRaises(ValueError):
                strategy_forward.update_hull_config(change)

    def test_latest_flip_persists_without_repeating_event_and_round_trips(self):
        candles = sample_candles(299)
        candles["close_time"] = 1700000000000 + candles.index * 300000
        sig = hull_alpha_strategy.indicator_signals(candles)
        points = indicators.configured_supertrend(candles, {})
        i = next(i for i, p in enumerate(points) if p and p["signal"] == "BUY")
        self.assertIsNone(points[i + 1]["signal"])
        new = hull_alpha_strategy.live_indicators(candles.iloc[:i+1], sig.iloc[:i+1])
        later = hull_alpha_strategy.live_indicators(candles.iloc[:i+2], sig.iloc[:i+2])
        self.assertEqual(new["st_label"], "BUY")
        self.assertEqual(later["st_label_ts"], new["st_label_ts"])
        bot.db().close()
        bot.db().close()
        for key in strategy_forward.HULL_ALPHA_KEYS:
            bot.process_hull_main_candle(key, "XRPUSDT", new["st_label_ts"],
                dict(open=100, high=102, low=98, close=101), dict(atr=2),
                dict(direction=None, passed=False, reason="no signal", live_indicators=new))
        frames = dashboard.app.test_client().get("/api/analysis/hull").get_json()["hull_indicators"]["XRPUSDT"]
        for tf in ("5m", "15m"):
            self.assertEqual(frames[tf]["st_label"], "BUY")
            self.assertEqual(frames[tf]["st_direction"], "UP")
            self.assertAlmostEqual(frames[tf]["st_value"], points[i]["value"])
            self.assertIsNone(frames[tf]["status"])

    def test_chart_excludes_forming_bar_and_matches_scanner_on_both_intervals(self):
        bars = sample_candles(300)
        bars.loc[299, "close"] = 5000
        now = 1800000000
        for tf, seconds in (("5m", 300), ("15m", 900)):
            raw = [[(now + (i - 299) * seconds) * 1000, row.open, row.high, row.low, row.close, 42, 0]
                   for i, row in bars.iterrows()][::-1]
            with patch.object(dashboard, "refresh_assets"), patch.object(dashboard, "ALLOWED_SYMBOLS", {"XRPUSDT"}), \
                 patch.object(dashboard, "_market_kline_cache", {}), patch.object(dashboard.time, "time", return_value=now), \
                 patch.object(dashboard.requests, "get") as get:
                get.return_value.json.return_value = {"retCode": 0, "result": {"list": raw}}
                data = dashboard.app.test_client().get("/api/market?symbol=XRPUSDT&interval=" + tf).get_json()
                self.assertEqual(get.call_args.kwargs["params"]["interval"], tf[:-1])
                self.assertEqual(len(data["candles"]), 100)
                self.assertNotIn("supertrend", data["candles"][-1])
                expected = indicators.configured_supertrend(bars.iloc[:-1], {})
                self.assertEqual([x["supertrend"] for x in data["candles"][:-1]], expected[-99:])

    def test_fill_existing_rows_only_does_not_repeat_decisions(self):
        from datetime import datetime, timezone

        bars = sample_candles(299)
        bars["close_time"] = 1700000000000 + (bars.index + 1) * 900000 - 1
        times = [datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat() for ms in bars.close_time]
        con = bot.db()
        self.addCleanup(con.close)
        for key, tf in [(strategy_forward.HULL_ALPHA_5M_KEY, "5m"), (strategy_forward.HULL_ALPHA_15M_KEY, "15m")]:
            con.execute("""INSERT INTO hull_live_indicators(strategy_key,symbol,timeframe,candle_ts,label)
                           VALUES(?, 'XRPUSDT', ?, ?, 'SELL')""", (key, tf, times[-1]))
        con.executemany("INSERT INTO market_candles(symbol,candle_ts,open,high,low,close) VALUES('XRPUSDT',?,?,?,?,?)",
                        [(times[i], b.open, b.high, b.low, b.close) for i, b in bars.iloc[:-1].iterrows()])
        con.commit()
        bot._warm_supertrend_15m(con)
        self.assertIsNone(con.execute("SELECT st_direction FROM hull_live_indicators WHERE timeframe='15m'").fetchone()[0])
        b = bars.iloc[-1]
        con.execute("INSERT INTO hull_market_candles VALUES(?, 'XRPUSDT', ?, ?, ?, ?, ?, 2)",
                    (strategy_forward.HULL_ALPHA_15M_KEY, times[-1], b.open, b.high, b.low, b.close))
        con.commit()
        bot._warm_supertrend_15m(con)
        with patch.object(bot, "candles", return_value=bars), patch.object(bot, "process_hull_main_candle") as process:
            bot._hull_scan_parallel(["XRPUSDT"], "5m", {}, {"XRPUSDT": times[-1]}, {"XRPUSDT"})
            process.assert_not_called()
        for row in con.execute("SELECT * FROM hull_live_indicators"):
            self.assertEqual(row["label"], "SELL")
            self.assertEqual(row["st_direction"], indicators.configured_supertrend(bars, {})[-1]["direction"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM hull_signal_log").fetchone()[0], 0)
