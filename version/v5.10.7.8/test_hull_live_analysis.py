"""Live HULL table and latest market details share closed-bar indicator data."""
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import numpy as np

import ai_paper_trader as bot
import dashboard
import hull_alpha_strategy as strategy
import strategy_forward
from test_hull_alpha_strategy import sample_candles


class LiveHullAnalysisTests(unittest.TestCase):
    def test_strategy_and_filter_are_not_reported_as_ai(self):
        self.assertEqual(dashboard._decision_source("HULL 5m HULL_FILTERED: stale"), "HULL 5M")
        self.assertEqual(dashboard._decision_source("HULL 15m OPENED: aligned"), "HULL 15M")
        self.assertEqual(dashboard._decision_source("REGIME BLOCK: mixed"), "FILTRAS")
        self.assertEqual(dashboard._decision_source("LOCAL HOLD: no edge"), "LOCAL")
        self.assertEqual(dashboard._decision_source("position", True), "POSITION")

    def test_scanners_publish_latest_label_even_without_an_entry_event(self):
        sample = sample_candles()
        rows = strategy.indicator_signals(sample)
        for monitor, minutes, event, expected in (
            (bot._hull_alpha_paper_monitor, 5, "alpha_buy_label", "BUY"),
            (bot._hull_alpha_15m_paper_monitor, 15, "alpha_sell_label", "SELL"),
        ):
            with self.subTest(minutes=minutes), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                i = int(np.flatnonzero(rows[event])[-1])
                bars = sample.iloc[:i + 3].copy()
                bars["open_time"] = 1700000000000 + np.arange(len(bars)) * minutes * 60000
                bars["close_time"] = bars.open_time + minutes * 60000 - 1
                stack.enter_context(patch.object(strategy_forward, "_paths", return_value=(
                    Path(tmp) / "forward.sqlite3", Path(tmp) / "config.json",
                )))
                stack.enter_context(patch.object(bot, "SYMBOLS", ["XRPUSDT"]))
                stack.enter_context(patch.object(bot, "configured_scan_universe", return_value=(None, [])))
                stack.enter_context(patch.object(bot, "hull_main_scan_state", return_value={
                    "latest": {}, "open_symbols": [],
                }))
                stack.enter_context(patch.object(bot, "_hull_5m_first_sweep_complete"))
                stack.enter_context(patch.object(bot, "_hull_fetch_candles_parallel",
                                                 return_value={"XRPUSDT": bars}))
                process = stack.enter_context(patch.object(bot, "process_hull_main_candle", return_value={}))
                stack.enter_context(patch.object(bot.time, "sleep", side_effect=(
                    [None, StopIteration] if minutes == 15 else [StopIteration]
                )))
                with self.assertRaises(StopIteration):
                    monitor()
                process.assert_called_once()
                signal = process.call_args.kwargs["signal"]
                self.assertIsNone(signal["direction"])
                self.assertFalse(signal["passed"])
                self.assertEqual(signal["live_indicators"]["label"], expected)

    def test_chart_label_then_confirmation_then_no_new_signal(self):
        candles = sample_candles()
        candles["close_time"] = 1700000000000 + np.arange(len(candles)) * 300000
        rows = strategy.indicator_signals(candles)
        i = int(np.flatnonzero(rows.alpha_buy_label)[-1])

        def snapshot(end):
            return strategy.live_indicators(candles.iloc[:end], rows.iloc[:end])

        pending = snapshot(i + 1)
        self.assertEqual(pending["label"], "BUY")
        self.assertEqual(pending["confirmed"], "SELL")
        confirmed = snapshot(i + 2)
        self.assertEqual(confirmed["confirmed"], "BUY")
        self.assertGreater(confirmed["confirmed_ts"], confirmed["label_ts"])
        later = snapshot(i + 3)
        self.assertEqual(later["label_ts"], pending["label_ts"])
        self.assertEqual(later["confirmed_ts"], confirmed["confirmed_ts"])
        self.assertEqual(later["hull"], rows.hull.iloc[i + 2])
        self.assertEqual(later["alpha_trend"], rows.alpha_trend.iloc[i + 2])
        self.assertIsNone(snapshot(3)["label"])
        self.assertIsNone(snapshot(3)["hull_direction"])

    def test_latest_table_and_detail_keep_filtered_buy_and_previous_sell_separate(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            for module in (bot, dashboard):
                stack.enter_context(patch.object(module, "DB_PATH", base / "paper.sqlite3"))
            stack.enter_context(patch.object(bot, "SYMBOLS", ["XRPUSDT"]))
            stack.enter_context(patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json",
            )))
            stack.enter_context(patch.object(dashboard, "_ensure_monitor_collector"))
            stack.enter_context(patch.object(strategy_forward, "symbol_analysis", return_value={}))
            self.assertEqual(dashboard._live_hull_indicators(), {})
            bot.db().close()
            client = dashboard.app.test_client()
            ts = "2027-01-02T11:59:59.999000+00:00"
            prior = "2027-01-02T11:44:59.999000+00:00"
            buy = dict(hull=2.1, hull_direction="UP", alpha_trend=2.0,
                       label="BUY", label_ts="2027-01-02T11:54:59.999000+00:00",
                       confirmed="BUY", confirmed_ts=ts)
            sell = dict(hull=2.3, hull_direction="DOWN", alpha_trend=2.4,
                        label="SELL", label_ts="2027-01-02T11:29:59.999000+00:00",
                        confirmed="SELL", confirmed_ts=prior)
            for key, live, direction in [
                (strategy_forward.HULL_ALPHA_5M_KEY, buy, "LONG"),
                (strategy_forward.HULL_ALPHA_15M_KEY, sell, None),
            ]:
                bot.process_hull_main_candle(
                    key, "XRPUSDT", ts, dict(open=2, high=2.2, low=1.9, close=2.1),
                    dict(atr=0.1), dict(direction=direction, passed=False,
                                        reason="stale" if direction else "no signal", live_indicators=live),
                )
            frames = client.get("/api/analysis/hull").get_json()["hull_indicators"]["XRPUSDT"]
            self.assertEqual(frames["5m"]["label"], "BUY")
            with bot._main_paper_connection() as con:
                expected = con.execute(
                    "SELECT created_at FROM hull_signal_log WHERE timeframe='15m' AND symbol='XRPUSDT'"
                ).fetchone()[0]
            con.close()
            self.assertEqual(frames["15m"]["analyzed_at"], expected)
            self.assertNotEqual(frames["15m"]["analyzed_at"], frames["15m"]["candle_ts"])
            self.assertEqual(frames["5m"]["close"], 2.1)
            self.assertEqual(frames["5m"]["status"], "HULL_FILTERED")
            self.assertEqual(frames["5m"]["reason"], "stale")
            self.assertIsNone(frames["15m"]["status"])
            self.assertEqual(frames["15m"]["label"], "SELL")
            self.assertEqual(frames["15m"]["confirmed_ts"], prior)
            url = "/api/market-analysis/XRPUSDT"
            detail = client.get(url).get_json()["hull_indicators"]
            self.assertEqual(detail["5m"]["status"], "HULL_FILTERED")
            self.assertEqual(detail["5m"]["reason"], "stale")
            self.assertIsNone(detail["15m"]["status"])
            entry = client.get(url, query_string={"at": prior}).get_json()
            self.assertEqual(entry["hull_indicators"], {})
            html = client.get("/").get_data(as_text=True)
            panel = html.split('data-panel="ai" style=', 1)[1].split('</table>', 1)[0]
            self.assertIn(">Live analize</div>", panel)
            self.assertIn(">Analizės laikas</th><th>Rinka</th>", panel)
            self.assertIn("<th>PAPER sprendimas</th>", panel)
            for title in ("Šaltinis", "Signalas", "Būsena", "Kokybė"):
                self.assertNotIn(f"<th>{title}</th>", panel)
            self.assertIn('id="liveSymbolFilter"', panel)
            self.assertIn('id="liveResultFilter"', panel)
