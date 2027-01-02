#!/usr/bin/env python3
"""Dashboard build label regression tests for V5.10.7.2."""
from __future__ import annotations

import unittest
from pathlib import Path
import tempfile

import dashboard


class DashboardBuildVersionTests(unittest.TestCase):
    def test_sidebar_uses_active_version_directory(self):
        client = dashboard.app.test_client()
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn(f"BUILD&nbsp; {dashboard.APP_BUILD_VERSION}", html)
        self.assertNotIn("BUILD&nbsp; V5.10.6", html)
        self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_build_info_api_matches_active_directory(self):
        client = dashboard.app.test_client()
        response = client.get("/api/build-info")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["build_version"], dashboard.APP_BUILD_VERSION)
        self.assertEqual(payload["version_directory"], dashboard.ROOT.name)
        self.assertEqual(payload["version_directory"], "v5.10.7.2")
        self.assertEqual(payload["version_file"], "5.10.7.2")
        self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_active_directory_is_source_of_truth_if_version_file_mismatches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "v5.10.7.2"
            root.mkdir()
            (root / "VERSION").write_text("5.10.6\n", encoding="utf-8")
            self.assertEqual(dashboard._resolve_active_build_version(root), "V5.10.7.2")

    def test_non_version_directory_falls_back_to_version_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dev"
            root.mkdir()
            (root / "VERSION").write_text("5.10.7.2\n", encoding="utf-8")
            self.assertEqual(dashboard._resolve_active_build_version(root), "V5.10.7.2")

    def test_missing_version_is_explicit_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dev"
            root.mkdir()
            self.assertEqual(dashboard._resolve_active_build_version(root), "UNKNOWN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
