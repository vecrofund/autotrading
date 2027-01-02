#!/usr/bin/env python3
import sqlite3
import tempfile
import threading
import unittest
from contextlib import ExitStack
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
    def _main_paper_test_setup(self, stack, base, symbols):
        stack.enter_context(patch.object(bot, "DB_PATH", base / "main.sqlite3"))
        stack.enter_context(patch.object(bot, "SYMBOLS", symbols))
        stack.enter_context(patch.object(bot, "trading_paused", return_value=False))
        stack.enter_context(patch.object(bot, "START_BALANCE", 400.0))
        stack.enter_context(patch.object(
            bot, "_instrument_size_rules",
            {symbol: {"qty_step": 0.001, "min_qty": 0.001, "min_notional": 5.0,
                      "max_market_qty": 1_000_000.0} for symbol in symbols},
        ))
        stack.enter_context(patch.object(bot, "live_mark_price", return_value=100.0))
        stack.enter_context(patch.object(bot, "live_price", return_value=100.0))
        stack.enter_context(patch.object(
            bot, "calculate_isolated_liquidation",
            return_value={"liquidating": False, "status": "OK", "max_leverage": 10.0,
                          "liquidation_price": 50.0, "mark_price": 100.0,
                          "mmr": 0.005, "risk_tier_id": 1},
        ))
        stack.enter_context(patch.object(bot, "liquidation_stop_is_safe", return_value=True))
        stack.enter_context(patch.object(bot, "update_position_risk"))
        stack.enter_context(patch.object(
            bot.trade_intelligence, "portfolio_risk_gate",
            return_value=(True, "risk ok", {"risk_pct_equity": 1.0}),
        ))
        stack.enter_context(patch.object(
            bot.trade_intelligence, "run_local_specialist_agents",
            return_value={"quality": {"score": 80.0, "grade": "B"}, "regime": "TEST", "agents": {}},
        ))
        return bot.db()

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
                all_markets = strategy_forward.update_hull_config({
                    "hull_5m_symbol_limit": 0,
                    "hull_15m_symbol_limit": 0,
                    "hull_15m_max_hold_hours": 0,
                    "hull_15m_breakeven_roi_pct": 35,
                })
                self.assertEqual(all_markets["settings"]["hull_5m_symbol_limit"], 0)
                self.assertEqual(all_markets["settings"]["hull_15m_symbol_limit"], 0)
                self.assertEqual(all_markets["settings"]["hull_15m_max_hold_hours"], 0)
                self.assertEqual(all_markets["settings"]["hull_15m_breakeven_roi_pct"], 35)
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
                with self.assertRaisesRegex(ValueError, "tarp"):
                    strategy_forward.update_hull_config({"hull_5m_symbol_limit": 1001})
                with self.assertRaisesRegex(ValueError, "breakeven ROI"):
                    strategy_forward.update_hull_config({"hull_15m_breakeven_roi_pct": 120})

    def test_hull_scan_selection_uses_full_universe_and_prioritizes_open_positions(self):
        with patch.object(bot, "SYMBOLS", ["BTCUSDT", "ETHUSDT", "SOLUSDT"]), \
             patch.object(bot, "_ticker_turnover", {
                 "BTCUSDT": 1.0, "ETHUSDT": 10.0, "SOLUSDT": 5.0,
             }):
            all_symbols = bot._hull_scan_symbols(
                ["BTCUSDT"], 0, ["OPENUSDT", "ETHUSDT"],
            )
            self.assertEqual(
                all_symbols,
                ["OPENUSDT", "ETHUSDT", "SOLUSDT", "BTCUSDT"],
            )
            capped = bot._hull_scan_symbols(
                ["BTCUSDT", "SOLUSDT"], 1, ["OPENUSDT"],
            )
            self.assertEqual(capped, ["OPENUSDT", "SOLUSDT"])

    def test_hull_fast_symbol_is_analysed_while_slow_fetch_is_still_waiting(self):
        for timeframe in ("5m", "15m"):
            with self.subTest(timeframe=timeframe):
                slow_started = threading.Event()
                fast_analysed = threading.Event()
                order = []

                def fetch(symbol, tf):
                    if symbol == "SLOW":
                        slow_started.set()
                        if not fast_analysed.wait(timeout=3):
                            raise TimeoutError("Fast analysis waited for the sweep")
                    elif symbol == "FAST":
                        if not slow_started.wait(timeout=3):
                            raise TimeoutError("Slow request did not start")
                    else:
                        raise RuntimeError("Bybit unavailable")
                    return (symbol, tf)

                def analyse(symbol, bars, cfg, stored):
                    order.append((symbol, bars, stored))
                    if symbol == "FAST":
                        fast_analysed.set()

                with patch.object(bot, "candles", side_effect=fetch), \
                     patch.object(bot, "ANALYSIS_WORKERS", 2), \
                     patch.object(bot, f"_hull_scan_{timeframe}_symbol", side_effect=analyse), \
                     self.assertLogs(level="WARNING") as messages:
                    count = bot._hull_scan_parallel(
                        ["SLOW", "BAD", "fast", "FAST"], timeframe, {}, {"FAST": "previous"},
                    )
                self.assertEqual(count, 3)
                self.assertEqual(order, [
                    ("FAST", ("FAST", timeframe), "previous"),
                    ("SLOW", ("SLOW", timeframe), None),
                ])
                self.assertIn("BAD", messages.output[0])
                self.assertIn("Bybit unavailable", messages.output[0])

    def test_hull_next_sweep_does_not_skip_a_candle_due_to_two_second_offset(self):
        for period, offset in ((300, 0), (900, 120)):
            with self.subTest(period=period):
                started_at = 3600 + offset + 2.25
                delay = bot._hull_monitor_sleep_seconds(
                    100, period, period, phase_offset_seconds=offset,
                    now_epoch=started_at + 150, now_monotonic=250,
                )
                self.assertEqual(delay, period - 150.25)
                self.assertEqual(bot._hull_monitor_sleep_seconds(
                    100, period, period, phase_offset_seconds=offset,
                    now_epoch=started_at + period + 5, now_monotonic=105 + period,
                ), 5.0)

    def test_kline_cache_cannot_promote_an_unfinished_bar_after_close(self):
        params = {"interval": "5", "symbol": "TESTUSDT"}
        with patch.object(bot, "_bybit_kline_cache", {}), \
             patch.object(bot, "_reserve_bybit_request_slot"), \
             patch.object(bot.time, "time", return_value=299.5) as clock, \
             patch.object(bot.requests, "get") as get:
            get.return_value.status_code = 200
            get.return_value.json.side_effect = [
                {"retCode": 0, "result": {"close": 10}},
                {"retCode": 0, "result": {"close": 11}},
            ]
            self.assertEqual(bot._bybit_get("/v5/market/kline", params)["close"], 10)
            self.assertEqual(bot._bybit_get("/v5/market/kline", params)["close"], 10)
            clock.return_value = 302.0
            self.assertEqual(bot._bybit_get("/v5/market/kline", params)["close"], 11)
            self.assertEqual(get.call_count, 2)

    def test_parallel_hull_scans_persist_each_new_bar_once_and_in_order(self):
        symbols = ["ONEUSDT", "TWOUSDT", "THREEUSDT", "FOURUSDT"]
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "forward_config.json",
            )))
            con = self._main_paper_test_setup(stack, base, symbols)
            stack.callback(con.close)
            cfg = strategy_forward.load_config()
            for tf, minutes in [("5m", 5), ("15m", 15)]:
                with self.subTest(timeframe=tf):
                    bars = sample_candles(299)
                    bars["open_time"] = 1700000000000 + np.arange(299) * minutes * 60000
                    bars["close_time"] = bars.open_time + minutes * 60000 - 1
                    times = [datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
                             for ms in bars.close_time.tail(3)]
                    latest = dict.fromkeys(symbols, times[0])
                    with patch.object(bot, "candles", side_effect=lambda *args: bars.copy()):
                        bot._hull_scan_parallel(symbols, tf, cfg, latest)
                        with patch.object(strategy, "indicator_signals") as indicators:
                            bot._hull_scan_parallel(symbols, tf, cfg, dict.fromkeys(symbols, times[-1]))
                            indicators.assert_not_called()
                    for symbol in symbols:
                        rows = con.execute(
                            "SELECT candle_ts FROM hull_signal_log WHERE timeframe=? AND symbol=? ORDER BY id",
                            (tf, symbol),
                        ).fetchall()
                        self.assertEqual([r[0] for r in rows], times[1:])
                        current = con.execute(
                            "SELECT candle_ts FROM hull_live_indicators WHERE timeframe=? AND symbol=?",
                            (tf, symbol),
                        ).fetchone()
                        self.assertEqual(current[0], times[-1])

    def test_hull_skips_expired_mtf_requests_but_rejects_late_confirmations(self):
        bars = sample_candles()
        signals = strategy.indicator_signals(bars)
        i = int(np.flatnonzero(signals.confirmed_buy & signals.hull_up)[-1])
        bars = bars.iloc[:i + 1].copy()
        bars["open_time"] = 1700000000000 + np.arange(len(bars)) * 300000
        bars["close_time"] = bars.open_time + 300000 - 1
        close = bars.close_time.iloc[-1] / 1000
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            strategy_forward, "_paths", return_value=(Path(tmp) / "db", Path(tmp) / "config")
        ):
            cfg = strategy_forward.load_config()
        cfg.update(hull_5m_require_mtf_alignment=True, hull_5m_max_entry_delay_seconds=120)
        for initial_age in (121, 119):
            with self.subTest(initial_age=initial_age), ExitStack() as stack:
                now = stack.enter_context(patch.object(bot.time, "time", return_value=close + initial_age))
                fetch = stack.enter_context(patch.object(bot, "candles", return_value=bars))
                def slow_context(*args):
                    now.return_value = close + 121
                    return {"1h": {"trend": "BULLISH"}, "4h": {"trend": "BULLISH"}}
                stack.enter_context(patch.object(bot, "higher_timeframe_context", side_effect=slow_context))
                stack.enter_context(patch.object(bot, "_hull_alpha_15m_trend", return_value="BULLISH"))
                live = stack.enter_context(patch.object(bot, "live_price"))
                process = stack.enter_context(patch.object(bot, "process_hull_main_candle", return_value={}))
                bot._hull_scan_5m_symbol("TESTUSDT", bars, cfg, None)
                self.assertEqual(fetch.call_count, int(initial_age < 120))
                live.assert_not_called()
                signal = process.call_args.kwargs["signal"]
                self.assertFalse(signal["passed"])
                self.assertIn("is stale", signal["reason"])

    def test_hull_expiry_is_checked_again_at_serialized_execution(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(strategy_forward, "_paths", return_value=(
                base / "forward.sqlite3", base / "forward_config.json",
            )))
            con = self._main_paper_test_setup(stack, base, ["TESTUSDT"])
            stack.callback(con.close)
            for key, limit in [(strategy_forward.HULL_ALPHA_5M_KEY, 120),
                               (strategy_forward.HULL_ALPHA_15M_KEY, 300)]:
                result = bot.process_hull_main_candle(
                    key, "TESTUSDT", (datetime.now(timezone.utc) - timedelta(seconds=limit+1)).isoformat(),
                    dict(open=100, high=101, low=99, close=100), dict(atr=0.5),
                    dict(direction="LONG", passed=True, reason="aligned"), max_entry_delay_seconds=limit,
                )
                self.assertEqual(result["status"], "HULL_FILTERED")
                self.assertIn("is stale", result["reason"])
                self.assertEqual(con.execute(
                    "SELECT passed FROM hull_signal_log WHERE strategy_key=?", (key,)
                ).fetchone()[0], 0)
                self.assertFalse(result["opened"])

    def test_hull_scan_cadence_aligns_with_closed_candles_and_staggers_15m(self):
        self.assertEqual(bot._hull_scan_cadence_seconds(60, 300), 300)
        self.assertEqual(bot._hull_scan_cadence_seconds(600, 300), 600)
        delay_5m = bot._hull_monitor_sleep_seconds(
            1000, 300, 300, now_epoch=1000, now_monotonic=1100,
        )
        delay_15m = bot._hull_monitor_sleep_seconds(
            1000, 900, 900, phase_offset_seconds=120,
            now_epoch=1000, now_monotonic=1100,
        )
        startup_delay_15m = bot._hull_monitor_sleep_seconds(
            1000, 0, 900, phase_offset_seconds=120,
            now_epoch=1000, now_monotonic=1000,
        )
        self.assertEqual(delay_5m, 202.0)
        self.assertEqual(delay_15m, 922.0)
        self.assertEqual(startup_delay_15m, 22.0)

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
                strategy_forward.update_hull_config({"hull_15m_max_hold_hours": 12})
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

                    con.commit()
                    strategy_forward.update_hull_config({"hull_15m_max_hold_hours": 0})
                    strategy_forward.process_hull_alpha_15m_candle(
                        "NO_TIMEOUTUSDT", signal_time.isoformat(),
                        {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                        {"atr": 0.5, "entry_price": 100},
                        {"direction": "LONG", "passed": True, "reason": "aligned"},
                    )
                    no_timeout = con.execute(
                        "SELECT * FROM strategy_positions WHERE symbol='NO_TIMEOUTUSDT'"
                    ).fetchone()
                    strategy_forward._manage_open_positions(
                        con, "NO_TIMEOUTUSDT",
                        (signal_time + timedelta(days=2)).isoformat(),
                        {"open": 100, "high": 100.1, "low": 99.9, "close": 100},
                        0.5, strategy_forward.load_config(),
                        strategy_keys=(strategy_forward.HULL_ALPHA_15M_KEY,),
                    )
                    self.assertEqual(
                        con.execute(
                            "SELECT status FROM strategy_positions WHERE id=?",
                            (no_timeout["id"],),
                        ).fetchone()["status"],
                        "OPEN",
                    )
                finally:
                    con.close()

    def test_hull_main_signal_opens_shared_paper_position_and_deduplicates_candle(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                strategy_forward, "_paths",
                return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["TESTUSDT"])
            try:
                signal_time = datetime(2027, 1, 1, 12, 5, tzinfo=timezone.utc)
                args = (
                    strategy_forward.HULL_ALPHA_5M_KEY,
                    "TESTUSDT",
                    signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "entry_price": 100, "rsi": 55, "adx": 25,
                     "volume_ratio": 1.2, "ema20_distance_pct": 0.2},
                    {"direction": "LONG", "passed": True, "reason": "confirmed HULL signal"},
                )
                result = bot.process_hull_main_candle(*args)
                self.assertEqual(result["status"], "OPENED")
                position = con.execute(
                    "SELECT * FROM state WHERE symbol='TESTUSDT'"
                ).fetchone()
                self.assertEqual(position["strategy_source"], strategy_forward.HULL_ALPHA_5M_KEY)
                self.assertEqual(position["strategy_timeframe"], "5m")
                self.assertGreater(float(position["qty"]), 0)
                self.assertGreater(float(position["stop"]), 0)
                self.assertGreater(float(position["target"]), float(position["entry"]))
                self.assertEqual(bot.hull_main_scan_state(strategy_forward.HULL_ALPHA_5M_KEY)["open_symbols"],
                                 ["TESTUSDT"])
                duplicate = bot.process_hull_main_candle(*args)
                self.assertTrue(duplicate["duplicate"])
                self.assertEqual(
                    con.execute("SELECT COUNT(*) FROM state WHERE symbol='TESTUSDT' AND qty>0").fetchone()[0],
                    1,
                )
                forward = strategy_forward._db()
                try:
                    self.assertEqual(
                        forward.execute(
                            "SELECT COUNT(*) FROM strategy_positions WHERE strategy_key IN (?,?)",
                            (strategy_forward.HULL_ALPHA_5M_KEY, strategy_forward.HULL_ALPHA_15M_KEY),
                        ).fetchone()[0],
                        0,
                    )
                finally:
                    forward.close()
            finally:
                con.close()

    def test_hull_main_15m_zero_max_hold_keeps_old_position_open(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                    strategy_forward, "_paths",
                    return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["NO_TIMEOUTUSDT"])
            try:
                    strategy_forward.update_hull_config({"hull_15m_max_hold_hours": 0})
                    entry_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                    opened = bot.process_hull_main_candle(
                        strategy_forward.HULL_ALPHA_15M_KEY, "NO_TIMEOUTUSDT",
                        entry_time.isoformat(),
                        {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                        {"atr": 0.5, "entry_price": 100},
                        {"direction": "LONG", "passed": True, "reason": "aligned"},
                    )
                    self.assertEqual(opened["status"], "OPENED")
                    bot.process_hull_main_candle(
                        strategy_forward.HULL_ALPHA_15M_KEY, "NO_TIMEOUTUSDT",
                        (entry_time + timedelta(days=2)).isoformat(),
                        {"open": 100, "high": 100.1, "low": 99.9, "close": 100},
                        {"atr": 0.5, "entry_price": 100},
                        {"direction": None, "passed": False, "reason": "no signal"},
                    )
                    position = con.execute(
                        "SELECT qty FROM state WHERE symbol='NO_TIMEOUTUSDT'"
                    ).fetchone()
                    self.assertGreater(float(position["qty"]), 0)
            finally:
                    con.close()

    def test_restore_migrated_hull_time_stop_reverses_close_and_restores_position(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                    strategy_forward, "_paths",
                    return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["RESTOREUSDT"])
            try:
                    strategy_forward.update_hull_config({"hull_15m_max_hold_hours": 0})
                    signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                    opened = bot.process_hull_main_candle(
                        strategy_forward.HULL_ALPHA_15M_KEY, "RESTOREUSDT",
                        signal_time.isoformat(),
                        {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                        {"atr": 0.5, "entry_price": 100},
                        {"direction": "SHORT", "passed": True, "reason": "aligned"},
                    )
                    self.assertEqual(opened["status"], "OPENED")
                    entry_ts = con.execute(
                        "SELECT entry_ts FROM state WHERE symbol='RESTOREUSDT'"
                    ).fetchone()["entry_ts"]
                    con.execute(
                        "INSERT INTO hull_position_migrations "
                        "(forward_position_id,strategy_key,symbol,main_entry_ts,migrated_at,source_snapshot_json) "
                        "VALUES(?,?,?,?,?,?)",
                        (999, strategy_forward.HULL_ALPHA_15M_KEY, "RESTOREUSDT",
                         entry_ts, signal_time.isoformat(),
                         '{"source_position":{"strategy_atr":0.5},"source_signal":{"atr":0.5}}'),
                    )
                    con.commit()
                    cash_before_close = float(
                        con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"]
                    )
                    bot.close_position(con, "RESTOREUSDT", 99, "HULL_TIME_STOP")
                    cash_after_close = float(
                        con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"]
                    )
                    result = bot.restore_hull_time_stopped_main_position("RESTOREUSDT")
                    self.assertTrue(result["restored"])
                    self.assertFalse(result["duplicate"])
                    active = con.execute(
                        "SELECT qty,entry,direction,strategy_source,strategy_timeframe FROM state "
                        "WHERE symbol='RESTOREUSDT'"
                    ).fetchone()
                    self.assertGreater(float(active["qty"]), 0)
                    self.assertEqual(active["entry"], 99.98)
                    self.assertEqual(active["direction"], "SHORT")
                    self.assertEqual(active["strategy_source"], strategy_forward.HULL_ALPHA_15M_KEY)
                    self.assertEqual(active["strategy_timeframe"], "15m")
                    self.assertAlmostEqual(
                        float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"]),
                        cash_before_close,
                    )
                    self.assertGreater(cash_after_close, cash_before_close)
                    self.assertEqual(
                        con.execute(
                            "SELECT COUNT(*) FROM trades WHERE symbol='RESTOREUSDT'"
                        ).fetchone()[0],
                        0,
                    )
                    self.assertEqual(
                        con.execute(
                            "SELECT COUNT(*) FROM hull_position_reopenings WHERE symbol='RESTOREUSDT'"
                        ).fetchone()[0],
                        1,
                    )
                    self.assertEqual(
                        bot.restore_hull_time_stopped_main_position("RESTOREUSDT")["duplicate"],
                        True,
                    )
            finally:
                    con.close()

    def test_generic_manager_recognizes_hull_positions(self):
        self.assertTrue(bot._is_hull_main_position({
            "strategy_source": strategy_forward.HULL_ALPHA_15M_KEY,
        }))
        self.assertFalse(bot._is_hull_main_position({"strategy_source": "MAIN"}))

    def test_hull_main_15m_partial_tp_is_included_in_final_paper_trade_accounting(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                strategy_forward, "_paths",
                return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["TESTUSDT"])
            try:
                strategy_forward.update_hull_config({
                    "hull_fee_rate": 0.001,
                    "hull_slippage": 0.0004,
                })
                hull_config = strategy_forward.load_config()
                signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                opened = bot.process_hull_main_candle(
                    strategy_forward.HULL_ALPHA_15M_KEY,
                    "TESTUSDT",
                    signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "entry_price": 100},
                    {"direction": "LONG", "passed": True, "reason": "aligned HULL signal"},
                )
                self.assertEqual(opened["status"], "OPENED")
                original = con.execute("SELECT * FROM state WHERE symbol='TESTUSDT'").fetchone()
                original_qty = float(original["qty"])
                original_margin = float(original["margin"])
                target = float(original["target"])
                managed = bot.process_hull_main_candle(
                    strategy_forward.HULL_ALPHA_15M_KEY,
                    "TESTUSDT",
                    (signal_time + timedelta(minutes=15)).isoformat(),
                    {"open": 100, "high": target + 0.1, "low": 100, "close": target},
                    {"atr": 0.5, "entry_price": target},
                    {"direction": None, "passed": False, "reason": "no new signal"},
                )
                self.assertFalse(managed["opened"])
                partial = con.execute("SELECT * FROM state WHERE symbol='TESTUSDT'").fetchone()
                self.assertEqual(int(partial["tp_activated"]), 1)
                self.assertAlmostEqual(float(partial["partial_qty"]), original_qty * 0.5)
                self.assertAlmostEqual(float(partial["qty"]), original_qty * 0.5)
                self.assertAlmostEqual(float(partial["stop"]), target)
                self.assertAlmostEqual(float(partial["initial_margin"]), original_margin)
                partial_net = float(partial["partial_net_pnl_usdt"])
                self.assertGreater(partial_net, 0)

                exit_price = target + 0.5
                remaining_qty = float(partial["qty"])
                fill = exit_price * (1.0 - hull_config["hull_slippage"])
                final_exit_fee = remaining_qty * fill * hull_config["hull_fee_rate"]
                expected_pnl = (
                    partial_net
                    + remaining_qty * (fill - float(partial["entry"]))
                    - float(partial["entry_fee"])
                    - final_exit_fee
                )
                closed_pnl = bot.close_position(con, "TESTUSDT", exit_price, "TEST_FINAL_CLOSE")
                trade = con.execute("SELECT * FROM trades WHERE symbol='TESTUSDT'").fetchone()
                final_cash = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
                self.assertAlmostEqual(closed_pnl, expected_pnl, places=8)
                self.assertAlmostEqual(float(trade["pnl"]), expected_pnl, places=8)
                self.assertAlmostEqual(float(trade["qty"]), original_qty)
                self.assertAlmostEqual(float(trade["margin"]), original_margin)
                self.assertAlmostEqual(float(trade["partial_qty"]), original_qty * 0.5)
                self.assertAlmostEqual(float(trade["partial_net_pnl_usdt"]), partial_net)
                self.assertEqual(trade["strategy_source"], strategy_forward.HULL_ALPHA_15M_KEY)
                self.assertEqual(trade["strategy_timeframe"], "15m")
                self.assertAlmostEqual(final_cash, 400.0 + expected_pnl, places=8)
            finally:
                con.close()

    def test_hull_15m_moves_stop_to_breakeven_at_configured_margin_roi(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                strategy_forward, "_paths",
                return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["BEUSDT"])
            try:
                strategy_forward.update_hull_config({"hull_15m_breakeven_roi_pct": 35})
                signal_time = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc)
                opened = bot.process_hull_main_candle(
                    strategy_forward.HULL_ALPHA_15M_KEY, "BEUSDT",
                    signal_time.isoformat(),
                    {"open": 100, "high": 100.5, "low": 99.5, "close": 100},
                    {"atr": 0.5, "entry_price": 100},
                    {"direction": "SHORT", "passed": True, "reason": "aligned"},
                )
                self.assertEqual(opened["status"], "OPENED")
                original = con.execute(
                    "SELECT * FROM state WHERE symbol='BEUSDT'"
                ).fetchone()
                entry = float(original["entry"])
                original_stop = float(original["stop"])
                trigger = entry * (1.0 - 0.35 / float(original["leverage"]))

                bot.process_hull_main_candle(
                    strategy_forward.HULL_ALPHA_15M_KEY, "BEUSDT",
                    (signal_time + timedelta(minutes=15)).isoformat(),
                    {"open": 99, "high": 99.5, "low": trigger + 0.1, "close": 99},
                    {"atr": 0.5, "entry_price": 99},
                    {"direction": None, "passed": False, "reason": "no signal"},
                )
                before_trigger = con.execute(
                    "SELECT stop,exit_be_triggered FROM state WHERE symbol='BEUSDT'"
                ).fetchone()
                self.assertEqual(float(before_trigger["stop"]), original_stop)
                self.assertEqual(int(before_trigger["exit_be_triggered"]), 0)

                con.execute(
                    "UPDATE state SET exit_trough_price=? WHERE symbol='BEUSDT'",
                    (trigger - 0.1,),
                )
                con.commit()
                bot.process_hull_main_candle(
                    strategy_forward.HULL_ALPHA_15M_KEY, "BEUSDT",
                    (signal_time + timedelta(minutes=30)).isoformat(),
                    {"open": 99, "high": 99.5, "low": trigger + 0.1, "close": 99},
                    {"atr": 0.5, "entry_price": 97},
                    {"direction": None, "passed": False, "reason": "no signal"},
                )
                active = con.execute(
                    "SELECT * FROM state WHERE symbol='BEUSDT'"
                ).fetchone()
                expected_stop = (
                    entry - float(active["entry_fee"]) / float(active["qty"])
                ) / ((1.0 + strategy_forward.load_config()["hull_slippage"])
                     * (1.0 + strategy_forward.load_config()["hull_fee_rate"]))
                self.assertGreater(float(active["qty"]), 0)
                self.assertAlmostEqual(float(active["stop"]), expected_stop)
                self.assertEqual(int(active["exit_be_triggered"]), 1)
                self.assertEqual(int(active["tp_activated"]), 0)
                self.assertEqual(float(active["partial_qty"]), 0.0)
            finally:
                con.close()

    def test_forward_hull_positions_migrate_into_main_paper_once(self):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            base = Path(directory)
            stack.enter_context(patch.object(
                strategy_forward, "_paths",
                return_value=(base / "forward.sqlite3", base / "forward_config.json"),
            ))
            con = self._main_paper_test_setup(stack, base, ["TESTUSDT"])
            try:
                forward = strategy_forward._db()
                try:
                    now = datetime(2027, 1, 1, 12, 15, tzinfo=timezone.utc).isoformat()
                    columns = (
                        "strategy_key,symbol,direction,signal_ts,entry_ts,entry_price,qty,margin,"
                        "leverage,entry_fee,initial_stop,stop,target,tp_activated,status,highest_price,"
                        "lowest_price,mfe_pct,mae_pct,last_candle_ts,management_mode,initial_qty,initial_margin,"
                        "partial_qty,partial_net_pnl_usdt,partial_exit_fee,partial_exit_price,partial_exit_ts"
                    )
                    values = (
                        strategy_forward.HULL_ALPHA_15M_KEY, "TESTUSDT", "LONG", now, now,
                        100.0, 0.5, 5.0, 10.0, 0.0275, 98.0, 104.0, 104.0, 1, "OPEN",
                        104.0, 100.0, 0.0, 0.0, now, "TP_ROI_PARTIAL_TRAIL", 1.0, 10.0,
                        0.5, 1.0, 0.05, 104.0, now,
                    )
                    forward.execute(
                        f"INSERT INTO strategy_positions ({columns}) "
                        f"VALUES ({','.join('?' for _ in values)})",
                        values,
                    )
                    forward.commit()
                    forward_id = int(forward.execute("SELECT last_insert_rowid()").fetchone()[0])
                finally:
                    forward.close()

                self.assertEqual(bot.migrate_hull_forward_positions_to_main(con), 1)
                main_position = con.execute("SELECT * FROM state WHERE symbol='TESTUSDT'").fetchone()
                self.assertEqual(main_position["strategy_source"], strategy_forward.HULL_ALPHA_15M_KEY)
                self.assertEqual(main_position["strategy_timeframe"], "15m")
                self.assertAlmostEqual(float(main_position["qty"]), 0.5)
                self.assertAlmostEqual(float(main_position["partial_qty"]), 0.5)
                self.assertAlmostEqual(float(main_position["partial_net_pnl_usdt"]), 1.0)
                self.assertAlmostEqual(float(main_position["partial_entry_fee"]), 0.0275)
                self.assertEqual(
                    con.execute(
                        "SELECT COUNT(*) FROM hull_position_migrations WHERE forward_position_id=?",
                        (forward_id,),
                    ).fetchone()[0],
                    1,
                )
                cash_after_migration = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
                forward = strategy_forward._db()
                try:
                    self.assertEqual(
                        forward.execute(
                            "SELECT status FROM strategy_positions WHERE id=?", (forward_id,)
                        ).fetchone()["status"],
                        "MIGRATED_TO_MAIN",
                    )
                    forward.execute(
                        "UPDATE strategy_positions SET status='OPEN' WHERE id=?", (forward_id,)
                    )
                    forward.commit()
                finally:
                    forward.close()

                self.assertEqual(bot.migrate_hull_forward_positions_to_main(con), 0)
                self.assertAlmostEqual(
                    float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0]),
                    cash_after_migration,
                )
                self.assertEqual(
                    con.execute("SELECT COUNT(*) FROM state WHERE symbol='TESTUSDT' AND qty>0").fetchone()[0],
                    1,
                )
                forward = strategy_forward._db()
                try:
                    self.assertEqual(
                        forward.execute(
                            "SELECT status FROM strategy_positions WHERE id=?", (forward_id,)
                        ).fetchone()["status"],
                        "MIGRATED_TO_MAIN",
                    )
                finally:
                    forward.close()
            finally:
                con.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
