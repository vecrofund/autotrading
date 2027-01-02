#!/usr/bin/env python3
"""Offline tests for shared Bybit crypto/TradFi instrument classification."""
import unittest

import bybit_instrument_filter as filt


def instrument(symbol, base, **overrides):
    row = {
        "symbol": symbol,
        "baseCoin": base,
        "status": "Trading",
        "quoteCoin": "USDT",
        "settleCoin": "USDT",
        "contractType": "LinearPerpetual",
        "symbolType": "",
        "marketRegion": "",
        "underlyingTicker": "",
        "tags": [],
    }
    row.update(overrides)
    return row


class BybitInstrumentFilterTests(unittest.TestCase):
    def test_allows_crypto_and_ticker_collisions_using_metadata(self):
        for row in (
            instrument("BTCUSDT", "BTC"),
            instrument("ETHUSDT", "ETH"),
            instrument("INNOVUSDT", "INNOV", symbolType="innovation"),
            instrument("TUSDT", "T"),
            instrument("MAUSDT", "MA"),
        ):
            with self.subTest(symbol=row["symbol"]):
                self.assertIsNone(filt.bybit_crypto_linear_rejection_reason(row))

    def test_rejects_tradfi_by_symbol_type_region_or_underlying(self):
        cases = [
            instrument("TSLAUSDT", "TSLA", symbolType="US", marketRegion="US", underlyingTicker="TSLA"),
            instrument("MRVLUSDT", "MRVL", symbolType="US", marketRegion="US", underlyingTicker="MRVL"),
            instrument("XAUTUSDT", "XAUT"),
            instrument("PAXGUSDT", "PAXG"),
            instrument("XAGUSDT", "XAG", symbolType="commodity", underlyingTicker="XAG"),
            instrument("XBRUUSDT", "XBRU", marketRegion="UK", underlyingTicker="BRN"),
            instrument("SPYUSDT", "SPY", symbolType="xstocks"),
        ]
        for row in cases:
            with self.subTest(symbol=row["symbol"]):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(row))

    def test_allows_innovation_and_rejects_gold_commodity_tokens(self):
        self.assertIsNone(filt.bybit_crypto_linear_rejection_reason(
            instrument("INNOVUSDT", "INNOV", symbolType="innovation")
        ))
        for symbol, base in (("XAUTUSDT", "XAUT"), ("PAXGUSDT", "PAXG")):
            with self.subTest(symbol=symbol):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(
                    instrument(symbol, base)
                ))

    def test_rejects_missing_tags_metadata(self):
        row = instrument("BTCUSDT", "BTC")
        del row["tags"]
        self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(row))

    def test_rejects_missing_or_null_classification_metadata(self):
        for field in ("symbolType", "marketRegion", "underlyingTicker"):
            missing = instrument("BTCUSDT", "BTC")
            del missing[field]
            null = instrument("BTCUSDT", "BTC", **{field: None})
            with self.subTest(field=field, state="missing"):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(missing))
            with self.subTest(field=field, state="null"):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(null))

    def test_rejects_special_treatment_tag_and_malformed_tags(self):
        self.assertIn("Special Treatment", filt.bybit_crypto_linear_rejection_reason(
            instrument("RISKUSDT", "RISK", tags=["ST"])
        ))
        self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(
            instrument("BTCUSDT", "BTC", tags=None)
        ))
        self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(
            instrument("BTCUSDT", "BTC", tags="ST")
        ))

    def test_rejects_nontrading_wrong_quote_and_contract_type(self):
        cases = [
            instrument("BTCUSDT", "BTC", status="Settling"),
            instrument("BTCUSDT", "BTC", quoteCoin="USDC"),
            instrument("BTCUSDT", "BTC", settleCoin="USDC"),
            instrument("BTCUSDT", "BTC", contractType="LinearFutures"),
        ]
        for row in cases:
            with self.subTest(overrides=row):
                self.assertIsNotNone(filt.bybit_crypto_linear_rejection_reason(row))

    def test_rejects_symbol_base_mismatch(self):
        self.assertIn("mismatch", filt.bybit_crypto_linear_rejection_reason(
            instrument("BTCUSDT", "ETH")
        ))

    def test_request_parameters_are_documented_and_omit_settle_coin(self):
        self.assertEqual(
            filt.instruments_info_request_params(),
            {"category": "linear", "limit": 1000},
        )
        self.assertEqual(
            filt.instruments_info_request_params("cursor-1"),
            {"category": "linear", "limit": 1000, "cursor": "cursor-1"},
        )
        self.assertNotIn("settleCoin", filt.instruments_info_request_params())

    def test_collector_paginates_and_deduplicates(self):
        pages = [
            {"retCode": 0, "result": {
                "list": [instrument("BTCUSDT", "BTC"), instrument("TSLAUSDT", "TSLA", marketRegion="US")],
                "nextPageCursor": "next-1",
            }},
            {"retCode": 0, "result": {
                "list": [instrument("ETHUSDT", "ETH"), instrument("BTCUSDT", "BTC")],
                "nextPageCursor": "",
            }},
        ]
        calls = []
        def fetch(params):
            calls.append(params)
            return pages.pop(0)
        assets = filt.collect_verified_crypto_assets(fetch)
        self.assertEqual([x["symbol"] for x in assets], ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(calls, [
            {"category": "linear", "limit": 1000},
            {"category": "linear", "limit": 1000, "cursor": "next-1"},
        ])

    def test_collector_fails_on_repeated_cursor(self):
        page = {"retCode": 0, "result": {
            "list": [instrument("BTCUSDT", "BTC")],
            "nextPageCursor": "same",
        }}
        with self.assertRaisesRegex(RuntimeError, "repeated"):
            filt.collect_verified_crypto_assets(lambda params: page)

    def test_collector_fails_on_api_error_or_invalid_shape(self):
        with self.assertRaisesRegex(RuntimeError, "failed"):
            filt.collect_verified_crypto_assets(lambda params: {"retCode": 10001, "retMsg": "invalid param"})
        with self.assertRaisesRegex(RuntimeError, "invalid result/list"):
            filt.collect_verified_crypto_assets(lambda params: {"retCode": 0, "result": {"list": None}})
        with self.assertRaisesRegex(RuntimeError, "no verified crypto"):
            filt.collect_verified_crypto_assets(lambda params: {"retCode": 0, "result": {"list": [], "nextPageCursor": ""}})


if __name__ == "__main__":
    unittest.main(verbosity=2)
