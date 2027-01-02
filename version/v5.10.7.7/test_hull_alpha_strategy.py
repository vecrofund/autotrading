#!/usr/bin/env python3
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

import ai_paper_trader as bot
import hull_alpha_strategy as strategy
import strategy_forward


def sample_candles(count=500):
    index = np.arange(count, dtype=float)
    close = 100 + 7 * np.sin(index / 13) + 0.015 * index + 1.5 * np.sin(index / 3.7)
    return pd.DataFrame({
        "open": close - 0.1 * np.cos(index),
        "high": close + 0.7,
        "low": close - 0.7,
        "close": close,
        "volume": 1000 + 100 * np.sin(index / 5),
    })


class HullAlphaStrategyTests(unittest.TestCase):
    def test_confirmed_alphatrend_label_is_delayed_one_closed_candle(self):
        candles = sample_candles()
        signals = strategy.indicator_signals(candles)
        self.assertGreater(int(signals["alpha_buy_label"].sum()), 0)
        self.assertGreater(int(signals["alpha_sell_label"].sum()), 0)
        self.assertTrue(signals["atr"].notna().any())
        np.testing.assert_array_equal(
            signals["confirmed_buy"].to_numpy()[1:],
            signals["alpha_buy_label"].to_numpy()[:-1],
        )
        np.testing.assert_array_equal(
            signals["confirmed_sell"].to_numpy()[1:],
            signals["alpha_sell_label"].to_numpy()[:-1],
        )

    def test_closed_signal_requires_hull_and_all_higher_timeframe_trends(self):
        candles = sample_candles()
        signals = strategy.indicator_signals(candles)
        index = int(np.flatnonzero(signals["confirmed_buy"].to_numpy())[0])
        closed = candles.iloc[:index + 1]
        matching = strategy.evaluate_closed_signal(
            closed, {"15m": "BULLISH", "1h": "BULLISH", "4h": "BULLISH"}
        )
        self.assertEqual(matching["direction"], "LONG")
        self.assertTrue(matching["passed"])
        blocked = strategy.evaluate_closed_signal(
            closed, {"15m": "BULLISH", "1h": "MIXED", "4h": "BULLISH"}
        )
        self.assertFalse(blocked["passed"])
        self.assertIn("1h=MIXED", blocked["reason"])

    def test_closed_signal_can_disable_only_the_mtf_gate(self):
        candles = sample_candles()
        signals = strategy.indicator_signals(candles)
        index = int(np.flatnonzero(signals["confirmed_buy"].to_numpy())[0])
        result = strategy.evaluate_closed_signal(
            candles.iloc[:index + 1],
            {"15m": "BULLISH", "1h": "MIXED", "4h": "BEARISH"},
            require_mtf_alignment=False,
        )
        self.assertEqual(result["direction"], "LONG")
        self.assertTrue(result["passed"])
        self.assertIn("disabled", result["reason"])

    def test_bybit_five_minute_candles_use_five_minute_interval(self):
        close_time = int(datetime(2026, 12, 31, 12, 5, tzinfo=timezone.utc).timestamp() * 1000) - 1
        open_time = close_time - 300_000 + 1
        response = {"list": [[str(open_time), "100", "101", "99", "100.5", "10", "1005"]]}
        with patch.object(bot, "_bybit_get", return_value=response) as get, \
                patch.object(bot.time, "time", return_value=close_time / 1000 + 1):
            frame = bot.candles("SOLUSDT", "5m")
        self.assertEqual(get.call_args.args[1]["interval"], "5")
        self.assertEqual(len(frame), 1)
        self.assertEqual(int(frame.iloc[0].close_time), close_time)

    def test_backlog_bar_resolves_features_outside_warmed_feature_frame(self):
        base = sample_candles(300)
        base["open_time"] = np.arange(300, dtype=int) * 300_000
        base["close_time"] = base["open_time"] + 300_000 - 1
        feature_rows = {}
        backlog_close_time = int(base.iloc[199].close_time)
        row = bot._hull_alpha_feature_row(
            base, backlog_close_time, feature_rows
        )
        self.assertIsNotNone(row)
        self.assertEqual(int(row.close_time), backlog_close_time)

    def test_forward_5m_position_isolated_from_15m_position_manager(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                signal_time = datetime(2026, 12, 31, 12, 5, tzinfo=timezone.utc)
                result = strategy_forward.process_hull_alpha_5m_candle(
                    "SOLUSDT",
                    signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "rsi": 55, "adx": 25, "volume_ratio": 1.2,
                     "ema20_distance_pct": 0.2, "entry_price": 100.2},
                    {"direction": "LONG", "passed": True,
                     "reason": "all filters aligned",
                     "hull_direction": "LONG",
                     "timeframe_trends": {"15m": "BULLISH", "1h": "BULLISH", "4h": "BULLISH"}},
                )
                self.assertEqual(result["status"], "CANDIDATE")
                con = strategy_forward._db()
                try:
                    position = con.execute(
                        "SELECT * FROM strategy_positions WHERE strategy_key='HULL_ALPHA_TREND_5M'"
                    ).fetchone()
                    self.assertIsNotNone(position)
                    self.assertAlmostEqual(float(position["entry_price"]), 100.2 * (1 + 0.0002))
                    self.assertEqual(
                        strategy_forward.hull_alpha_5m_scan_state()["open_symbols"],
                        ["SOLUSDT"],
                    )
                    strategy_forward._manage_open_positions(
                        con, "SOLUSDT", (signal_time + timedelta(minutes=15)).isoformat(),
                        {"open": 100, "high": 100.1, "low": 97, "close": 98},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=tuple(
                            key for key in strategy_forward.STRATEGY_NAMES
                            if key != "HULL_ALPHA_TREND_5M"
                        ),
                    )
                    status = con.execute(
                        "SELECT status FROM strategy_positions WHERE strategy_key='HULL_ALPHA_TREND_5M'"
                    ).fetchone()["status"]
                    self.assertEqual(status, "OPEN")
                finally:
                    con.close()

    def test_hull_settings_are_validated_and_scoped_to_hull(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                result = strategy_forward.update_hull_config({
                    "hull_5m_margin_pct": 3.6,
                    "hull_5m_target_r": 1.5,
                    "hull_5m_require_mtf_alignment": False,
                })
                self.assertEqual(result["settings"]["hull_5m_margin_pct"], 3.6)
                self.assertEqual(result["settings"]["hull_5m_target_r"], 1.5)
                self.assertFalse(result["settings"]["hull_5m_require_mtf_alignment"])
                cfg = strategy_forward.load_config()
                self.assertEqual(strategy_forward._config_for_strategy(
                    cfg, strategy_forward.HULL_ALPHA_5M_KEY
                )["margin_pct"], 3.6)
                self.assertEqual(strategy_forward._config_for_strategy(
                    cfg, "CURRENT_GATE"
                )["margin_pct"], cfg["margin_pct"])
                with self.assertRaisesRegex(ValueError, "tarp"):
                    strategy_forward.update_hull_config({"hull_5m_leverage": 11})
                with self.assertRaisesRegex(ValueError, "Nežinomi"):
                    strategy_forward.update_hull_config({"max_open_positions": 4})

    def test_hull_5m_config_drives_sizing_target_dashboard_and_chart_levels(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                strategy_forward.update_hull_config({
                    "hull_5m_margin_pct": 3.6,
                    "hull_5m_target_r": 1.5,
                    "hull_stop_atr": 1.8,
                })
                signal_time = datetime(2027, 1, 1, 12, 5, tzinfo=timezone.utc)
                result = strategy_forward.process_hull_alpha_5m_candle(
                    "CHARTUSDT", signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "rsi": 55, "adx": 25, "volume_ratio": 1.2,
                     "ema20_distance_pct": 0.2, "entry_price": 100.2},
                    {"direction": "LONG", "passed": True, "reason": "filters aligned",
                     "hull_direction": "LONG"},
                )
                self.assertEqual(result["status"], "CANDIDATE")
                con = strategy_forward._db()
                try:
                    pos = con.execute(
                        "SELECT * FROM strategy_positions WHERE id=?",
                        (result["position_id"],),
                    ).fetchone()
                    self.assertAlmostEqual(float(pos["margin"]), 9.0)
                    self.assertAlmostEqual(float(pos["leverage"]), 10.0)
                    expected_entry = 100.2 * (1 + 0.0002)
                    expected_stop = expected_entry - 1.8 * 0.5
                    expected_target = expected_entry + 1.5 * (1.8 * 0.5)
                    self.assertAlmostEqual(float(pos["initial_stop"]), expected_stop)
                    self.assertAlmostEqual(float(pos["target"]), expected_target)
                finally:
                    con.close()
                dashboard = strategy_forward.hull_paper_dashboard_data()
                row = next(
                    item for item in dashboard["strategies"]
                    if item["key"] == strategy_forward.HULL_ALPHA_5M_KEY
                )
                self.assertEqual(row["open_count"], 1)
                self.assertAlmostEqual(row["positions"][0]["target"], expected_target)
                chart = strategy_forward.hull_position_chart(result["position_id"])
                self.assertEqual(chart["timeframe"], "5m")
                self.assertEqual(len(chart["candles"]), 1)
                self.assertAlmostEqual(chart["target"], expected_target)
                self.assertAlmostEqual(chart["initial_stop"], expected_stop)

    def test_hull_dashboard_reads_are_read_only_and_independent_of_forward_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                con = strategy_forward._db()
                con.close()
                readonly = strategy_forward._readonly_db()
                try:
                    with self.assertRaises(sqlite3.OperationalError):
                        readonly.execute("CREATE TABLE read_only_check(value INTEGER)")
                finally:
                    readonly.close()

                result = []
                errors = []
                completed = threading.Event()

                def read_dashboard():
                    try:
                        result.append(strategy_forward.hull_paper_dashboard_data())
                    except Exception as exc:
                        errors.append(exc)
                    finally:
                        completed.set()

                with strategy_forward.LOCK:
                    reader = threading.Thread(target=read_dashboard, daemon=True)
                    reader.start()
                    self.assertTrue(
                        completed.wait(5),
                        "HULL dashboard read waited for the shared Forward lock",
                    )
                reader.join(timeout=1)
                self.assertFalse(errors, errors)
                self.assertEqual(len(result[0]["strategies"]), 2)

    def test_new_main_bot_positions_use_legacy_exit_policy(self):
        self.assertEqual(bot.NEW_ENTRY_EXIT_POLICY, "LEGACY")

    def test_forward_15m_tp120_closes_half_and_trails_runner(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                result = strategy_forward.process_hull_alpha_15m_candle(
                    "TESTUSDT",
                    signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "entry_price": 100},
                    {"direction": "LONG", "passed": True,
                     "reason": "Hull and AlphaTrend aligned"},
                )
                self.assertEqual(result["status"], "CANDIDATE")
                con = strategy_forward._db()
                try:
                    position = con.execute(
                        "SELECT * FROM strategy_positions WHERE strategy_key=?",
                        (strategy_forward.HULL_ALPHA_15M_KEY,),
                    ).fetchone()
                    self.assertIsNotNone(position)
                    self.assertEqual(float(position["margin"]), 9.0)
                    self.assertEqual(float(position["leverage"]), 10.0)
                    self.assertEqual(position["management_mode"], "TP_ROI_PARTIAL_TRAIL")
                    self.assertGreater(float(position["target"]), float(position["entry_price"]))
                    self.assertAlmostEqual(
                        float(position["entry_price"]) - float(position["initial_stop"]),
                        0.9,
                        places=6,
                    )
                    strategy_forward._manage_open_positions(
                        con, "TESTUSDT",
                        (signal_time + timedelta(minutes=15)).isoformat(),
                        {"open": 100, "high": float(position["target"]) + 0.1,
                         "low": 100, "close": float(position["target"])},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    partial = con.execute(
                        "SELECT * FROM strategy_positions WHERE id=?",
                        (position["id"],),
                    ).fetchone()
                    self.assertEqual(partial["status"], "OPEN")
                    self.assertEqual(int(partial["tp_activated"]), 1)
                    self.assertAlmostEqual(float(partial["partial_qty"]), float(position["initial_qty"]) * 0.5)
                    self.assertAlmostEqual(float(partial["qty"]), float(position["initial_qty"]) * 0.5)
                    self.assertAlmostEqual(float(partial["stop"]), float(position["target"]))
                    self.assertAlmostEqual(
                        float(partial["partial_net_pnl_usdt"]) / float(position["initial_margin"]) * 100,
                        60.0,
                        places=5,
                    )

                    strategy_forward._manage_open_positions(
                        con, "TESTUSDT",
                        (signal_time + timedelta(minutes=30)).isoformat(),
                        {"open": float(position["target"]) + 1,
                         "high": float(position["target"]) + 2,
                         "low": float(position["target"]) + 0.5,
                         "close": float(position["target"]) + 1.5},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    runner = con.execute(
                        "SELECT * FROM strategy_positions WHERE id=?", (position["id"],)
                    ).fetchone()
                    self.assertGreater(float(runner["stop"]), float(position["target"]))
                    strategy_forward._manage_open_positions(
                        con, "TESTUSDT",
                        (signal_time + timedelta(minutes=45)).isoformat(),
                        {"open": float(runner["stop"]) + 0.1,
                         "high": float(runner["stop"]) + 0.2,
                         "low": float(runner["stop"]) - 0.1,
                         "close": float(runner["stop"])},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    closed = con.execute(
                        "SELECT status,exit_reason,roi_pct FROM strategy_positions WHERE id=?",
                        (position["id"],),
                    ).fetchone()
                    self.assertEqual(closed["status"], "CLOSED")
                    self.assertEqual(closed["exit_reason"], "TRAILING_STOP")
                    self.assertGreater(float(closed["roi_pct"]), 120.0)
                finally:
                    con.close()

    def test_forward_15m_short_tp120_runner_and_wide_stop_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                opened = strategy_forward.process_hull_alpha_15m_candle(
                    "SHORTUSDT", signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "entry_price": 100},
                    {"direction": "SHORT", "passed": True, "reason": "aligned"},
                )
                self.assertEqual(opened["status"], "CANDIDATE")
                wide = strategy_forward.process_hull_alpha_15m_candle(
                    "WIDEUSDT", signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 4.0, "entry_price": 100},
                    {"direction": "LONG", "passed": True, "reason": "aligned"},
                )
                self.assertEqual(wide["status"], "WIDE_STOP")
                con = strategy_forward._db()
                try:
                    position = con.execute(
                        "SELECT * FROM strategy_positions WHERE symbol='SHORTUSDT'"
                    ).fetchone()
                    self.assertIsNotNone(position)
                    self.assertLess(float(position["target"]), float(position["entry_price"]))
                    strategy_forward._manage_open_positions(
                        con, "SHORTUSDT",
                        (signal_time + timedelta(minutes=15)).isoformat(),
                        {"open": 100, "high": 100,
                         "low": float(position["target"]) - 0.1,
                         "close": float(position["target"])},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    partial = con.execute(
                        "SELECT * FROM strategy_positions WHERE id=?",
                        (position["id"],),
                    ).fetchone()
                    self.assertEqual(partial["status"], "OPEN")
                    self.assertAlmostEqual(float(partial["partial_qty"]), float(position["initial_qty"]) * 0.5)
                    self.assertAlmostEqual(float(partial["stop"]), float(position["target"]))
                    strategy_forward._manage_open_positions(
                        con, "SHORTUSDT",
                        (signal_time + timedelta(minutes=30)).isoformat(),
                        {"open": float(position["target"]) - 1,
                         "high": float(position["target"]) - 0.5,
                         "low": float(position["target"]) - 2,
                         "close": float(position["target"]) - 1.5},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    runner = con.execute(
                        "SELECT * FROM strategy_positions WHERE id=?", (position["id"],)
                    ).fetchone()
                    self.assertLess(float(runner["stop"]), float(position["target"]))
                    strategy_forward._manage_open_positions(
                        con, "SHORTUSDT",
                        (signal_time + timedelta(minutes=45)).isoformat(),
                        {"open": float(runner["stop"]) - 0.1,
                         "high": float(runner["stop"]) + 0.1,
                         "low": float(runner["stop"]) - 0.2,
                         "close": float(runner["stop"])},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    closed = con.execute(
                        "SELECT status,exit_reason,roi_pct FROM strategy_positions WHERE id=?",
                        (position["id"],),
                    ).fetchone()
                    self.assertEqual(closed["status"], "CLOSED")
                    self.assertEqual(closed["exit_reason"], "TRAILING_STOP")
                    self.assertGreater(float(closed["roi_pct"]), 120.0)
                    self.assertEqual(
                        con.execute(
                            "SELECT COUNT(*) FROM strategy_positions WHERE symbol='WIDEUSDT'"
                        ).fetchone()[0],
                        0,
                    )
                finally:
                    con.close()

    def test_forward_15m_tp120_stop_wins_same_candle_and_times_out_at_12h(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            with patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "config.json"
            )):
                signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                for symbol in ("BOTHUSDT", "TIMEUSDT"):
                    strategy_forward.process_hull_alpha_15m_candle(
                        symbol, signal_time.isoformat(),
                        {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                        {"atr": 0.5, "entry_price": 100},
                        {"direction": "LONG", "passed": True, "reason": "aligned"},
                    )
                con = strategy_forward._db()
                try:
                    both = con.execute(
                        "SELECT * FROM strategy_positions WHERE symbol='BOTHUSDT'"
                    ).fetchone()
                    strategy_forward._manage_open_positions(
                        con, "BOTHUSDT",
                        (signal_time + timedelta(minutes=15)).isoformat(),
                        {"open": 100, "high": float(both["target"]) + 0.1,
                         "low": float(both["stop"]) - 0.1, "close": 100},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    both_closed = con.execute(
                        "SELECT status,exit_reason FROM strategy_positions WHERE id=?",
                        (both["id"],),
                    ).fetchone()
                    self.assertEqual(both_closed["status"], "CLOSED")
                    self.assertEqual(both_closed["exit_reason"], "HARD_STOP")

                    timed = con.execute(
                        "SELECT * FROM strategy_positions WHERE symbol='TIMEUSDT'"
                    ).fetchone()
                    strategy_forward._manage_open_positions(
                        con, "TIMEUSDT",
                        (signal_time + timedelta(hours=12)).isoformat(),
                        {"open": 100, "high": 100.1, "low": 99.9, "close": 100},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    timed_closed = con.execute(
                        "SELECT status,exit_reason FROM strategy_positions WHERE id=?",
                        (timed["id"],),
                    ).fetchone()
                    self.assertEqual(timed_closed["status"], "CLOSED")
                    self.assertEqual(timed_closed["exit_reason"], "TIME_STOP")
                finally:
                    con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
