#!/usr/bin/env python3
"""Dashboard build label regression tests for V5.10.7.8."""
from __future__ import annotations

import unittest
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import dashboard


class DashboardBuildVersionTests(unittest.TestCase):
    def test_sidebar_uses_active_version_directory(self):
        with patch.object(dashboard, "_ensure_monitor_collector"):
            client = dashboard.app.test_client()
            response = client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn(f"BUILD&nbsp; {dashboard.APP_BUILD_VERSION}", html)
        self.assertNotIn("BUILD&nbsp; V5.10.6", html)
        self.assertIn("HULL 5m / 15m signalai atidaro pozicijas pagrindiniame bendrame PAPER portfelyje", html)
        self.assertIn("hull_15m_breakeven_roi_pct", html)
        self.assertIn("Perkelti SL į breakeven nuo ROI", html)
        self.assertNotIn("Hull + AlphaTrend · Forward PAPER", html)
        self.assertNotIn("hullOpenPositions", html)
        self.assertIn("3-stage BE + trailing naujiems įėjimams išjungtas", html)
        self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_build_info_api_matches_active_directory(self):
        with patch.object(dashboard, "_ensure_monitor_collector"):
            client = dashboard.app.test_client()
            response = client.get("/api/build-info")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["build_version"], dashboard.APP_BUILD_VERSION)
        self.assertEqual(payload["version_directory"], dashboard.ROOT.name)
        self.assertEqual(payload["version_directory"], "v5.10.7.8")
        self.assertEqual(payload["version_file"], "5.10.7.8")
        self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_active_directory_is_source_of_truth_if_version_file_mismatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "v5.10.7.4"
            root.mkdir()
            (root / "VERSION").write_text("5.10.6\n", encoding="utf-8")
            self.assertEqual(dashboard._resolve_active_build_version(root), "V5.10.7.4")

    def test_non_version_directory_falls_back_to_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dev"
            root.mkdir()
            (root / "VERSION").write_text("5.10.7.4\n", encoding="utf-8")
            self.assertEqual(dashboard._resolve_active_build_version(root), "V5.10.7.4")

    def test_version_directory_is_used_when_version_file_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "v5.10.7.4"
            root.mkdir()
            self.assertEqual(dashboard._resolve_active_build_version(root), "V5.10.7.4")

    def test_missing_version_is_explicit_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dev"
            root.mkdir()
            self.assertEqual(dashboard._resolve_active_build_version(root), "UNKNOWN")


    @staticmethod
    def _api_response(payload):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: payload,
        )

    @staticmethod
    def _instrument(symbol, base, **overrides):
        row = {
            "symbol": symbol, "baseCoin": base, "status": "Trading",
            "quoteCoin": "USDT", "settleCoin": "USDT",
            "contractType": "LinearPerpetual", "symbolType": "",
            "marketRegion": "", "underlyingTicker": "", "tags": [],
        }
        row.update(overrides)
        return row

    def test_dashboard_assets_use_shared_classifier_and_documented_request_params(self):
        pages = [
            {"retCode": 0, "result": {"list": [
                self._instrument("BTCUSDT", "BTC"),
                self._instrument("TUSDT", "T"),
                self._instrument("TSLAUSDT", "TSLA", symbolType="US",
                                 marketRegion="US", underlyingTicker="TSLA"),
            ], "nextPageCursor": "cursor-2"}},
            {"retCode": 0, "result": {"list": [
                self._instrument("ETHUSDT", "ETH"),
            ], "nextPageCursor": ""}},
        ]
        calls = []

        def fake_get(url, params, timeout):
            calls.append((url, dict(params), timeout))
            return self._api_response(pages.pop(0))

        with patch.object(dashboard, "ASSETS", []), \
             patch.object(dashboard, "ALLOWED_SYMBOLS", set()), \
             patch.object(dashboard, "_assets_cache_at", 0.0), \
             patch.object(dashboard.requests, "get", side_effect=fake_get):
            assets = dashboard.refresh_assets(force=True)
            self.assertEqual([x["symbol"] for x in assets],
                             ["BTCUSDT", "ETHUSDT", "TUSDT"])
            self.assertEqual(dashboard.ALLOWED_SYMBOLS, {"BTCUSDT", "ETHUSDT", "TUSDT"})

        self.assertEqual(calls[0][1], {"category": "linear", "limit": 1000})
        self.assertEqual(calls[1][1], {"category": "linear", "limit": 1000, "cursor": "cursor-2"})
        self.assertTrue(all("settleCoin" not in call[1] for call in calls))

    def test_dashboard_asset_refresh_failure_preserves_last_good_cache(self):
        old_assets = [{"symbol": "OLDUSDT", "name": "OLD", "ticker": "OLD"}]
        old_allowed = {"OLDUSDT"}
        old_cache_time = 123.0
        with patch.object(dashboard, "ASSETS", old_assets.copy()), \
             patch.object(dashboard, "ALLOWED_SYMBOLS", old_allowed.copy()), \
             patch.object(dashboard, "_assets_cache_at", old_cache_time), \
             patch.object(dashboard.requests, "get", side_effect=dashboard.requests.Timeout("offline")):
            with self.assertRaises(dashboard.requests.Timeout):
                dashboard.refresh_assets(force=True)
            self.assertEqual(dashboard.ASSETS, old_assets)
            self.assertEqual(dashboard.ALLOWED_SYMBOLS, old_allowed)
            self.assertEqual(dashboard._assets_cache_at, old_cache_time)

    def test_dashboard_ticker_cache_keeps_all_valid_linear_symbols_and_filters_bad_quotes(self):
        last, mark = dashboard._normalise_linear_ticker_rows([
            {"symbol": "BTCUSDT", "lastPrice": "50000", "markPrice": "50001"},
            {"symbol": "XAGUSDT", "lastPrice": "30", "markPrice": "30.1"},
            {"symbol": "NANUSDT", "lastPrice": "NaN", "markPrice": "1"},
            {"symbol": "ZEROUSDT", "lastPrice": "0", "markPrice": "0"},
            {"symbol": "BADMARKUSDT", "lastPrice": "2", "markPrice": "Infinity"},
            {"symbol": "", "lastPrice": "10", "markPrice": "10"},
            None,
        ])
        self.assertEqual(last, {"BTCUSDT": 50000.0, "XAGUSDT": 30.0, "BADMARKUSDT": 2.0})
        self.assertEqual(mark, {"BTCUSDT": 50001.0, "XAGUSDT": 30.1})

    def test_dashboard_ticker_refresh_is_atomic_when_api_response_is_invalid(self):
        old_last = {"BTCUSDT": 50000.0}
        old_mark = {"BTCUSDT": 50001.0}
        old_time = 99.0
        response = self._api_response({"retCode": 0, "result": {"list": []}})
        with patch.object(dashboard, "_ticker_cache", old_last.copy()), \
             patch.object(dashboard, "_ticker_mark_cache", old_mark.copy()), \
             patch.object(dashboard, "_ticker_cache_at", old_time), \
             patch.object(dashboard.requests, "get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "no valid positive Last Prices"):
                dashboard._refresh_bybit_ticker_caches(force=True)
            self.assertEqual(dashboard._ticker_cache, old_last)
            self.assertEqual(dashboard._ticker_mark_cache, old_mark)
            self.assertEqual(dashboard._ticker_cache_at, old_time)

    def test_hull_api_exposes_settings_without_a_separate_portfolio(self):
        payload = {"settings": {}, "enabled": {}}
        with patch.object(dashboard.strategy_forward, "hull_config", return_value=payload), \
             patch.object(dashboard, "bot_status", return_value=True), \
             patch.object(dashboard, "PAUSE_FILE", SimpleNamespace(exists=lambda: True)):
            response = dashboard.app.test_client().get("/api/hull-paper")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertTrue(result["ok"])
        self.assertTrue(result["engine_running"])
        self.assertTrue(result["trading_paused"])
        self.assertEqual(result["config"], payload)
        self.assertNotIn("strategies", result)

    def test_hull_config_api_requires_pause_and_validates_settings(self):
        client = dashboard.app.test_client()
        with patch.object(dashboard, "bot_status", return_value=True), \
             patch.object(dashboard, "PAUSE_FILE", SimpleNamespace(exists=lambda: False)):
            blocked = client.post("/api/hull-paper/config", json={"settings": {"hull_5m_target_r": 1.5}})
        self.assertEqual(blocked.status_code, 409)

        with patch.object(dashboard, "bot_status", return_value=False), \
             patch.object(dashboard.strategy_forward, "update_hull_config",
                          return_value={"settings": {"hull_5m_target_r": 1.5}, "enabled": {}}) as update:
            saved = client.post("/api/hull-paper/config", json={"settings": {"hull_5m_target_r": 1.5}})
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.get_json()["ok"])
        update.assert_called_once_with({"hull_5m_target_r": 1.5})

        with patch.object(dashboard, "bot_status", return_value=False), \
             patch.object(dashboard.strategy_forward, "update_hull_config", side_effect=ValueError("invalid")):
            invalid = client.post("/api/hull-paper/config", json={"settings": {"hull_5m_target_r": -1}})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.get_json()["error"], "invalid")

    def test_dashboard_boot_keeps_engine_paused_when_pause_marker_exists(self):
        with patch.object(dashboard, "PAUSE_FILE", SimpleNamespace(exists=lambda: True)), \
             patch.object(dashboard, "_spawn_paper_engine") as spawn, \
             patch.object(dashboard, "start") as start:
            dashboard._start_paper_engine_on_dashboard_boot()
        spawn.assert_called_once_with()
        start.assert_not_called()

    def test_legacy_forward_hull_chart_endpoint_is_not_exposed(self):
        response = dashboard.app.test_client().get("/api/hull-paper/position/90001/chart")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
