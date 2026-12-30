#!/usr/bin/env python3
"""Additive persistence for closed 1h/4h/1d market context snapshots.

This module is deliberately passive: it stores market data already fetched by
ai_paper_trader.py. It does not fetch prices, make trading decisions, or place
orders. All timestamps are UTC Unix milliseconds from Bybit V5 klines.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any, Mapping

TIMEFRAMES = ("1h", "4h", "1d")
SCHEMA_VERSION = "1"
INDICATOR_VERSION = "indicators.compute_features.v5.10.7.6-core-warmup"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_safe(value: Any) -> Any:
    """Convert pandas/numpy/scalar/container values to strict JSON-compatible values."""
    if value is None:
        return None
    if isinstance(value, Mapping):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if hasattr(value, "item"):
        try:
            value = value.item()
        except Exception:
            pass
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (str, int, bool)):
        return value
    try:
        # pandas NaT / numpy NaN-like values
        if value != value:
            return None
    except Exception:
        pass
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)


def _safe_float(source: Mapping[str, Any] | None, key: str):
    if not source or key not in source:
        return None
    value = json_safe(source.get(key))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def ensure_schema(con: sqlite3.Connection) -> None:
    """Create new tables/indexes only; never alters or rewrites trading tables."""
    con.execute("""CREATE TABLE IF NOT EXISTS market_mtf_candles (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL CHECK(timeframe IN ('1h','4h','1d')),
        candle_open_ms INTEGER NOT NULL,
        candle_close_ms INTEGER NOT NULL,
        open REAL, high REAL, low REAL, close REAL,
        volume REAL, turnover REAL,
        first_seen_ts TEXT NOT NULL,
        PRIMARY KEY(symbol, timeframe, candle_open_ms)
    )""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_market_mtf_candles_close
        ON market_mtf_candles(symbol, timeframe, candle_close_ms)""")

    con.execute("""CREATE TABLE IF NOT EXISTS market_mtf_decision_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol TEXT NOT NULL,
        decision_candle_open_ms INTEGER NOT NULL,
        decision_candle_close_ms INTEGER NOT NULL,
        timeframe TEXT NOT NULL CHECK(timeframe IN ('1h','4h','1d')),
        source_candle_open_ms INTEGER,
        source_candle_close_ms INTEGER,
        source_lag_minutes REAL,
        status TEXT NOT NULL,
        raw_candle_count INTEGER,
        feature_candle_count INTEGER,
        candidate_action TEXT,
        local_action TEXT,
        trading_mode TEXT,
        confidence REAL,
        gate_passed INTEGER,
        gate_reason TEXT,
        decision_price REAL,
        held_position_direction TEXT,
        trend TEXT,
        close REAL,
        ema20 REAL, ema50 REAL, ema200 REAL,
        rsi REAL, adx REAL, macd_hist REAL, atr REAL,
        volume_ratio REAL, support_20 REAL, resistance_20 REAL,
        context_json TEXT NOT NULL,
        features_json TEXT,
        error_reason TEXT,
        app_version TEXT,
        indicator_version TEXT NOT NULL,
        recorded_at TEXT NOT NULL,
        UNIQUE(symbol, decision_candle_open_ms, timeframe)
    )""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_market_mtf_decision_time
        ON market_mtf_decision_snapshots(decision_candle_close_ms, symbol)""")
    con.execute("""CREATE INDEX IF NOT EXISTS idx_market_mtf_source_time
        ON market_mtf_decision_snapshots(symbol, timeframe, source_candle_close_ms)""")

    con.execute("""CREATE TABLE IF NOT EXISTS market_mtf_capture_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""")
    con.execute("""INSERT INTO market_mtf_capture_meta(key,value)
        VALUES('schema_version', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
        (SCHEMA_VERSION,))


def _normalise_raw_rows(raw_rows):
    cleaned = []
    for row in raw_rows or []:
        if not isinstance(row, Mapping):
            continue
        try:
            open_ms = int(json_safe(row.get("open_time")))
            close_ms = int(json_safe(row.get("close_time")))
        except (TypeError, ValueError, OverflowError):
            continue
        if open_ms <= 0 or close_ms <= open_ms:
            continue
        vals = {}
        for field in ("open", "high", "low", "close", "volume", "turnover"):
            vals[field] = _safe_float(row, field)
        if any(vals[k] is None for k in ("open", "high", "low", "close", "volume")):
            continue
        cleaned.append((open_ms, close_ms, vals))
    # Deterministic order, without duplicate candle starts.
    by_open = {item[0]: item for item in cleaned}
    return [by_open[k] for k in sorted(by_open)]


def _persist_missing_candles(con, symbol: str, timeframe: str, raw_rows, recorded_at: str) -> int:
    rows = _normalise_raw_rows(raw_rows)
    if not rows:
        return 0
    opens = [r[0] for r in rows]
    # Fetch existing keys in one bounded query; Bybit returns at most 300 candles.
    placeholders = ",".join("?" for _ in opens)
    existing = {
        int(r[0]) for r in con.execute(
            f"SELECT candle_open_ms FROM market_mtf_candles "
            f"WHERE symbol=? AND timeframe=? AND candle_open_ms IN ({placeholders})",
            [symbol, timeframe, *opens],
        ).fetchall()
    }
    to_insert = []
    for open_ms, close_ms, v in rows:
        if open_ms in existing:
            continue
        to_insert.append((
            symbol, timeframe, open_ms, close_ms,
            v["open"], v["high"], v["low"], v["close"],
            v["volume"], v["turnover"], recorded_at,
        ))
    if to_insert:
        con.executemany("""INSERT OR IGNORE INTO market_mtf_candles
            (symbol,timeframe,candle_open_ms,candle_close_ms,open,high,low,close,
             volume,turnover,first_seen_ts)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", to_insert)
    return len(to_insert)


def persist_decision_snapshot(
    con: sqlite3.Connection,
    *,
    symbol: str,
    decision_candle_open_ms: int,
    decision_candle_close_ms: int,
    capture_by_timeframe: Mapping[str, Any] | None,
    context_by_timeframe: Mapping[str, Any] | None,
    mtf_error: str | None = None,
    app_version: str = "unknown",
    candidate_action: str | None = None,
    local_action: str | None = None,
    trading_mode: str | None = None,
    confidence: float | None = None,
    gate_passed: bool | None = None,
    gate_reason: str | None = None,
    decision_price: float | None = None,
    held_position_direction: str | None = None,
    record_decision_snapshots: bool = True,
) -> dict[str, int]:
    """Persist raw MTF candle history and the exact MTF view used for a 15m decision.

    The decision snapshot is one row per symbol/15m candle/timeframe. It keeps
    the source timeframe's last closed candle timestamp so later analysis can
    verify that no future candle leaked into the decision.
    """
    symbol = str(symbol).upper()
    decision_open = int(decision_candle_open_ms)
    decision_close = int(decision_candle_close_ms)
    if decision_open <= 0 or decision_close <= decision_open:
        raise ValueError("Invalid 15m decision candle timestamps")

    captures = capture_by_timeframe or {}
    contexts = context_by_timeframe or {}
    now = _utc_now()
    raw_inserted = 0
    snapshots_inserted = 0

    for timeframe in TIMEFRAMES:
        capture = captures.get(timeframe) or {}
        context = contexts.get(timeframe) or {}
        if not isinstance(capture, Mapping):
            capture = {}
        if not isinstance(context, Mapping):
            context = {}

        raw_inserted += _persist_missing_candles(
            con, symbol, timeframe, capture.get("raw_rows") or [], now
        )

        # Raw bars are retained for all scanned symbols. Full indicator snapshots
        # are stored only for BUY/SELL candidates, avoiding unnecessary DB growth.
        if not record_decision_snapshots:
            continue

        latest = capture.get("latest_features") or {}
        if not isinstance(latest, Mapping):
            latest = {}

        status = str(capture.get("status") or "").upper()
        error_reason = capture.get("error_reason") or context.get("reason") or mtf_error
        source_open = None
        source_close = None
        lag_minutes = None
        try:
            if latest.get("open_time") is not None:
                source_open = int(json_safe(latest.get("open_time")))
            if latest.get("close_time") is not None:
                source_close = int(json_safe(latest.get("close_time")))
        except (TypeError, ValueError, OverflowError):
            source_open = source_close = None

        if not status:
            status = "OK" if context.get("trend") not in (None, "UNAVAILABLE") else "UNAVAILABLE"
        if status == "OK" and (source_close is None or source_open is None):
            status = "MISSING_SOURCE_TIMESTAMP"
            error_reason = error_reason or "The feature snapshot has no source candle timestamps."
        if status == "OK" and source_close > decision_close:
            # This should never occur because higher_timeframe_context filters by
            # the 15m close timestamp. Do not silently store a look-ahead snapshot.
            status = "FUTURE_CANDLE_BLOCKED"
            error_reason = (
                f"Source candle close {source_close} is later than decision close {decision_close}."
            )
            source_open = source_close = None
            latest = {}  # Discard future feature values as well as future timestamps.
        if source_close is not None:
            lag_minutes = max(0.0, (decision_close - source_close) / 60000.0)

        feature_json = None
        if latest:
            feature_json = json.dumps(json_safe(dict(latest)), ensure_ascii=False,
                                      separators=(",", ":"), allow_nan=False)
        context_json = json.dumps(json_safe(dict(context)), ensure_ascii=False,
                                  separators=(",", ":"), allow_nan=False)

        values = (
            symbol, decision_open, decision_close, timeframe,
            source_open, source_close, lag_minutes, status,
            int(capture.get("raw_candle_count") or len(capture.get("raw_rows") or [])),
            int(capture.get("feature_candle_count") or 0),
            str(candidate_action or "")[:12] or None,
            str(local_action or "")[:12] or None,
            str(trading_mode or "")[:12] or None,
            float(confidence) if confidence is not None else None,
            int(bool(gate_passed)) if gate_passed is not None else None,
            str(gate_reason)[:500] if gate_reason else None,
            float(decision_price) if decision_price is not None else None,
            str(held_position_direction)[:12] if held_position_direction else None,
            context.get("trend"),
            _safe_float(latest, "close"),
            _safe_float(latest, "ema20"), _safe_float(latest, "ema50"), _safe_float(latest, "ema200"),
            _safe_float(latest, "rsi"), _safe_float(latest, "adx"), _safe_float(latest, "macd_hist"),
            _safe_float(latest, "atr"),
            _safe_float(context, "volume_ratio") if context.get("volume_ratio") is not None else _safe_float(latest, "volume_ratio"),
            _safe_float(latest, "support_20"), _safe_float(latest, "resistance_20"),
            context_json, feature_json, str(error_reason)[:500] if error_reason else None,
            str(app_version)[:40], INDICATOR_VERSION, now,
        )
        cur = con.execute("""INSERT OR IGNORE INTO market_mtf_decision_snapshots
            (symbol,decision_candle_open_ms,decision_candle_close_ms,timeframe,
             source_candle_open_ms,source_candle_close_ms,source_lag_minutes,status,
             raw_candle_count,feature_candle_count,
             candidate_action,local_action,trading_mode,confidence,gate_passed,gate_reason,decision_price,held_position_direction,
             trend,close,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,support_20,resistance_20,
             context_json,features_json,error_reason,app_version,indicator_version,recorded_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", values)
        snapshots_inserted += max(0, cur.rowcount or 0)

    return {"raw_candles_inserted": raw_inserted,
            "decision_snapshots_inserted": snapshots_inserted}


def table_counts(con: sqlite3.Connection) -> dict[str, int]:
    """Convenience helper used by upgrade validation and diagnostics."""
    counts = {}
    for table in ("market_mtf_candles", "market_mtf_decision_snapshots"):
        try:
            counts[table] = int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        except sqlite3.OperationalError:
            counts[table] = 0
    return counts
