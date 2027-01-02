#!/usr/bin/env python3
"""V5.10.7.1 reviewed regression tests. Bybit responses are mocked; no exchange/API calls."""
import unittest
import tempfile
from pathlib import Path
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
            mocked.assert_called_once_with(
                "/v5/market/instruments-info",
                {"category": "linear", "limit": 1000},
            )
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


    def test_ai_json_parser_handles_fences_and_surrounding_text(self):
        fenced = '```json\n{"action":"BUY","confidence":0.8}\n```'
        self.assertEqual(bot.extract_ai_json_object(fenced)["action"], "BUY")
        wrapped = 'Model result follows:\n{"action":"SELL","confidence":0.7}\nEnd.'
        self.assertEqual(bot.extract_ai_json_object(wrapped)["action"], "SELL")
        self.assertIsNone(bot.extract_ai_json_object('{"action":'))
        self.assertIsNone(bot.extract_ai_json_object('["BUY", "SELL"]'))
        self.assertIsNone(bot.extract_ai_json_object('null'))

    def test_nonfinite_ai_confidence_cannot_pass_entry_gate(self):
        last = SimpleNamespace(
            close=100.0, atr=1.0, rsi=50.0, adx=25.0, macd_hist=0.1,
            ema20=99.0, ema50=98.0, volume=100.0, vol_sma20=100.0,
            support_20=95.0, resistance_20=105.0,
        )
        lenses = [
            {"direction": "LONG", "lens_key": key, "passed": True, "reason": "test"}
            for key in bot.ENTRY_LENS_KEYS
        ]
        mtf = {"1h": {"trend": "BULLISH"}, "4h": {"trend": "BULLISH"}}
        good, _ = bot.entry_gate("LONG", last, 0.9, mtf, lenses)
        bad, reason = bot.entry_gate("LONG", last, float("nan"), mtf, lenses)
        self.assertTrue(good)
        self.assertFalse(bad)
        self.assertIn("invalid confidence", reason.lower())
        last.close = float("nan")
        bad, reason = bot.entry_gate("LONG", last, 0.9, mtf, lenses)
        self.assertFalse(bad)
        self.assertIn("non-finite", reason.lower())

    def test_lens_duplicates_and_string_false_fail_closed(self):
        keys = bot.ENTRY_LENS_KEYS
        base = [{"direction": "LONG", "lens_key": key, "passed": True} for key in keys]
        by_key, invalid = bot.trade_intelligence.normalize_lens_reviews("LONG", base)
        self.assertEqual(set(by_key), set(keys))
        self.assertFalse(invalid)

        duplicate = base + [{"direction": "LONG", "lens_key": keys[0], "passed": True}]
        by_key, invalid = bot.trade_intelligence.normalize_lens_reviews("LONG", duplicate)
        self.assertIn(keys[0], invalid)
        self.assertNotIn(keys[0], by_key)

        string_false = [dict(x) for x in base]
        string_false[0]["passed"] = "false"
        by_key, invalid = bot.trade_intelligence.normalize_lens_reviews("LONG", string_false)
        self.assertFalse(by_key[keys[0]]["passed"])

        gate_ok, gate_reason = bot.lens_confirmation_gate("LONG", duplicate)
        self.assertFalse(gate_ok)
        self.assertIn("duplicate/invalid", gate_reason)

    def test_quality_score_does_not_count_duplicate_lenses(self):
        keys = bot.ENTRY_LENS_KEYS
        reviews = [{"direction": "LONG", "lens_key": key, "passed": True} for key in keys]
        baseline = bot.trade_intelligence.score_entry_quality("LONG", {}, {}, reviews)
        duplicated = reviews + [{"direction": "LONG", "lens_key": keys[0], "passed": True}]
        with_duplicate = bot.trade_intelligence.score_entry_quality("LONG", {}, {}, duplicated)
        self.assertEqual(baseline["lens_passes"], 15)
        self.assertEqual(with_duplicate["lens_passes"], 14)
        self.assertFalse(with_duplicate["lens_complete"])

    def test_wait_does_not_change_cash_or_open_state(self):
        import sqlite3
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "_universe_loaded_at": bot._universe_loaded_at,
            "ENTRY_MIN_LENS_PASSES": bot.ENTRY_MIN_LENS_PASSES,
            "NEW_ENTRY_EXIT_POLICY": bot.NEW_ENTRY_EXIT_POLICY,
        }
        original_quality = bot.trade_intelligence.score_entry_quality
        original_runner = bot.trade_intelligence.run_local_specialist_agents
        try:
            bot.SYMBOLS = ["BTCUSDT"]
            bot._universe_loaded_at = __import__("time").time()
            bot.ENTRY_MIN_LENS_PASSES = 2
            bot.NEW_ENTRY_EXIT_POLICY = bot.EXIT_POLICY_THREE_STAGE
            bot.trade_intelligence.score_entry_quality = lambda *a, **k: {"score": 80.0, "grade": "B"}
            bot.trade_intelligence.run_local_specialist_agents = lambda *a, **k: {
                "quality": {"score": 80.0, "grade": "B"},
                "regime": "WEAK_TREND",
                "agents": {},
                "coordinator": {"status": "REVIEW_REQUIRED"},
            }
            con = sqlite3.connect(":memory:")
            con.row_factory = sqlite3.Row
            con.execute("CREATE TABLE portfolio(id INTEGER PRIMARY KEY, cash REAL)")
            con.execute("INSERT INTO portfolio(id,cash) VALUES(1,200.0)")
            con.execute("CREATE TABLE state(symbol TEXT PRIMARY KEY, qty REAL)")
            con.execute("INSERT INTO state(symbol,qty) VALUES('BTCUSDT',0)")
            con.commit()
            lenses = [
                {"direction": "LONG", "lens_key": key, "passed": index < 2}
                for index, key in enumerate(bot.ENTRY_LENS_KEYS)
            ]
            ctx = {
                "indicators": {},
                "timeframes": {
                    "4h": {"close": 110.0, "ema200": 100.0},
                    "1d": {"close": 110.0, "ema200": 100.0},
                },
                "lens_reviews": lenses,
            }
            decision = {"action": "BUY", "confidence": 0.9, "rationale": "test"}
            opened = bot.open_position(con, "BTCUSDT", "LONG", 100.0, None, decision, entry_context=ctx)
            self.assertFalse(opened)
            self.assertIn("WAIT", decision["rationale"])
            self.assertEqual(decision["_entry_block_reason"].split(":")[0], "LOCAL_ENTRY_ANALYSIS_V2.2 WAIT")
            self.assertAlmostEqual(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0], 200.0)
            self.assertEqual(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0], 0.0)
            con.close()
        finally:
            bot.trade_intelligence.score_entry_quality = original_quality
            bot.trade_intelligence.run_local_specialist_agents = original_runner
            for key, value in old_values.items():
                setattr(bot, key, value)

    def test_refresh_universe_repeated_cursor_fails_without_partial_replace(self):
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "_universe_loaded_at": bot._universe_loaded_at,
            "_instrument_size_rules": bot._instrument_size_rules,
        }
        try:
            old_symbols = ["OLDCOINUSDT"]
            old_rules = {"OLDCOINUSDT": {"qty_step": 1.0}}
            bot.SYMBOLS = old_symbols.copy()
            bot._universe_loaded_at = 0.0
            bot._instrument_size_rules = old_rules.copy()
            page = {
                "list": [instrument("BTCUSDT", "BTC")],
                "nextPageCursor": "repeat-cursor",
            }
            with patch.object(bot, "_bybit_get", return_value=page):
                with self.assertRaisesRegex(RuntimeError, "repeated"):
                    bot.refresh_bybit_universe(force=True)
            self.assertEqual(bot.SYMBOLS, old_symbols)
            self.assertEqual(bot._instrument_size_rules, old_rules)
        finally:
            for key, value in old_values.items():
                setattr(bot, key, value)



    def test_crypto_classifier_does_not_false_block_ticker_collisions(self):
        # Base ticker names are not a reliable asset-class signal; Bybit metadata is.
        self.assertTrue(bot.is_bybit_crypto_linear_instrument(instrument("TUSDT", "T")))
        self.assertTrue(bot.is_bybit_crypto_linear_instrument(instrument("MAUSDT", "MA")))

    def test_universe_cap_uses_turnover_and_not_alphabetical_order(self):
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "_universe_loaded_at": bot._universe_loaded_at,
            "_instrument_size_rules": bot._instrument_size_rules,
            "_ticker_turnover": bot._ticker_turnover,
            "UNIVERSE_MAX_SYMBOLS": bot.UNIVERSE_MAX_SYMBOLS,
        }
        try:
            bot.SYMBOLS = []
            bot._universe_loaded_at = 0.0
            bot._instrument_size_rules = {}
            bot._ticker_turnover = {"BTCUSDT": 100.0, "ETHUSDT": 900.0, "SOLUSDT": 500.0}
            bot.UNIVERSE_MAX_SYMBOLS = 2
            page = {"list": [
                instrument("BTCUSDT", "BTC"),
                instrument("ETHUSDT", "ETH"),
                instrument("SOLUSDT", "SOL"),
            ], "nextPageCursor": ""}
            with patch.object(bot, "_bybit_get", return_value=page):
                selected = bot.refresh_bybit_universe(force=True)
            self.assertEqual(selected, ["ETHUSDT", "SOLUSDT"])
        finally:
            for key, value in old_values.items():
                setattr(bot, key, value)

    def test_incomplete_market_quantity_metadata_is_excluded(self):
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "_universe_loaded_at": bot._universe_loaded_at,
            "_instrument_size_rules": bot._instrument_size_rules,
        }
        try:
            bot.SYMBOLS = []
            bot._universe_loaded_at = 0.0
            bot._instrument_size_rules = {}
            bad = instrument("BADUSDT", "BAD")
            del bad["lotSizeFilter"]["maxMktOrderQty"]
            page = {"list": [bad, instrument("BTCUSDT", "BTC")], "nextPageCursor": ""}
            with patch.object(bot, "_bybit_get", return_value=page):
                selected = bot.refresh_bybit_universe(force=True)
            self.assertEqual(selected, ["BTCUSDT"])
            self.assertNotIn("BADUSDT", bot._instrument_size_rules)
        finally:
            for key, value in old_values.items():
                setattr(bot, key, value)

    def test_ticker_cache_filters_nonfinite_quotes_but_keeps_all_linear_markets(self):
        old_values = {
            "_ticker_cache": bot._ticker_cache,
            "_ticker_mark_cache": bot._ticker_mark_cache,
            "_ticker_turnover": bot._ticker_turnover,
            "_ticker_cache_at": bot._ticker_cache_at,
        }
        try:
            bot._ticker_cache = {}
            bot._ticker_mark_cache = {}
            bot._ticker_turnover = {}
            rows = [
                {"symbol": "BTCUSDT", "lastPrice": "50000", "markPrice": "50001", "turnover24h": "1000"},
                {"symbol": "XAGUSDT", "lastPrice": "30", "markPrice": "30.1", "turnover24h": "500"},
                {"symbol": "NANUSDT", "lastPrice": "NaN", "markPrice": "10", "turnover24h": "1"},
                {"symbol": "ZEROUSDT", "lastPrice": "0", "markPrice": "0", "turnover24h": "1"},
                {"symbol": "BADTURNUSDT", "lastPrice": "2", "markPrice": "2", "turnover24h": "NaN"},
            ]
            with patch.object(bot, "_bybit_get", return_value={"list": rows}):
                result = bot.refresh_ticker_cache(force=True)
            self.assertEqual(set(result), {"BTCUSDT", "XAGUSDT"})
            self.assertIn("XAGUSDT", bot._ticker_mark_cache)
        finally:
            for key, value in old_values.items():
                setattr(bot, key, value)

    def test_entry_gate_invalid_regime_configuration_fails_closed(self):
        import os
        last = SimpleNamespace(
            close=100.0, atr=1.0, rsi=50.0, adx=25.0, macd_hist=0.1,
            ema20=99.0, ema50=98.0, volume=100.0, vol_sma20=100.0,
            support_20=95.0, resistance_20=105.0,
        )
        lenses = [
            {"direction": "LONG", "lens_key": key, "passed": True, "reason": "test"}
            for key in bot.ENTRY_LENS_KEYS
        ]
        mtf = {"1h": {"trend": "BULLISH"}, "4h": {"trend": "BULLISH"}}
        previous = os.environ.get("REGIME_HIGH_ATR_PCT")
        try:
            os.environ["REGIME_HIGH_ATR_PCT"] = "NaN"
            ok, reason = bot.entry_gate("LONG", last, 0.9, mtf, lenses)
            self.assertFalse(ok)
            self.assertIn("threshold configuration", reason)
        finally:
            if previous is None:
                os.environ.pop("REGIME_HIGH_ATR_PCT", None)
            else:
                os.environ["REGIME_HIGH_ATR_PCT"] = previous

    def test_entry_gate_malformed_mtf_packet_fails_closed(self):
        last = SimpleNamespace(
            close=100.0, atr=1.0, rsi=50.0, adx=25.0, macd_hist=0.1,
            ema20=99.0, ema50=98.0, volume=100.0, vol_sma20=100.0,
            support_20=95.0, resistance_20=105.0,
        )
        ok, reason = bot.entry_gate("LONG", last, 0.9, {"1h": None, "4h": "BULLISH"}, [])
        self.assertFalse(ok)
        self.assertIn("1h confirmation unavailable", reason)

    def test_risk_tier_missing_max_leverage_fails_closed(self):
        old_cache = bot._risk_limit_cache
        try:
            bot._risk_limit_cache = {}
            malformed_tier = {
                "id": 1,
                "symbol": "BTCUSDT",
                "riskLimitValue": "200000",
                "maintenanceMargin": "0.5",
                "mmDeduction": "0",
                # maxLeverage intentionally missing
            }
            with patch.object(bot, "_bybit_get",
                              return_value={"list": [malformed_tier], "nextPageCursor": ""}):
                with self.assertRaisesRegex(RuntimeError, "Invalid Bybit risk-limit data"):
                    bot.get_risk_limit_tiers("BTCUSDT", force=True)
        finally:
            bot._risk_limit_cache = old_cache


    def test_ai_out_of_range_confidence_returns_safe_hold(self):
        import sqlite3
        import pandas as pd
        old_values = {
            "client": bot.client,
            "db_connection": bot.db_connection,
            "AI_ENABLED": bot.AI_ENABLED,
            "MODEL": bot.MODEL,
        }
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE api_usage(
            ts TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
            cost_usd REAL, cached_input_tokens INTEGER, reasoning_tokens INTEGER
        )""")
        con.execute("CREATE TABLE api_budget_reservations(id TEXT PRIMARY KEY)")
        con.execute("INSERT INTO api_budget_reservations(id) VALUES('reservation-test')")
        con.commit()
        response = SimpleNamespace(
            output_text='{"action":"BUY","confidence":1.5,"rationale":"invalid confidence"}',
            status="completed",
            incomplete_details=None,
            usage=SimpleNamespace(
                input_tokens=100, output_tokens=30,
                input_tokens_details=SimpleNamespace(cached_tokens=0),
                output_tokens_details=SimpleNamespace(reasoning_tokens=0),
            ),
        )
        fake_client = SimpleNamespace(
            responses=SimpleNamespace(create=lambda **kwargs: response)
        )
        row = {key: 1.0 for key in [
            "open","high","low","close","volume","ema20","ema50","ema200","sma20","sma50","sma200",
            "vwap","rsi","atr","adx","macd_hist","vol_sma20","support_20","resistance_20","stoch_rsi",
            "cci","roc","bb_upper","bb_lower","mfi","cmf","ichimoku_tenkan","ichimoku_kijun",
            "ichimoku_span_a","ichimoku_span_b","supertrend","psar_proxy","bullish_engulfing",
            "bearish_engulfing","pin_bar_bull","pin_bar_bear","doji","inside_bar",
        ]}
        frame = pd.DataFrame([row] * 12)
        try:
            bot.client = fake_client
            bot.db_connection = con
            bot.AI_ENABLED = True
            bot.MODEL = old_values["MODEL"]
            with patch.object(bot, "reserve_api_budget", return_value=("reservation-test", None)), \
                 patch.object(bot, "calculate_api_cost", return_value=0.0001):
                result = bot.ask_ai("BTCUSDT", frame, None, {})
            self.assertEqual(result["action"], "HOLD")
            self.assertEqual(result["confidence"], 0.0)
            self.assertIn("out-of-range", result["rationale"])
        finally:
            con.close()
            for key, value in old_values.items():
                setattr(bot, key, value)


    def test_malformed_market_selection_config_falls_back_to_all(self):
        import tempfile
        from pathlib import Path
        old_values = {
            "SYMBOLS": bot.SYMBOLS,
            "REQUESTED_SYMBOLS": bot.REQUESTED_SYMBOLS,
            "_market_selection_file": bot._market_selection_file,
        }
        try:
            with tempfile.TemporaryDirectory(prefix="v5107_cfg_test_") as tmp:
                path = Path(tmp) / "market_selection.json"
                path.write_text("[]", encoding="utf-8")
                bot.SYMBOLS = ["BTCUSDT", "ETHUSDT"]
                bot.REQUESTED_SYMBOLS = []
                bot._market_selection_file = path
                mode, symbols = bot.configured_scan_universe()
                self.assertEqual(mode, "ALL")
                self.assertEqual(symbols, ["BTCUSDT", "ETHUSDT"])
                path.write_text('{"scan_mode":"SELECTED","symbols":"BTCUSDT"}', encoding="utf-8")
                mode, symbols = bot.configured_scan_universe()
                self.assertEqual(mode, "ALL")
                self.assertEqual(symbols, ["BTCUSDT", "ETHUSDT"])
        finally:
            for key, value in old_values.items():
                setattr(bot, key, value)


    def test_ai_out_of_range_stop_target_returns_safe_hold(self):
        import sqlite3
        import pandas as pd
        old_values = {
            "client": bot.client,
            "db_connection": bot.db_connection,
            "AI_ENABLED": bot.AI_ENABLED,
            "MODEL": bot.MODEL,
        }
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE api_usage(
            ts TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
            cost_usd REAL, cached_input_tokens INTEGER, reasoning_tokens INTEGER
        )""")
        con.execute("CREATE TABLE api_budget_reservations(id TEXT PRIMARY KEY)")
        con.commit()
        outputs = iter([
            '{"action":"BUY","confidence":0.9,"stop_atr":3.5,"target_r":2.0}',
            '{"action":"BUY","confidence":0.9,"stop_atr":1.5,"target_r":1.0}',
        ])
        fake_client = SimpleNamespace(
            responses=SimpleNamespace(create=lambda **kwargs: SimpleNamespace(
                output_text=next(outputs),
                status="completed",
                incomplete_details=None,
                usage=SimpleNamespace(
                    input_tokens=100, output_tokens=30,
                    input_tokens_details=SimpleNamespace(cached_tokens=0),
                    output_tokens_details=SimpleNamespace(reasoning_tokens=0),
                ),
            ))
        )
        row = {key: 1.0 for key in [
            "open","high","low","close","volume","ema20","ema50","ema200","sma20","sma50","sma200",
            "vwap","rsi","atr","adx","macd_hist","vol_sma20","support_20","resistance_20","stoch_rsi",
            "cci","roc","bb_upper","bb_lower","mfi","cmf","ichimoku_tenkan","ichimoku_kijun",
            "ichimoku_span_a","ichimoku_span_b","supertrend","psar_proxy","bullish_engulfing",
            "bearish_engulfing","pin_bar_bull","pin_bar_bear","doji","inside_bar",
        ]}
        frame = pd.DataFrame([row] * 12)
        try:
            bot.client = fake_client
            bot.db_connection = con
            bot.AI_ENABLED = True
            bot.MODEL = old_values["MODEL"]
            for _ in range(2):
                with patch.object(bot, "reserve_api_budget", return_value=("reservation-test", None)), \
                     patch.object(bot, "calculate_api_cost", return_value=0.0001):
                    result = bot.ask_ai("BTCUSDT", frame, None, {})
                self.assertEqual(result["action"], "HOLD")
                self.assertEqual(result["confidence"], 0.0)
                self.assertIn("Invalid/out-of-range AI stop_atr or target_r", result["rationale"])
        finally:
            con.close()
            for key, value in old_values.items():
                setattr(bot, key, value)


    def test_portfolio_risk_gate_fails_closed_on_nonfinite_candidate(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE state(
            symbol TEXT, direction TEXT, qty REAL, entry REAL, stop REAL
        )""")
        try:
            ok, reason, detail = bot.trade_intelligence.portfolio_risk_gate(
                con, "BTCUSDT", "LONG", float("nan"), 100.0, 99.0, 200.0, 5.0
            )
            self.assertFalse(ok)
            self.assertIn("non-finite", reason)
            self.assertIsNone(detail["risk_pct"])
            ok, reason, detail = bot.trade_intelligence.portfolio_risk_gate(
                con, "BTCUSDT", "LONG", 1.0, 100.0, 99.0, 200.0, float("nan")
            )
            self.assertFalse(ok)
            self.assertIn("max_risk_pct", reason)
        finally:
            con.close()

    def test_portfolio_risk_gate_fails_closed_on_invalid_existing_position(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE state(
            symbol TEXT, direction TEXT, qty REAL, entry REAL, stop REAL
        )""")
        con.execute("INSERT INTO state VALUES('ETHUSDT','LONG',1,100,NULL)")
        con.commit()
        try:
            ok, reason, detail = bot.trade_intelligence.portfolio_risk_gate(
                con, "BTCUSDT", "LONG", 1.0, 100.0, 99.0, 200.0, 5.0
            )
            self.assertFalse(ok)
            self.assertIn("invalid qty/entry/stop", reason)
            self.assertIn("ETHUSDT", reason)
        finally:
            con.close()

    def test_portfolio_risk_gate_still_passes_valid_under_budget_candidate(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE state(
            symbol TEXT, direction TEXT, qty REAL, entry REAL, stop REAL
        )""")
        try:
            ok, reason, detail = bot.trade_intelligence.portfolio_risk_gate(
                con, "BTCUSDT", "LONG", 1.0, 100.0, 99.0, 200.0, 5.0
            )
            self.assertTrue(ok, reason)
            self.assertAlmostEqual(detail["risk_pct_equity"], 0.5)
        finally:
            con.close()


    def test_close_position_rejects_nonfinite_price_before_accounting(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("""CREATE TABLE state(
            symbol TEXT, qty REAL, entry REAL, stop REAL, target REAL,
            margin REAL, leverage REAL, entry_fee REAL, direction TEXT,
            initial_stop REAL, tp_activated INTEGER, entry_ts TEXT,
            entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
            entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL, mae_r REAL,
            mfe_pct REAL, mae_pct REAL, entry_quality_score REAL, entry_quality_json TEXT,
            entry_regime TEXT, entry_rsi REAL, portfolio_risk_pct_at_entry REAL,
            exit_policy TEXT, exit_be_triggered INTEGER, exit_trailing_active INTEGER,
            exit_peak_price REAL, exit_trough_price REAL, strategy_source TEXT,
            strategy_timeframe TEXT, management_mode TEXT, initial_qty REAL,
            initial_margin REAL, partial_qty REAL, partial_net_pnl_usdt REAL,
            partial_entry_fee REAL, partial_exit_fee REAL, partial_exit_price REAL,
            partial_exit_ts TEXT
        )""")
        con.execute("CREATE TABLE position_risk(symbol TEXT, liquidation_price REAL)")
        con.execute("CREATE TABLE portfolio(id INTEGER PRIMARY KEY, cash REAL)")
        con.execute("INSERT INTO portfolio VALUES(1,200.0)")
        con.execute("""INSERT INTO state(symbol,qty,entry,margin,leverage,entry_fee,direction)
                       VALUES('BTCUSDT',1,100,10,10,0.1,'LONG')""")
        con.commit()
        try:
            with self.assertRaisesRegex(ValueError, "non-finite"):
                bot.close_position(con, "BTCUSDT", float("nan"), "TEST")
            self.assertAlmostEqual(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0], 200.0)
            self.assertEqual(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0], 1.0)
        finally:
            con.close()


    def test_bybit_special_treatment_tag_blocks_new_entry(self):
        row = instrument("RISKUSDT", "RISK", tags=["ST"])
        self.assertFalse(bot.is_bybit_crypto_linear_instrument(row))
        self.assertIn("Special Treatment", bot.bybit_crypto_instrument_rejection_reason(row))

    def test_ai_json_parser_rejects_duplicate_keys(self):
        self.assertIsNone(bot.extract_ai_json_object('{"action":"BUY","confidence":0.9,"confidence":0.1}'))
        self.assertIsNone(bot.extract_ai_json_object('prefix {"action":"BUY","action":"HOLD"} suffix'))

    def test_ai_input_missing_or_empty_candles_returns_safe_hold(self):
        result = bot.ask_ai("BTCUSDT", None, None, {})
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["confidence"], 0.0)
        self.assertIn("Invalid/incomplete candle context", result["rationale"])

    def test_update_position_risk_can_join_outer_transaction(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE position_risk(
            symbol TEXT PRIMARY KEY, updated_at TEXT, mark_price REAL, liquidation_price REAL,
            mmr REAL, mm_deduction REAL, risk_limit_value REAL, risk_lower_limit REAL,
            risk_tier_id INTEGER, max_leverage REAL, distance_pct REAL, status TEXT, detail TEXT
        )""")
        risk_info = {
            "mark_price": 100.0, "liquidation_price": 80.0, "mmr": 0.005,
            "mm_deduction": 0.0, "risk_limit_value": 10000.0,
            "risk_lower_limit": 0.0, "risk_tier_id": 1, "max_leverage": 10.0,
            "distance_pct": 20.0, "status": "SAFE", "detail": "test"
        }
        try:
            con.execute("SAVEPOINT outer_entry")
            bot.update_position_risk(con, "BTCUSDT", risk_info, commit=False)
            self.assertTrue(con.in_transaction)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM position_risk").fetchone()[0], 1)
            con.execute("ROLLBACK TO SAVEPOINT outer_entry")
            con.execute("RELEASE SAVEPOINT outer_entry")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM position_risk").fetchone()[0], 0)
        finally:
            con.close()

    def test_open_position_refuses_to_overwrite_existing_position(self):
        import sqlite3
        old_symbols = bot.SYMBOLS
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE portfolio(id INTEGER PRIMARY KEY, cash REAL)")
        con.execute("CREATE TABLE state(symbol TEXT PRIMARY KEY, qty REAL)")
        con.execute("INSERT INTO portfolio VALUES(1, 200.0)")
        con.execute("INSERT INTO state VALUES('BTCUSDT', 0.25)")
        con.commit()
        try:
            bot.SYMBOLS = ["BTCUSDT"]
            decision = {"action": "BUY", "confidence": 0.9, "rationale": "test"}
            result = bot.open_position(con, "BTCUSDT", "LONG", 100.0, None, decision)
            self.assertFalse(result)
            self.assertIn("already has an open position", decision.get("_entry_block_reason", ""))
            self.assertAlmostEqual(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0], 200.0)
            self.assertAlmostEqual(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0], 0.25)
        finally:
            bot.SYMBOLS = old_symbols
            con.close()


    def test_entry_gate_rejects_nonfinite_volume_ratio_and_invalid_levels(self):
        import pandas as pd
        last = SimpleNamespace(
            close=100.0, atr=1.0, rsi=55.0, adx=25.0, macd_hist=0.2,
            ema20=99.0, ema50=98.0, volume=1e308, vol_sma20=1e-308,
            support_20=95.0, resistance_20=105.0
        )
        with patch.object(bot, "ENTRY_MIN_LENS_PASSES", 1):
            ok, reason = bot.entry_gate("LONG", last, 0.9, {"1h":{"trend":"BULLISH"},"4h":{"trend":"BULLISH"}}, [], require_lens=False)
        self.assertFalse(ok)
        self.assertIn("volume ratio", reason)
        last.volume = 100.0
        last.vol_sma20 = 100.0
        last.support_20 = 110.0
        last.resistance_20 = 105.0
        ok, reason = bot.entry_gate("LONG", last, 0.9, {"1h":{"trend":"BULLISH"},"4h":{"trend":"BULLISH"}}, [], require_lens=False)
        self.assertFalse(ok)
        self.assertIn("support/resistance", reason)

    def test_three_stage_exit_rejects_corrupt_peak_and_flags(self):
        candle = {"open":100.0,"high":101.2,"low":99.8,"close":100.8}
        with self.assertRaisesRegex(ValueError, "peak/trough"):
            bot.three_stage_exit_step("LONG",100.0,98.0,float("nan"),100.0,0,0,candle)
        with self.assertRaisesRegex(ValueError, "invalid stored trailing"):
            bot.three_stage_exit_step("LONG",100.0,98.0,100.0,100.0,0,"yes",candle)

    def test_position_helpers_never_assume_missing_direction_is_long(self):
        candle = {"open":100.0,"high":101.2,"low":99.8,"close":100.8}
        with self.assertRaisesRegex(ValueError, "direction"):
            bot.calculate_three_stage_initial_stop(None, 100.0)
        with self.assertRaisesRegex(ValueError, "direction"):
            bot.three_stage_exit_step(None,100.0,98.0,100.0,100.0,0,0,candle)
        with self.assertRaisesRegex(ValueError, "trailing-stop"):
            bot.calculate_post_tp_trailing_stop(None,100.0,110.0,2.0,1.5)
        self.assertFalse(bot.liquidation_stop_is_safe(None, 95.0, 90.0, 100.0))
        self.assertFalse(bot.liquidation_stop_is_safe("LONG", float("inf"), 90.0, 100.0))
        with patch.object(bot, "get_risk_limit_tiers") as risk_tiers:
            with self.assertRaisesRegex(ValueError, "position inputs"):
                bot.calculate_isolated_liquidation("BTCUSDT", None,100.0,1.0,10.0,10.0,100.0)
            with self.assertRaisesRegex(ValueError, "non-finite"):
                bot.calculate_isolated_liquidation("BTCUSDT","LONG",float("nan"),1.0,10.0,10.0,100.0)
            risk_tiers.assert_not_called()

    def test_entry_quality_rejects_unknown_direction(self):
        result = bot.trade_intelligence.score_entry_quality(
            "SIDEWAYS", {"rsi": 50}, {}, []
        )
        self.assertEqual(result["score"], 0.0)
        self.assertEqual(result["mode"], "ADVISORY_INVALID_INPUT")


    def test_open_position_rolls_back_cash_state_and_risk_as_one_transaction(self):
        import sqlite3
        from contextlib import ExitStack

        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.executescript("""
            CREATE TABLE portfolio(id INTEGER PRIMARY KEY CHECK(id=1), cash REAL NOT NULL, starting_capital REAL NOT NULL);
            CREATE TABLE state(
                symbol TEXT PRIMARY KEY, cash REAL NOT NULL, qty REAL NOT NULL, entry REAL,
                stop REAL, target REAL, last_candle INTEGER, margin REAL DEFAULT 0,
                leverage REAL DEFAULT 1, entry_fee REAL DEFAULT 0, direction TEXT DEFAULT 'LONG',
                initial_stop REAL, tp_activated INTEGER DEFAULT 0, entry_ts TEXT,
                entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
                entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL DEFAULT 0,
                mae_r REAL DEFAULT 0, mfe_pct REAL DEFAULT 0, mae_pct REAL DEFAULT 0,
                entry_quality_score REAL, entry_quality_json TEXT, entry_regime TEXT,
                entry_rsi REAL, portfolio_risk_pct_at_entry REAL, exit_policy TEXT DEFAULT 'LEGACY',
                exit_peak_price REAL, exit_trough_price REAL, exit_be_triggered INTEGER DEFAULT 0,
                exit_trailing_active INTEGER DEFAULT 0, exit_last_candle_open_ms INTEGER,
                strategy_source TEXT NOT NULL DEFAULT 'MAIN', strategy_timeframe TEXT,
                management_mode TEXT NOT NULL DEFAULT 'LEGACY', initial_qty REAL,
                initial_margin REAL, partial_qty REAL NOT NULL DEFAULT 0,
                partial_net_pnl_usdt REAL NOT NULL DEFAULT 0,
                partial_entry_fee REAL NOT NULL DEFAULT 0, partial_exit_fee REAL NOT NULL DEFAULT 0,
                partial_exit_price REAL, partial_exit_ts TEXT, strategy_atr REAL
            );
            CREATE TABLE position_risk(
                symbol TEXT PRIMARY KEY, updated_at TEXT NOT NULL, mark_price REAL,
                liquidation_price REAL, mmr REAL, mm_deduction REAL, risk_limit_value REAL,
                risk_lower_limit REAL, risk_tier_id INTEGER, max_leverage REAL,
                distance_pct REAL, status TEXT NOT NULL, detail TEXT
            );
            CREATE TABLE agent_reviews(
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, symbol TEXT NOT NULL,
                direction TEXT NOT NULL, agent_name TEXT NOT NULL, status TEXT, score REAL, detail_json TEXT
            );
            INSERT INTO portfolio VALUES(1, 200.0, 200.0);
            INSERT INTO state(symbol,cash,qty) VALUES('BTCUSDT',0,0);
            CREATE TRIGGER fail_agent_insert BEFORE INSERT ON agent_reviews
            BEGIN SELECT RAISE(ABORT, 'simulated audit write failure'); END;
        """)
        originals = {
            "SYMBOLS": bot.SYMBOLS,
            "_instrument_size_rules": bot._instrument_size_rules,
        }
        try:
            bot.SYMBOLS = ["BTCUSDT"]
            bot._instrument_size_rules = {
                "BTCUSDT": {"qty_step": 0.001, "min_qty": 0.001, "min_notional": 5.0, "max_market_qty": 1000.0}
            }
            risk_info = {
                "mark_price": 100.0, "liquidation_price": 50.0, "mmr": 0.005,
                "mm_deduction": 0.0, "risk_limit_value": 10000.0,
                "risk_lower_limit": 0.0, "risk_tier_id": 1, "max_leverage": 10.0,
                "distance_pct": 50.0, "status": "SAFE", "detail": "test",
                "liquidating": False, "tier_match": True
            }
            with ExitStack() as stack:
                stack.enter_context(patch.object(bot, "portfolio_equity", return_value=200.0))
                stack.enter_context(patch.object(bot, "live_mark_price", return_value=100.0))
                stack.enter_context(patch.object(bot, "calculate_isolated_liquidation", return_value=risk_info))
                stack.enter_context(patch.object(bot, "liquidation_stop_is_safe", return_value=True))
                stack.enter_context(patch.object(bot.trade_intelligence, "portfolio_risk_gate",
                    return_value=(True, "risk ok", {"risk_pct_equity": 1.0})))
                stack.enter_context(patch.object(bot.trade_intelligence, "run_local_specialist_agents",
                    return_value={"quality":{"score":80.0,"grade":"B"},"regime":"TREND_UP",
                                  "agents":{"Trend Analyst":{"status":"PASS","detail":"test"}}}))
                stack.enter_context(patch.object(bot, "local_entry_analysis_v22",
                    return_value={"decision":"APPROVE","size_multiplier":1.0,"reason":"test",
                                  "quality_score":80.0,"quality_grade":"B","lens_passes":4}))
                decision = {"action":"BUY","confidence":0.9,"rationale":"test"}
                result = bot.open_position(
                    con, "BTCUSDT", "LONG", 100.0, SimpleNamespace(open_time=12345, atr=2.0), decision,
                    entry_context={"indicators":{"rsi":55.0},"timeframes":{},"lens_reviews":[]}
                )
            self.assertFalse(result)
            self.assertIn("atomic PAPER entry persistence failed", decision.get("_entry_block_reason", ""))
            self.assertAlmostEqual(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0], 200.0)
            self.assertEqual(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0], 0.0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM position_risk").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM agent_reviews").fetchone()[0], 0)
            self.assertFalse(con.in_transaction)
        finally:
            bot.SYMBOLS = originals["SYMBOLS"]
            bot._instrument_size_rules = originals["_instrument_size_rules"]
            con.close()


    def _run_ai_response_fixture(self, output_text):
        import sqlite3
        import pandas as pd
        old_values = {
            "client": bot.client, "db_connection": bot.db_connection,
            "AI_ENABLED": bot.AI_ENABLED, "MODEL": bot.MODEL,
        }
        con = sqlite3.connect(":memory:")
        con.execute("""CREATE TABLE api_usage(
            ts TEXT, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
            cost_usd REAL, cached_input_tokens INTEGER, reasoning_tokens INTEGER
        )""")
        con.execute("CREATE TABLE api_budget_reservations(id TEXT PRIMARY KEY)")
        con.execute("INSERT INTO api_budget_reservations(id) VALUES('reservation-test')")
        con.commit()
        response = SimpleNamespace(
            output_text=output_text, status="completed", incomplete_details=None,
            usage=SimpleNamespace(input_tokens=100, output_tokens=30,
                input_tokens_details=SimpleNamespace(cached_tokens=0),
                output_tokens_details=SimpleNamespace(reasoning_tokens=0))
        )
        fake_client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: response))
        row = {key: 1.0 for key in [
            "open","high","low","close","volume","ema20","ema50","ema200","sma20","sma50","sma200",
            "vwap","rsi","atr","adx","macd_hist","vol_sma20","support_20","resistance_20","stoch_rsi",
            "cci","roc","bb_upper","bb_lower","mfi","cmf","ichimoku_tenkan","ichimoku_kijun",
            "ichimoku_span_a","ichimoku_span_b","supertrend","psar_proxy","bullish_engulfing",
            "bearish_engulfing","pin_bar_bull","pin_bar_bear","doji","inside_bar",
        ]}
        frame = pd.DataFrame([row] * 12)
        try:
            bot.client = fake_client
            bot.db_connection = con
            bot.AI_ENABLED = True
            bot.MODEL = old_values["MODEL"]
            with patch.object(bot, "reserve_api_budget", return_value=("reservation-test", None)), \
                 patch.object(bot, "calculate_api_cost", return_value=0.0001):
                return bot.ask_ai("BTCUSDT", frame, None, {})
        finally:
            con.close()
            for key, value in old_values.items():
                setattr(bot, key, value)

    def test_ai_boolean_confidence_returns_safe_hold(self):
        result = self._run_ai_response_fixture(
            '{"action":"BUY","confidence":true,"stop_atr":1.5,"target_r":2.0}'
        )
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["confidence"], 0.0)

    def test_ai_adjustment_with_boolean_price_is_ignored(self):
        result = self._run_ai_response_fixture(
            '{"action":"UPDATE","confidence":0.9,"update_action":"ADJUST_SL","new_stop":true}'
        )
        self.assertEqual(result["action"], "UPDATE")
        self.assertEqual(result["update_action"], "HOLD")
        self.assertIsNone(result["new_stop"])



    def _open_position_test_database(self, directory):
        db_path = Path(directory) / "close_atomic_test.sqlite3"
        with patch.object(bot, "DB_PATH", db_path):
            con = bot.db()
        con.execute("""INSERT INTO state
            (symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee,direction,
             initial_stop,tp_activated,entry_ts,exit_policy,exit_be_triggered,exit_trailing_active,
             exit_peak_price,exit_trough_price)
            VALUES('BTCUSDT',0,1,100,98,NULL,NULL,10,10,0.055,'LONG',
                   98,0,'2026-12-27T00:00:00+00:00','THREE_STAGE',0,0,100,100)""")
        con.execute("""INSERT INTO position_risk
            (symbol,updated_at,mark_price,liquidation_price,mmr,mm_deduction,risk_limit_value,
             risk_lower_limit,risk_tier_id,max_leverage,distance_pct,status,detail)
            VALUES('BTCUSDT','2026-12-27T00:00:00+00:00',100,80,0.005,0,100000,0,1,100,20,'SAFE','test')""")
        con.commit()
        return con

    def test_close_position_rolls_back_all_changes_when_trade_insert_fails(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as directory:
            con = self._open_position_test_database(directory)
            cash_before = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
            con.execute("""CREATE TRIGGER reject_trade_insert BEFORE INSERT ON trades
                           BEGIN SELECT RAISE(ABORT, 'simulated trade history write failure'); END""")
            con.commit()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated trade history write failure"):
                bot.close_position(con, "BTCUSDT", 101.0, "TEST_CLOSE")
            cash_after = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
            qty_after = float(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0])
            self.assertAlmostEqual(cash_after, cash_before, places=10)
            self.assertAlmostEqual(qty_after, 1.0, places=10)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM entry_cooldowns").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM position_risk WHERE symbol='BTCUSDT'").fetchone()[0], 1)
            con.close()

    def test_close_position_commits_trade_cash_state_and_cooldown_together(self):
        with tempfile.TemporaryDirectory() as directory:
            con = self._open_position_test_database(directory)
            cash_before = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
            pnl = bot.close_position(con, "BTCUSDT", 101.0, "TEST_CLOSE")
            cash_after = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()[0])
            self.assertGreater(pnl, 0)
            self.assertGreater(cash_after, cash_before)
            self.assertAlmostEqual(float(con.execute("SELECT qty FROM state WHERE symbol='BTCUSDT'").fetchone()[0]), 0.0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM trades WHERE symbol='BTCUSDT'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM entry_cooldowns WHERE symbol='BTCUSDT'").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM position_risk WHERE symbol='BTCUSDT'").fetchone()[0], 0)
            con.close()

    def test_portfolio_equity_fails_closed_on_corrupt_open_position_and_quote(self):
        import sqlite3
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE portfolio(id INTEGER PRIMARY KEY, cash REAL)")
        con.execute("INSERT INTO portfolio VALUES(1,200)")
        con.execute("""CREATE TABLE state(
            symbol TEXT, qty REAL, entry REAL, margin REAL, entry_fee REAL, direction TEXT,
            strategy_source TEXT DEFAULT 'MAIN')""")
        con.execute(
            "INSERT INTO state(symbol,qty,entry,margin,entry_fee,direction) "
            "VALUES('BTCUSDT',1,100,10,0.05,'SIDEWAYS')"
        )
        with self.assertRaisesRegex(ValueError, "invalid direction"):
            bot.portfolio_equity(con, {"BTCUSDT": 101})
        con.execute("UPDATE state SET direction='LONG'")
        with self.assertRaisesRegex(ValueError, "mark price"):
            bot.portfolio_equity(con, {"BTCUSDT": float("nan")})
        con.close()

if __name__ == "__main__":
    unittest.main(verbosity=2)
