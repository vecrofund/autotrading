import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import target_ladder as study


class TargetLadderTests(unittest.TestCase):
    def test_net_roi_trigger_inverts_net_roi_formula(self):
        for side in ("LONG", "SHORT"):
            for roi in (-80, -50, 80, 120, 150, 200):
                entry = 1.2345
                trigger = study.trigger_price_for_net_roi(entry, side, roi)
                observed = study._net_roi(entry, trigger, side)
                self.assertAlmostEqual(observed, roi, places=8)

    def test_same_bar_stop_and_target_counts_as_stop(self):
        future = pd.DataFrame([{"open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0}])
        result = study.simulate_first_hit(100.0, future, "LONG", -50, 80)
        self.assertEqual(result["outcome"], "STOP")
        self.assertLess(result["net_roi_pct"], 0)

    def test_three_stage_can_reach_20_gross_roi_mfe_but_close_below_20_net(self):
        future = pd.DataFrame([
            {"open": 100.0, "high": 102.2, "low": 100.1, "close": 102.1},
            {"open": 102.0, "high": 102.1, "low": 101.2, "close": 101.7},
        ])
        result = study.simulate_three_stage(100.0, future, "LONG")
        self.assertEqual(result["outcome"], "TRAILING_STOP")
        self.assertGreater(result["mfe_net_roi_pct"], 20)
        self.assertLess(result["net_roi_pct"], 20)

    def test_local_candidate_vector_matches_current_engine(self):
        rng = np.random.default_rng(814)
        rows = []
        t1_values, t4_values = [], []
        trends = np.array(["BULLISH", "BEARISH", "MIXED"])
        for _ in range(1200):
            close = float(rng.uniform(0.7, 1.3))
            ema20 = float(close * rng.uniform(0.97, 1.03))
            ema50 = float(close * rng.uniform(0.94, 1.06))
            ema200 = float(close * rng.uniform(0.90, 1.10))
            support = close * rng.uniform(0.90, 0.99)
            resistance = close * rng.uniform(1.01, 1.10)
            rows.append({
                "open": close, "high": resistance, "low": support, "close": close,
                "ema20": ema20, "ema50": ema50, "ema200": ema200,
                "rsi": float(rng.uniform(15, 85)), "adx": float(rng.uniform(8, 55)),
                "macd_hist": float(rng.uniform(-0.2, 0.2)), "atr": float(rng.uniform(0.001, 0.05)),
                "volume": float(rng.uniform(0.1, 2.0)), "vol_sma20": 1.0,
                "support_20": support, "resistance_20": resistance,
                "roc": float(rng.uniform(-5, 5)), "cmf": float(rng.uniform(-0.5, 0.5)),
                "mfi": float(rng.uniform(0, 100)), "vwap": close,
                "supertrend": float(rng.choice([-1, 0, 1])),
            })
            t1_values.append(str(rng.choice(trends)))
            t4_values.append(str(rng.choice(trends)))
        frame = pd.DataFrame(rows)
        t1, t4 = np.array(t1_values), np.array(t4_values)
        vector = study._local_engine_actions(frame, t1, t4)
        expected = []
        for row, one, four in zip(rows, t1, t4):
            action = study.local_strategy_engine.evaluate(row, None, {"1h": {"trend": one}, "4h": {"trend": four}})["action"]
            expected.append(1 if action == "BUY" else -1 if action == "SELL" else 0)
        np.testing.assert_array_equal(vector, np.asarray(expected, dtype=np.int8))


if __name__ == "__main__":
    unittest.main()
