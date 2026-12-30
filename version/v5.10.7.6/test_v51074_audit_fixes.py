#!/usr/bin/env python3
"""Independent regression tests for the V5.10.7.4 audit corrections."""
import unittest
from datetime import datetime, timezone

import bybit_instrument_filter as filt
import trade_management_replay as replay


def inst(symbol, base, **extra):
    row = {
        "symbol": symbol, "baseCoin": base, "status": "Trading",
        "quoteCoin": "USDT", "settleCoin": "USDT",
        "contractType": "LinearPerpetual", "symbolType": "",
        "marketRegion": "", "underlyingTicker": "", "tags": [],
    }
    row.update(extra)
    return row


class AuditFixTests(unittest.TestCase):
    def test_bybit_innovation_is_allowed_crypto_linear_type(self):
        self.assertIsNone(filt.bybit_crypto_linear_rejection_reason(
            inst("INNOVUSDT", "INNOV", symbolType="innovation")
        ))

    def test_bybit_tradfi_categories_are_rejected(self):
        for kind in ("stock", "commodity", "forex", "ETF", "xstocks"):
            with self.subTest(kind=kind):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(
                    inst("TESTUSDT", "TEST", symbolType=kind)
                ))

    def test_gold_backed_tokens_are_rejected_even_without_category_metadata(self):
        for symbol, base in (("XAUTUSDT", "XAUT"), ("PAXGUSDT", "PAXG")):
            with self.subTest(symbol=symbol):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(inst(symbol, base)))

    def test_replay_excludes_partial_entry_candle(self):
        entry = datetime(2026, 12, 28, 12, 6, tzinfo=timezone.utc)
        exit_ = datetime(2026, 12, 28, 12, 50, tzinfo=timezone.utc)
        bars = [
            {"candle_ts": "2026-12-28T12:14:59.999000+00:00",
             "open": 100, "high": 105, "low": 95, "close": 101},
            {"candle_ts": "2026-12-28T12:29:59.999000+00:00",
             "open": 101, "high": 103, "low": 99, "close": 102},
            {"candle_ts": "2026-12-28T12:44:59.999000+00:00",
             "open": 102, "high": 104, "low": 100, "close": 103},
        ]
        selected = replay.select_fully_post_entry_bars(bars, entry, exit_, 15)
        self.assertEqual([x["candle_ts"] for x in selected], [
            "2026-12-28T12:29:59.999000+00:00",
            "2026-12-28T12:44:59.999000+00:00",
        ])

    def test_replay_keeps_bar_when_entry_is_exactly_at_bar_open(self):
        entry = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
        exit_ = datetime(2026, 12, 28, 12, 15, tzinfo=timezone.utc)
        bars = [{"candle_ts": "2026-12-28T12:14:59.999000+00:00",
                 "open": 100, "high": 101, "low": 99, "close": 100}]
        selected = replay.select_fully_post_entry_bars(bars, entry, exit_, 15)
        self.assertEqual(len(selected), 1)

    def test_replay_rejects_missing_direction_instead_of_assuming_long(self):
        trade = {
            "entry": 100, "initial_stop": 98, "qty": 1,
            "entry_ts": "2026-12-28T12:00:00+00:00",
            "exit_ts": "2026-12-28T13:00:00+00:00",
        }
        result, reason = replay.replay_policy(trade, [], "BE_TRAIL_3STAGE_V1")
        self.assertIsNone(result)
        self.assertEqual(reason, "invalid_direction")


if __name__ == "__main__":
    unittest.main(verbosity=2)
