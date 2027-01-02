#!/usr/bin/env python3
"""Trade Details must use and identify the Lens packet saved at entry."""
from __future__ import annotations

import unittest

import dashboard
import trade_intelligence


LEGACY_LENS_KEYS = (
    "LENS_TREND_ALIGNMENT",
    "LENS_MOMENTUM_VOLUME",
    "LENS_PULLBACK_ENTRY",
    "LENS_BREAKOUT_CONFIRMATION",
    "LENS_EXHAUSTION_GUARD",
)


def reviews_for(keys):
    reviews = []
    for direction in ("LONG", "SHORT"):
        for key in keys:
            reviews.append({
                "direction": direction,
                "lens_key": key,
                "passed": False,
                "score": 0,
                "reason": "test",
                "metrics": {"timeframes": {"15m": {"trend": "BEARISH"}}},
            })
    return reviews


class TradeEntryLensDisplayTests(unittest.TestCase):
    def test_legacy_entry_packet_remains_five_and_is_identified(self):
        result = dashboard._stored_entry_lens_analysis(
            {"lens_reviews": reviews_for(LEGACY_LENS_KEYS)}, "QUSDT", "entry-time"
        )

        self.assertEqual(result["lens_version"], "1.0")
        self.assertEqual(result["directions"]["LONG"]["evaluated"], 5)
        self.assertEqual(result["directions"]["SHORT"]["evaluated"], 5)
        self.assertEqual(result["candle_ts"], "entry-time")

    def test_lens_2_entry_packet_contains_fifteen_reviews_per_direction(self):
        result = dashboard._stored_entry_lens_analysis(
            {"lens_reviews": reviews_for(trade_intelligence.LENS_KEYS)},
            "QUSDT",
            "entry-time",
        )

        self.assertEqual(result["lens_version"], "2.0")
        self.assertEqual(result["directions"]["LONG"]["evaluated"], 15)
        self.assertEqual(result["directions"]["SHORT"]["evaluated"], 15)
        self.assertEqual(result["timeframes"]["15m"]["trend"], "BEARISH")

    def test_partial_packet_is_not_mislabeled_as_either_lens_version(self):
        result = dashboard._stored_entry_lens_analysis(
            {"lens_reviews": reviews_for(trade_intelligence.LENS_KEYS[:4])},
            "QUSDT",
            "entry-time",
        )

        self.assertEqual(result["lens_version"], "INCOMPLETE")
        self.assertEqual(result["directions"]["LONG"]["evaluated"], 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
