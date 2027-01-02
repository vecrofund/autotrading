#!/usr/bin/env python3
"""V5.10.7 regression tests. All Bybit responses are mocked; no network/API calls."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import ai_paper_trader as bot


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
        "lotSizeFilter": {
            "minNotionalValue": "5",
            "minOrderQty": "0.001",
            "qtyStep": "0.001",
            "maxMktOrderQty": "100000",
        },
    }
    row.update(overrides)
    return row


class V5107RegressionTests(unittest.TestCase):
    def test_crypto_metadata_allow_and_tradfi_deny(self):
        allowed = [
            instrument("BTCUSDT", "BTC"),
            instrument("ETHUSDT", "ETH"),
            instrument("INNOVUSDT", "INNOV", symbolType="innovation"),
        ]
        denied = [
            instrument("XAUTUSDT", "XAUT"),
            instrument("PAXGUSDT", "PAXG"),
            instrument("XAGUSDT", "XAG", symbolType="commodity", underlyingTicker="XAG"),
            instrument("XAUUSDT", "XAU", underlyingTicker="XAU"),
            instrument("TSLAUSDT", "TSLA", symbolType="US", marketRegion="US", underlyingTicker="TSLA"),
            instrument("MRVLUSDT", "MRVL", symbolType="US", marketRegion="US", underlyingTicker="MRVL"),
            instrument("SPYUSDT", "SPY", symbolType="xstocks"),
            instrument("XBRUUSDT", "XBRU", underlyingTicker="XBRU"),
            instrument("EURUSDT", "EUR", marketRegion="US", underlyingTicker="EURUSD"),
            instrument("UNKNOWNUSDT", "UNKNOWN", marketRegion="US", underlyingTicker="UNKNOWN"),
            instrument("BTCUSDT", "BTC", status="Settling"),
        ]
        for row in allowed:
            with self.subTest(symbol=row["symbol"], expected="allowed"):
                self.assertTrue(bot.is_bybit_crypto_linear_instrument(row))
        for row in denied:
            with self.subTest(symbol=row["symbol"], expected="denied"):
                self.assertFalse(bot.is_bybit_crypto_linear_instrument(row))

        missing = instrument("MISSINGUSDT", "MISSING")
        del missing["underlyingTicker"]
        self.assertFalse(bot.is_bybit_crypto_linear_instrument(missing))

    def test_refresh_bybit_universe_filters_new_entries(self):
        old_symbols = bot.SYMBOLS
        old_loaded = bot._universe_loaded_at
        old_rules = bot._instrument_size_rules
        try:
            bot.SYMBOLS = []
            bot._universe_loaded_at = 0.0
            bot._instrument_size_rules = {}
            page = {
                "list": [
                    instrument("BTCUSDT", "BTC"),
                    instrument("ETHUSDT", "ETH"),
                    instrument("INNOVUSDT", "INNOV", symbolType="innovation"),
                    instrument("XAGUSDT", "XAG", symbolType="commodity", underlyingTicker="XAG"),
                    instrument("TSLAUSDT", "TSLA", symbolType="US", marketRegion="US", underlyingTicker="TSLA"),
                    instrument("XBRUUSDT", "XBRU", underlyingTicker="XBRU"),
                ],
                "nextPageCursor": "",
            }
            with patch.object(bot, "_bybit_get", return_value=page) as mocked:
                result = bot.refresh_bybit_universe(force=True)
            self.assertEqual(result, ["BTCUSDT", "ETHUSDT", "INNOVUSDT"])
            mocked.assert_called_once()
            self.assertEqual(set(bot._instrument_size_rules), {"BTCUSDT", "ETHUSDT", "INNOVUSDT"})
        finally:
            bot.SYMBOLS = old_symbols
            bot._universe_loaded_at = old_loaded
            bot._instrument_size_rules = old_rules

    def test_open_position_defence_blocks_noncrypto_before_db_access(self):
        old_symbols = bot.SYMBOLS
        try:
            bot.SYMBOLS = ["BTCUSDT", "ETHUSDT"]
            # con=None proves the block happens before any DB read/write.
            decision = {"rationale": "test signal"}
            opened = bot.open_position(None, "XAGUSDT", "LONG", 100.0, None, decision)
            self.assertFalse(opened)
            self.assertIn("ENTRY BLOCK:", decision["rationale"])
            opened = bot.open_position(None, "TSLAUSDT", "LONG", 100.0, None, {})
            self.assertFalse(opened)
        finally:
            bot.SYMBOLS = old_symbols

    def test_market_update_keeps_all_linear_tickers_for_existing_positions(self):
        old_last = bot._ticker_cache
        old_mark = bot._ticker_mark_cache
        old_turnover = bot._ticker_turnover
        old_at = bot._ticker_cache_at
        try:
            bot._ticker_cache = {}
            bot._ticker_mark_cache = {}
            bot._ticker_turnover = {}
            rows = [
                {"symbol": "BTCUSDT", "lastPrice": "50000", "markPrice": "50001", "turnover24h": "1000000"},
                {"symbol": "XAGUSDT", "lastPrice": "30", "markPrice": "30.1", "turnover24h": "500000"},
            ]
            with patch.object(bot, "_bybit_get", return_value={"list": rows}) as mocked:
                cache = bot.refresh_ticker_cache(force=True)
            mocked.assert_called_once_with("/v5/market/tickers", {"category": "linear"})
            self.assertIn("BTCUSDT", cache)
            self.assertIn("XAGUSDT", cache)
            self.assertIn("XAGUSDT", bot._ticker_mark_cache)
        finally:
            bot._ticker_cache = old_last
            bot._ticker_mark_cache = old_mark
            bot._ticker_turnover = old_turnover
            bot._ticker_cache_at = old_at

    def test_existing_noncrypto_position_stays_in_management_scan(self):
        import tempfile
        from pathlib import Path
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "REQUESTED_SYMBOLS": bot.REQUESTED_SYMBOLS,
            "_ticker_turnover": bot._ticker_turnover,
            "SCAN_BATCH_SIZE": bot.SCAN_BATCH_SIZE,
            "_scan_cursor": bot._scan_cursor,
            "_scan_cycle_complete": bot._scan_cycle_complete,
            "_scan_pass_number": bot._scan_pass_number,
            "_scan_pass_started_at": bot._scan_pass_started_at,
            "_scan_progress_file": bot._scan_progress_file,
            "_market_selection_file": bot._market_selection_file,
        }
        try:
            with tempfile.TemporaryDirectory(prefix="v5107_scan_test_") as tmp:
                bot.SYMBOLS = ["BTCUSDT"]
                bot.REQUESTED_SYMBOLS = []
                bot._ticker_turnover = {"BTCUSDT": 1000.0}
                bot.SCAN_BATCH_SIZE = 20
                bot._scan_cursor = 0
                bot._scan_cycle_complete = True
                bot._scan_pass_number = 0
                bot._scan_pass_started_at = None
                bot._scan_progress_file = Path(tmp) / "scan_status.json"
                bot._market_selection_file = Path(tmp) / "missing_selection.json"
                con = __import__("sqlite3").connect(":memory:")
                con.row_factory = __import__("sqlite3").Row
                con.execute("""CREATE TABLE state(
                    symbol TEXT PRIMARY KEY, cash REAL DEFAULT 0, qty REAL DEFAULT 0,
                    entry REAL, stop REAL, target REAL, last_candle INTEGER,
                    margin REAL DEFAULT 0, leverage REAL DEFAULT 1, entry_fee REAL DEFAULT 0
                )""")
                con.execute("INSERT INTO state(symbol,qty,entry,margin,leverage) VALUES('XAGUSDT',1,30,3,10)")
                cycle = bot.symbols_for_scan_cycle(con)
                self.assertIn("BTCUSDT", cycle)
                self.assertIn("XAGUSDT", cycle)
                con.close()
        finally:
            for name, value in old_values.items():
                setattr(bot, name, value)

    def test_v22_wait_never_authorises_entry(self):
        original = bot.trade_intelligence.score_entry_quality
        original_min_lens = bot.ENTRY_MIN_LENS_PASSES
        try:
            bot.ENTRY_MIN_LENS_PASSES = 2
            bot.trade_intelligence.score_entry_quality = lambda *a, **k: {"score": 80.0, "grade": "A"}
            keys = bot.ENTRY_LENS_KEYS
            two_pass = [
                {"direction": "LONG", "lens_key": key, "passed": i < 2}
                for i, key in enumerate(keys)
            ]
            ctx = {
                "4h": {"close": 110.0, "ema200": 100.0},
                "1d": {"close": 110.0, "ema200": 100.0},
            }
            result = bot.local_entry_analysis_v22("LONG", {}, ctx, two_pass)
            self.assertEqual(result["decision"], "WAIT")
            self.assertEqual(result["size_multiplier"], 0.0)
            self.assertEqual(result["size_tiers"]["WAIT"], 0.0)

            four_pass = [
                {"direction": "LONG", "lens_key": key, "passed": i < 10}
                for i, key in enumerate(keys)
            ]
            full = bot.local_entry_analysis_v22("LONG", {}, ctx, four_pass)
            self.assertEqual(full["decision"], "APPROVE")
            self.assertEqual(full["size_multiplier"], 1.0)
        finally:
            bot.trade_intelligence.score_entry_quality = original
            bot.ENTRY_MIN_LENS_PASSES = original_min_lens

    def test_fifteen_lens_packet_rejects_unavailable_market_data(self):
        bars = []
        for index in range(30):
            close = 100.0 + index * 0.05
            bars.append({
                "open": close - 0.02, "high": close + 0.1, "low": close - 0.1,
                "close": close, "volume": 100.0, "atr": 0.2, "vwap": close - 0.1,
                "bb_upper": close + 0.4, "bb_lower": close - 0.4, "ema20": close - 0.1,
            })
        close = bars[-1]["close"]
        reviews = bot.strategy_forward.preview_signal_lenses(
            "LENS-TESTUSDT", "2026-12-31T00:00:00+00:00",
            {"open": close - 0.02, "high": close + 0.1, "low": close - 0.1, "close": close},
            {
                "ema20": close - 0.1, "ema50": close - 0.2, "rsi": 55.0,
                "adx": 25.0, "macd_hist": 0.1, "atr": 0.2, "volume": 100.0,
                "volume_ratio": 1.0, "support_20": close - 1.0,
                "resistance_20": close + 1.0, "vwap": close - 0.1,
                "recent_bars": bars,
            },
            {
                "1h": {"trend": "BULLISH", "close": close, "ema20": close - 0.1, "ema50": close - 0.2},
                "4h": {"trend": "BULLISH", "close": close, "ema20": close - 0.1, "ema50": close - 0.2},
            },
        )
        self.assertEqual(len(bot.ENTRY_LENS_KEYS), 15)
        self.assertEqual(
            {item["lens_key"] for item in reviews if item["direction"] == "LONG"},
            set(bot.ENTRY_LENS_KEYS),
        )
        long_reviews = {item["lens_key"]: item for item in reviews if item["direction"] == "LONG"}
        for key in ("LENS_CVD_DIVERGENCE", "LENS_OPEN_INTEREST", "LENS_LIQUIDATION_CASCADE"):
            self.assertFalse(long_reviews[key]["passed"])
            self.assertIn("REJECT", long_reviews[key]["reason"])

    def test_open_interest_lens_uses_two_closed_samples_and_caches(self):
        timestamp = 1_800_000_000_000
        payload = {"list": [
            {"timestamp": str(timestamp), "openInterest": "110"},
            {"timestamp": str(timestamp - 900_000), "openInterest": "100"},
        ]}
        with patch.object(bot, "_bybit_get", return_value=payload) as mocked:
            first = bot._fetch_lens_open_interest_change("OI-TESTUSDT", timestamp)
            second = bot._fetch_lens_open_interest_change("OI-TESTUSDT", timestamp)
        self.assertAlmostEqual(first, 10.0)
        self.assertEqual(first, second)
        mocked.assert_called_once()

    def test_cvd_lens_detects_bullish_divergence_from_trade_sides(self):
        timestamp = 1_800_000_000_000
        trades = []
        for index in range(12):
            trades.append({
                "time": str(timestamp - (23 - index) * 30_000),
                "price": str(100.0 - index * 0.1), "size": "1", "side": "Sell",
            })
        for index in range(12):
            trades.append({
                "time": str(timestamp - (11 - index) * 30_000),
                "price": str(98.8 - index * 0.15), "size": "3", "side": "Buy",
            })
        with patch.object(bot, "_bybit_get", return_value={"list": list(reversed(trades))}) as mocked:
            divergence = bot._fetch_lens_cvd_divergence("CVD-TESTUSDT", timestamp)
        self.assertEqual(divergence, "BULLISH")
        mocked.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
