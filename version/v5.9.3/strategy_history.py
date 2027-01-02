#!/usr/bin/env python3
"""Persistent, versioned snapshots for the Strategy Performance page.

The store lives outside versioned application folders so upgrades do not erase
prior version test results. Metrics are snapshots; live test engines remain in
their own databases.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _store_path() -> Path:
    root = Path.home() / "autotrading" / "strategies"
    root.mkdir(parents=True, exist_ok=True)
    return root / "strategy_version_history.sqlite3"


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(_store_path(), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("""
        CREATE TABLE IF NOT EXISTS version_snapshots (
            version TEXT PRIMARY KEY,
            first_seen_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        )
    """)
    con.commit()
    return con


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_version_snapshot(version: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Upsert only this build's latest snapshot; previous versions remain immutable."""
    version = str(version or "unknown").strip()
    now = _now()
    con = _connect()
    try:
        row = con.execute(
            "SELECT first_seen_at,updated_at,payload_json FROM version_snapshots WHERE version=?", (version,)
        ).fetchone()
        first_seen = row["first_seen_at"] if row else now
        serializable = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
        payload_json = json.dumps(serializable, ensure_ascii=False, separators=(",", ":"))
        # Do not make the displayed 'last updated' time drift on a UI-only refresh.
        changed = row is None or row["payload_json"] != payload_json
        updated_at = now if changed else row["updated_at"]
        if changed:
            con.execute(
                "INSERT INTO version_snapshots(version,first_seen_at,updated_at,payload_json) VALUES(?,?,?,?) "
                "ON CONFLICT(version) DO UPDATE SET updated_at=excluded.updated_at,payload_json=excluded.payload_json",
                (version, first_seen, updated_at, payload_json)
            )
            con.commit()
        return {"version": version, "first_seen_at": first_seen, "updated_at": updated_at, **serializable}
    finally:
        con.close()


def load_version_snapshots() -> list[dict[str, Any]]:
    con = _connect()
    try:
        rows = con.execute(
            "SELECT version,first_seen_at,updated_at,payload_json FROM version_snapshots ORDER BY rowid DESC"
        ).fetchall()
        out = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"] or "{}")
            except (TypeError, ValueError):
                payload = {}
            out.append({
                "version": row["version"],
                "first_seen_at": row["first_seen_at"],
                "updated_at": row["updated_at"],
                **payload,
            })
        return out
    finally:
        con.close()
