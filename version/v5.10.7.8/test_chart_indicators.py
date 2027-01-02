"""Market chart indicators share the scanner's closed-candle calculations."""
import unittest
from unittest.mock import patch

import dashboard
import hull_alpha_strategy
import strategy_forward
from test_hull_alpha_strategy import sample_candles


class ChartIndicatorTests(unittest.TestCase):
    def test_bands_and_labels_use_scanner_settings_before_chart_trim(self):
        bars = sample_candles(300)
        cfg = dict(strategy_forward._default_config(), hull_hma_length=29, hull_hma_multiplier=1.5,
                   hull_alpha_period=18, hull_alpha_multiplier=1.5)
        expected = hull_alpha_strategy.indicator_signals(
            bars.iloc[:-1], hma_length=29, hma_multiplier=1.5, alpha_period=18, alpha_multiplier=1.5)
        now = 1800000000
        with patch.object(dashboard, "_ensure_monitor_collector"), \
             patch.object(dashboard, "refresh_assets"), patch.object(dashboard, "dbconn", side_effect=OSError), \
             patch.object(dashboard, "ALLOWED_SYMBOLS", {"XRPUSDT"}), \
             patch.object(dashboard, "_market_kline_cache", {}), patch.object(dashboard.time, "time", return_value=now), \
             patch.object(strategy_forward, "load_config", return_value=cfg), \
             patch.object(dashboard.requests, "get") as get:
            for tf, seconds in (("5m", 300), ("15m", 900), ("1h", 3600), ("4h", 14400), ("1d", 86400)):
                with self.subTest(interval=tf):
                    raw = [[(now+(i-299)*seconds)*1000, b.open, b.high, b.low, b.close, b.volume, 0]
                           for i, b in bars.iterrows()][::-1]
                    get.return_value.json.return_value = {"retCode": 0, "result": {"list": raw}}
                    data = dashboard.app.test_client().get("/api/market?symbol=XRPUSDT&interval="+tf).get_json()
                    self.assertEqual(data["hull_settings"]["hull_alpha_period"], 18)
                    self.assertEqual(len(data["candles"]), 100)
                    self.assertNotIn("hull", data["candles"][-1])
                    self.assertNotIn("alpha_signal", data["candles"][-1])
                    for i, candle in enumerate(data["candles"][:-1], 200):
                        row = expected.iloc[i]
                        self.assertAlmostEqual(candle["hull"], row.hull)
                        self.assertAlmostEqual(candle["hull_lag"], expected.iloc[i-2].hull)
                        self.assertEqual(candle["hull_direction"], "UP" if row.hull_up else "DOWN")
                        self.assertAlmostEqual(candle["alpha_trend"], row.alpha_trend)
                        self.assertAlmostEqual(candle["alpha_lag"], expected.iloc[i-2].alpha_trend)
                        label = "BUY" if row.alpha_buy_label else "SELL" if row.alpha_sell_label else None
                        self.assertEqual(candle["alpha_signal"], label)
                        if label:
                            self.assertEqual(candle["alpha_last_label"], label)
                    self.assertTrue(any(c["alpha_signal"] for c in data["candles"][:-1]))

    def test_short_history_has_no_invalid_price_levels(self):
        bars = sample_candles(6).to_dict("records")
        dashboard._chart_hull_alpha(bars, strategy_forward._default_config())
        self.assertTrue(all("hull" not in b and "alpha_trend" not in b for b in bars))
        self.assertTrue(all(b["alpha_signal"] is None for b in bars))
