#!/usr/bin/env python3
"""Idempotent SQLite schema migration for the PAPER 3-stage exit policy."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sqlite3
import sys
from pathlib import Path

VERSION = "5.10.6-mtf2-exit3"
STATE_COLUMNS = {
    "exit_policy": "TEXT DEFAULT 'LEGACY'",
    "exit_peak_price": "REAL",
    "exit_trough_price": "REAL",
    "exit_be_triggered": "INTEGER DEFAULT 0",
    "exit_trailing_active": "INTEGER DEFAULT 0",
    "exit_last_candle_open_ms": "INTEGER",
}
TRADE_COLUMNS = {
    "exit_policy": "TEXT",
    "exit_stage": "TEXT",
    "exit_be_triggered": "INTEGER",
    "exit_trailing_active": "INTEGER",
    "exit_peak_price": "REAL",
    "exit_trough_price": "REAL",
}
PROTECTED_POSITION_FIELDS = (
    "symbol", "qty", "entry", "stop", "target", "margin", "leverage", "entry_fee",
    "direction", "initial_stop", "tp_activated", "entry_ts", "last_candle"
)
COUNT_TABLES = ("trades", "market_candles", "market_mtf_candles", "market_mtf_decision_snapshots")


def table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def count_if_exists(con: sqlite3.Connection, name: str):
    return con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] if table_exists(con, name) else None


def snapshot_open_positions(con: sqlite3.Connection):
    columns = {r[1] for r in con.execute("PRAGMA table_info(state)")}
    selected = [c for c in PROTECTED_POSITION_FIELDS if c in columns]
    return [tuple(row) for row in con.execute(
        f"SELECT {','.join(selected)} FROM state WHERE qty>0 ORDER BY symbol"
    )], selected


def add_missing_columns(con: sqlite3.Connection, table: str, definitions: dict[str, str]):
    existing = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
    added = []
    for name, declaration in definitions.items():
        if name not in existing:
            con.execute(f'ALTER TABLE "{table}" ADD COLUMN "{name}" {declaration}')
            added.append(name)
    return added


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-dir", required=True, help="Version directory being upgraded")
    parser.add_argument("--db", required=True, help="SQLite DB inside that version directory")
    args = parser.parse_args()

    project = Path(args.project_dir).expanduser().resolve()
    db_path = Path(args.db).expanduser().resolve()
    version_file = project / "VERSION"
    if not version_file.is_file() or version_file.read_text(encoding="utf-8").strip() != VERSION:
        raise SystemExit(f"ERROR: {version_file} must contain {VERSION}")
    if not db_path.is_file():
        raise SystemExit(f"ERROR: DB not found: {db_path}")
    try:
        db_path.relative_to(project)
    except ValueError:
        raise SystemExit("ERROR: DB must be located inside the version directory")

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(db_path.name + f".backup-before-{VERSION}-{stamp}")

    source = sqlite3.connect(str(db_path), timeout=30)
    source.row_factory = sqlite3.Row
    backup = sqlite3.connect(str(backup_path))
    try:
        source.backup(backup, pages=4096, sleep=0.01)
        backup.commit()
    finally:
        backup.close()

    before_check = source.execute("PRAGMA quick_check").fetchone()[0]
    if before_check != "ok":
        source.close()
        raise SystemExit(f"ERROR: source DB quick_check failed: {before_check}")
    if not table_exists(source, "state") or not table_exists(source, "trades"):
        source.close()
        raise SystemExit("ERROR: expected state/trades tables are missing")

    open_before, protected_cols = snapshot_open_positions(source)
    counts_before = {t: count_if_exists(source, t) for t in COUNT_TABLES}

    added_state = []
    added_trades = []
    try:
        source.execute("BEGIN IMMEDIATE")
        added_state = add_missing_columns(source, "state", STATE_COLUMNS)
        added_trades = add_missing_columns(source, "trades", TRADE_COLUMNS)
        # Never silently retrofit already-open positions; they stay on their stored/legacy exit policy.
        source.execute(
            "UPDATE state SET exit_policy='LEGACY' WHERE qty>0 AND (exit_policy IS NULL OR TRIM(exit_policy)='')"
        )
        source.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        source.execute(
            "INSERT INTO app_meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            ("three_stage_exit_schema_v1", VERSION),
        )
        source.execute("PRAGMA user_version=5106203")
        source.commit()

        after_check = source.execute("PRAGMA quick_check").fetchone()[0]
        if after_check != "ok":
            raise RuntimeError(f"migrated DB quick_check failed: {after_check}")
        open_after, _ = snapshot_open_positions(source)
        if open_before != open_after:
            raise RuntimeError("open position fields changed during schema migration")
        counts_after = {t: count_if_exists(source, t) for t in COUNT_TABLES}
        if counts_before != counts_after:
            raise RuntimeError(f"historical row counts changed: {counts_before} -> {counts_after}")
        policies = [tuple(r) for r in source.execute(
            "SELECT exit_policy,COUNT(*) FROM state WHERE qty>0 GROUP BY exit_policy ORDER BY exit_policy"
        )]
    except Exception:
        source.rollback()
        source.close()
        # Restore the copied version DB from its verified pre-migration backup.
        shutil.copy2(backup_path, db_path)
        raise
    finally:
        try:
            source.close()
        except Exception:
            pass

    result = {
        "version": VERSION,
        "db": str(db_path),
        "backup": str(backup_path),
        "quick_check": "ok",
        "open_positions_preserved": len(open_before),
        "open_position_fields_checked": protected_cols,
        "open_position_exit_policies": policies,
        "counts_before": counts_before,
        "counts_after": counts_after,
        "state_columns_added": added_state,
        "trade_columns_added": added_trades,
        "new_entry_policy": "BE_TRAIL_3STAGE_V1",
        "existing_open_positions": "LEGACY / unchanged",
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("MIGRATION PASSED")


if __name__ == "__main__":
    main()
