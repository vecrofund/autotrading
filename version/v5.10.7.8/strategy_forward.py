#!/usr/bin/env python3
"""Isolated forward PAPER strategy observer.

This module never submits orders and never writes to the live PAPER trading DB.
It creates independent virtual portfolios in ~/autotrading/strategies/forward_paper.sqlite3.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

LOCK = threading.RLock()
HULL_READ_LOCK = threading.RLock()
STRATEGY_NAMES = {
    "CURRENT_GATE": "Current Gate / LOCAL Engine",
    "CURRENT_GATE_NO_CHASE": "No-Chase",
    "SHORT_CONTINUATION_BASE": "SHORT Continuation Base",
    "SHORT_CONTINUATION_30_12": "SHORT Continuation 30 / 1.2",
    "SHORT_CONTINUATION_35_12": "SHORT Continuation 35 / 1.2",
    "SHORT_MIXED_CONTINUATION": "SHORT Mixed Continuation",
    "SHORT_OVERSOLD_BREAKDOWN": "SHORT Oversold Breakdown",
    "SHORT_OVERSOLD_BREAKDOWN_EXTENDED": "SHORT Oversold Breakdown Extended",
    "LONG_CONFIRMATION": "LONG Confirmation",
    "LONG_MIXED_BREAKOUT_SIMPLE": "LONG Mixed Breakout",
    "LONG_MIXED_BREAKOUT_RETEST": "LONG Mixed Breakout Retest",
    "LONG_FILTER_B_VOLUME_12": "LONG Filter B · Volume ≥1.2",
    "LONG_NO_CHASE_VOLUME_12": "LONG No-Chase + Volume ≥1.2",
    "LONG_FILTER_C_ADX_30": "LONG Filter C · ADX ≥30",
    "LONG_FILTER_E_VOLUME_ADX": "LONG Filter E · Volume + ADX",
    "LONG_FILTER_H_ALL_THREE": "LONG Filter H · All three filters",
    "CURRENT_GATE_PARTIAL_30_70": "Current Gate · 30% at 2R / 70% runner",
    "LENS_TREND_ALIGNMENT": "Lens · Trend Alignment",
    "LENS_MOMENTUM_VOLUME": "Lens · Momentum + Volume",
    "LENS_PULLBACK_ENTRY": "Lens · EMA20 Pullback Zone",
    "LENS_BREAKOUT_CONFIRMATION": "Lens · Breakout Confirmation",
    "LENS_EXHAUSTION_GUARD": "Lens · Anti-Exhaustion",
    "LENS_LIQUIDITY_SWEEP": "Lens · Liquidity Sweep",
    "LENS_FAILED_BREAKOUT": "Lens · Failed Breakout",
    "LENS_BREAKOUT_RETEST": "Lens · Breakout + Retest",
    "LENS_FVG_ORDER_BLOCK": "Lens · FVG + Order Block",
    "LENS_VWAP_ANALYSIS": "Lens · VWAP Analysis",
    "LENS_RELATIVE_STRENGTH": "Lens · Relative Strength",
    "LENS_BTC_CORRELATION": "Lens · BTC Correlation",
    "LENS_CVD_DIVERGENCE": "Lens · CVD Divergence",
    "LENS_OPEN_INTEREST": "Lens · Open Interest",
    "LENS_VOLATILITY_SQUEEZE": "Lens · Volatility Squeeze",
    "LENS_MEAN_REVERSION": "Lens · Mean Reversion",
    "LENS_TREND_PULLBACK": "Lens · Trend Pullback",
    "LENS_MARKET_STRUCTURE_SHIFT": "Lens · Market Structure Shift",
    "LENS_LIQUIDATION_CASCADE": "Lens · Liquidation Cascade",
    "LENS_STATISTICAL_MOMENTUM": "Lens · Statistical Momentum",
    "HULL_ALPHA_TREND_5M": "Hull + AlphaTrend · 5m",
    "HULL_ALPHA_TREND_15M_TP120": "Hull + AlphaTrend · 15m TP120",
}
HULL_ALPHA_15M_KEY = "HULL_ALPHA_TREND_15M_TP120"
HULL_ALPHA_5M_KEY = "HULL_ALPHA_TREND_5M"
HULL_ALPHA_KEYS = {HULL_ALPHA_5M_KEY, HULL_ALPHA_15M_KEY}
LIVE_REFERENCE = {
    "CURRENT_GATE",
    "LENS_TREND_ALIGNMENT", "LENS_MOMENTUM_VOLUME", "LENS_PULLBACK_ENTRY",
    "LENS_BREAKOUT_CONFIRMATION", "LENS_EXHAUSTION_GUARD",
}
EXPERIMENTS = set(STRATEGY_NAMES) - LIVE_REFERENCE
LENS_KEYS = (
    "LENS_LIQUIDITY_SWEEP", "LENS_FAILED_BREAKOUT", "LENS_BREAKOUT_RETEST",
    "LENS_FVG_ORDER_BLOCK", "LENS_VWAP_ANALYSIS", "LENS_RELATIVE_STRENGTH",
    "LENS_BTC_CORRELATION", "LENS_CVD_DIVERGENCE", "LENS_OPEN_INTEREST",
    "LENS_VOLATILITY_SQUEEZE", "LENS_MEAN_REVERSION", "LENS_TREND_PULLBACK",
    "LENS_MARKET_STRUCTURE_SHIFT", "LENS_LIQUIDATION_CASCADE",
    "LENS_STATISTICAL_MOMENTUM",
)

def _paths():
    root = Path.home() / "autotrading" / "strategies"
    return root / "forward_paper.sqlite3", root / "forward_config.json"

def _default_config():
    return {
        "initial_equity": 250.0,
        "margin_pct": 3.0,
        "leverage": 10.0,
        "hull_15m_initial_equity": 300.0,
        "hull_15m_margin_pct": 3.0,
        "hull_15m_leverage": 10.0,
        "hull_hma_length": 40,
        "hull_hma_multiplier": 2.0,
        "hull_alpha_multiplier": 2.0,
        "hull_alpha_period": 60,
        "st_period": 10, "st_multiplier": 3.0, "st_source": "HL2",
        "st_change_atr": True, "st_show_signals": True, "st_highlight": True,
        "hull_5m_symbol_limit": max(0, min(1000, int(os.getenv("HULL_ALPHA_5M_SYMBOL_LIMIT", "0")))),
        "hull_5m_poll_seconds": max(20, int(os.getenv("HULL_ALPHA_5M_POLL_SECONDS", "60"))),
        "hull_5m_max_entry_delay_seconds": max(30, int(os.getenv("HULL_ALPHA_5M_MAX_ENTRY_DELAY_SECONDS", "120"))),
        "hull_5m_max_entry_gap_atr": max(0.05, float(os.getenv("HULL_ALPHA_5M_MAX_ENTRY_GAP_ATR", "0.25"))),
        "hull_5m_require_mtf_alignment": True,
        "hull_5m_target_r": 2.0,
        "hull_5m_margin_pct": 3.6,
        "hull_5m_leverage": 10.0,
        "hull_5m_max_hold_hours": 48.0,
        "hull_15m_symbol_limit": max(0, min(1000, int(os.getenv("HULL_ALPHA_15M_SYMBOL_LIMIT", "0")))),
        "hull_15m_poll_seconds": max(30, int(os.getenv("HULL_ALPHA_15M_POLL_SECONDS", "60"))),
        "hull_15m_max_entry_delay_seconds": max(30, int(os.getenv("HULL_ALPHA_15M_MAX_ENTRY_DELAY_SECONDS", "300"))),
        "hull_15m_breakeven_roi_pct": 35.0,
        "hull_15m_tp_roi_pct": 120.0,
        "hull_15m_tp_fraction": 0.50,
        "stop_atr": 1.8,
        "post_tp_trail_atr": 1.5,
        "max_stop_price_pct": 6.0,
        "max_open_positions": 3,
        "max_total_margin_pct": 9.0,
        "max_hold_hours": 48.0,
        "fee_rate": 0.00055,
        "slippage": 0.00020,
        "cooldown_minutes": 30,
        "hull_stop_atr": 1.8,
        "hull_post_tp_trail_atr": 1.5,
        "hull_max_stop_price_pct": 6.0,
        "hull_max_open_positions": 3,
        "hull_max_total_margin_pct": 10.8,
        "hull_fee_rate": 0.00055,
        "hull_slippage": 0.00020,
        "hull_cooldown_minutes": 30,
        "hull_15m_max_hold_hours": 0.0,
        "long_h_ema20_distance_pct": 2.5,
        "partial_tp_fraction": 0.30,
        "partial_tp_r": 2.0,
        "enabled": {k: True for k in EXPERIMENTS},
    }


_HULL_CONFIG_RANGES = {
    "st_period": (1, 299, True),
    "st_multiplier": (0.1, 100.0, False),
    "hull_hma_length": (2, 200, True),
    "hull_hma_multiplier": (0.1, 5.0, False),
    "hull_alpha_multiplier": (0.1, 5.0, False),
    "hull_alpha_period": (2, 300, True),
    "hull_5m_symbol_limit": (0, 1000, True),
    "hull_5m_poll_seconds": (20, 600, True),
    "hull_5m_max_entry_delay_seconds": (30, 600, True),
    "hull_5m_max_entry_gap_atr": (0.05, 2.0, False),
    "hull_5m_target_r": (0.25, 10.0, False),
    "hull_5m_margin_pct": (0.1, 25.0, False),
    "hull_5m_leverage": (1.0, 10.0, False),
    "hull_5m_max_hold_hours": (0.25, 168.0, False),
    "hull_15m_symbol_limit": (0, 1000, True),
    "hull_15m_poll_seconds": (30, 600, True),
    "hull_15m_max_entry_delay_seconds": (30, 900, True),
    "hull_15m_breakeven_roi_pct": (0.0, 1000.0, False),
    "hull_15m_tp_roi_pct": (20.0, 1000.0, False),
    "hull_15m_tp_fraction": (0.05, 0.95, False),
    "hull_15m_margin_pct": (0.1, 25.0, False),
    "hull_15m_leverage": (1.0, 10.0, False),
    "hull_stop_atr": (0.2, 10.0, False),
    "hull_post_tp_trail_atr": (0.2, 10.0, False),
    "hull_max_stop_price_pct": (0.1, 20.0, False),
    "hull_max_open_positions": (1, 20, True),
    "hull_max_total_margin_pct": (0.1, 50.0, False),
    "hull_fee_rate": (0.0, 0.01, False),
    "hull_slippage": (0.0, 0.01, False),
    "hull_cooldown_minutes": (0, 1440, True),
    "hull_15m_max_hold_hours": (0.0, 168.0, False),
}
_HULL_BOOLEAN_CONFIG_KEYS = {"hull_5m_require_mtf_alignment", "st_change_atr", "st_show_signals", "st_highlight"}
_ST_SOURCES = ("HL2", "OPEN", "HIGH", "LOW", "CLOSE", "HLC3", "OHLC4")


def hull_config():
    cfg = load_config()
    keys = set(_HULL_CONFIG_RANGES) | _HULL_BOOLEAN_CONFIG_KEYS | {"st_source"}
    return {
        "settings": {key: cfg[key] for key in sorted(keys)},
        "enabled": {
            key: bool(cfg["enabled"].get(key, True))
            for key in sorted(HULL_ALPHA_KEYS)
        },
    }


def update_hull_config(updates):
    if not isinstance(updates, dict) or not updates:
        raise ValueError("Pateik bent vieną HULL nustatymą.")
    unknown = set(updates) - set(_HULL_CONFIG_RANGES) - _HULL_BOOLEAN_CONFIG_KEYS - {"st_source"}
    if unknown:
        raise ValueError(f"Nežinomi HULL nustatymai: {', '.join(sorted(map(str, unknown)))}")
    validated = {}
    for key, value in updates.items():
        if key == "st_source":
            if value not in _ST_SOURCES:
                raise ValueError("Netinkamas Supertrend kainos šaltinis.")
            validated[key] = value
            continue
        if key in _HULL_BOOLEAN_CONFIG_KEYS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} turi būti loginė reikšmė.")
            validated[key] = value
            continue
        minimum, maximum, integer = _HULL_CONFIG_RANGES[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f"{key} turi būti baigtinis skaičius.")
        numeric = float(value)
        if numeric < minimum or numeric > maximum or (integer and not numeric.is_integer()):
            suffix = " sveikasis" if integer else ""
            raise ValueError(f"{key} turi būti{suffix} tarp {minimum:g} ir {maximum:g}.")
        validated[key] = int(numeric) if integer else numeric
    with LOCK:
        cfg = load_config()
        cfg.update(validated)
        breakeven_roi = float(cfg["hull_15m_breakeven_roi_pct"])
        if breakeven_roi > 0 and breakeven_roi >= float(cfg["hull_15m_tp_roi_pct"]):
            raise ValueError("HULL 15m breakeven ROI turi būti mažesnis už TP ROI.")
        if breakeven_roi >= float(cfg["hull_15m_leverage"]) * 100.0:
            raise ValueError("HULL 15m breakeven ROI ir svertas sukuria negalimą kainos lygį.")
        short_target_return = float(cfg["hull_15m_tp_roi_pct"]) / 100.0 / float(cfg["hull_15m_leverage"])
        if short_target_return >= 1.0 - float(cfg["hull_fee_rate"]):
            raise ValueError("15m TP ROI ir svertas sukuria negalimą SHORT tikslinę kainą.")
        save_config(cfg)
    return hull_config()


def _config_for_strategy(cfg, key):
    if key not in HULL_ALPHA_KEYS:
        return cfg
    result = cfg.copy()
    result.update({
        "margin_pct": (
            cfg["hull_5m_margin_pct"]
            if key == HULL_ALPHA_5M_KEY
            else cfg["hull_15m_margin_pct"]
        ),
        "leverage": (
            cfg["hull_5m_leverage"]
            if key == HULL_ALPHA_5M_KEY
            else cfg["hull_15m_leverage"]
        ),
        "stop_atr": cfg["hull_stop_atr"],
        "post_tp_trail_atr": cfg["hull_post_tp_trail_atr"],
        "max_stop_price_pct": cfg["hull_max_stop_price_pct"],
        "max_open_positions": cfg["hull_max_open_positions"],
        "max_total_margin_pct": cfg["hull_max_total_margin_pct"],
        "fee_rate": cfg["hull_fee_rate"],
        "slippage": cfg["hull_slippage"],
        "cooldown_minutes": cfg["hull_cooldown_minutes"],
        "partial_tp_fraction": (
            cfg["hull_15m_tp_fraction"]
            if key == HULL_ALPHA_15M_KEY
            else cfg["partial_tp_fraction"]
        ),
        "partial_tp_r": (
            cfg["hull_5m_target_r"]
            if key == HULL_ALPHA_5M_KEY
            else cfg["partial_tp_r"]
        ),
        "max_hold_hours": (
            cfg["hull_5m_max_hold_hours"]
            if key == HULL_ALPHA_5M_KEY
            else cfg["hull_15m_max_hold_hours"]
        ),
    })
    return result

def load_config():
    _, path = _paths()
    path.parent.mkdir(parents=True, exist_ok=True)
    defaults = _default_config()
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(defaults, indent=2), encoding="utf-8")
        tmp.replace(path)
        return defaults
    try:
        user = json.loads(path.read_text(encoding="utf-8"))
        cfg = defaults.copy()
        cfg.update({k: user[k] for k in defaults if k != "enabled" and k in user})
        enabled = defaults["enabled"].copy()
        if isinstance(user.get("enabled"), dict):
            for key in EXPERIMENTS:
                if key in user["enabled"]:
                    enabled[key] = bool(user["enabled"][key])
        cfg["enabled"] = enabled
        return cfg
    except Exception:
        return defaults

def save_config(cfg):
    _, path = _paths()
    path.parent.mkdir(parents=True, exist_ok=True)
    safe = _default_config()
    for key in safe:
        if key != "enabled" and key in cfg:
            safe[key] = cfg[key]
    safe["enabled"].update({k: bool(v) for k, v in cfg.get("enabled", {}).items() if k in EXPERIMENTS})
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(safe, indent=2), encoding="utf-8")
    tmp.replace(path)
    return safe

def set_strategy_enabled(key: str, enabled: bool):
    key = str(key or "").strip().upper()
    if key not in EXPERIMENTS:
        raise ValueError("Šios strategijos negalima perjungti per Forward PAPER.")
    with LOCK:
        cfg = load_config()
        cfg["enabled"][key] = bool(enabled)
        return save_config(cfg)

def _db():
    db_path, _ = _paths()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    _ensure_schema(con)
    return con


def _readonly_db():
    db_path, _ = _paths()
    con = sqlite3.connect(
        f"{db_path.resolve().as_uri()}?mode=ro",
        uri=True,
        timeout=5,
    )
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    return con


def _ensure_schema(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS strategy_accounts(
      strategy_key TEXT PRIMARY KEY, equity REAL NOT NULL, peak_equity REAL NOT NULL,
      realized_pnl REAL NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS strategy_signals(
      id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_key TEXT NOT NULL, symbol TEXT NOT NULL,
      direction TEXT NOT NULL, candle_ts TEXT NOT NULL, price REAL NOT NULL,
      status TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', position_id INTEGER,
      rsi REAL, adx REAL, volume_ratio REAL, atr REAL, ema20_distance_pct REAL,
      created_at TEXT NOT NULL,
      UNIQUE(strategy_key,symbol,candle_ts)
    );
    CREATE TABLE IF NOT EXISTS strategy_positions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_key TEXT NOT NULL, symbol TEXT NOT NULL,
      direction TEXT NOT NULL, signal_ts TEXT NOT NULL, entry_ts TEXT NOT NULL,
      entry_price REAL NOT NULL, qty REAL NOT NULL, margin REAL NOT NULL, leverage REAL NOT NULL,
      entry_fee REAL NOT NULL, initial_stop REAL NOT NULL, stop REAL NOT NULL, target REAL,
      tp_activated INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'OPEN',
      exit_ts TEXT, exit_price REAL, exit_reason TEXT, exit_fee REAL, pnl_usdt REAL, roi_pct REAL,
      highest_price REAL NOT NULL, lowest_price REAL NOT NULL, mfe_pct REAL NOT NULL DEFAULT 0,
      mae_pct REAL NOT NULL DEFAULT 0, last_candle_ts TEXT NOT NULL,
      UNIQUE(strategy_key,symbol,signal_ts)
    );
    CREATE INDEX IF NOT EXISTS idx_forward_positions_open
      ON strategy_positions(strategy_key,status,symbol);
    CREATE INDEX IF NOT EXISTS idx_forward_signals_key_ts
      ON strategy_signals(strategy_key,candle_ts);
    CREATE TABLE IF NOT EXISTS strategy_events(
      id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_key TEXT NOT NULL, symbol TEXT NOT NULL,
      position_id INTEGER, ts TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
      price REAL
    );
    CREATE TABLE IF NOT EXISTS strategy_equity_marks(
      id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_key TEXT NOT NULL, ts TEXT NOT NULL,
      equity REAL NOT NULL, peak_equity REAL NOT NULL, drawdown_pct REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_equity_marks_key_ts ON strategy_equity_marks(strategy_key,ts);
    CREATE TABLE IF NOT EXISTS market_history(
      symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL,
      ema20 REAL, ema50 REAL, atr REAL, resistance REAL, support REAL,
      PRIMARY KEY(symbol,candle_ts)
    );
    CREATE TABLE IF NOT EXISTS signal_lens_reviews(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, direction TEXT NOT NULL,
      lens_key TEXT NOT NULL, passed INTEGER NOT NULL, score REAL NOT NULL,
      reason TEXT NOT NULL, checks_json TEXT NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(symbol,candle_ts,direction,lens_key)
    );
    CREATE INDEX IF NOT EXISTS idx_lens_reviews_key_ts
      ON signal_lens_reviews(lens_key,candle_ts);
    CREATE INDEX IF NOT EXISTS idx_market_history_symbol_ts ON market_history(symbol,candle_ts);
    CREATE TABLE IF NOT EXISTS strategy_5m_market_history(
      symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, open REAL, high REAL, low REAL,
      close REAL NOT NULL, atr REAL, PRIMARY KEY(symbol,candle_ts)
    );
    CREATE TABLE IF NOT EXISTS strategy_15m_market_history(
      symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, open REAL, high REAL, low REAL,
      close REAL NOT NULL, atr REAL, PRIMARY KEY(symbol,candle_ts)
    );
    """)
    # Idempotent schema migration: preserve all existing Forward PAPER data.
    existing_cols = {row[1] for row in con.execute("PRAGMA table_info(strategy_positions)")}
    migrations = {
        "management_mode": "TEXT NOT NULL DEFAULT 'FULL_TRAIL'",
        "initial_qty": "REAL",
        "initial_margin": "REAL",
        "partial_qty": "REAL NOT NULL DEFAULT 0",
        "partial_net_pnl_usdt": "REAL NOT NULL DEFAULT 0",
        "partial_exit_fee": "REAL NOT NULL DEFAULT 0",
        "partial_exit_price": "REAL",
        "partial_exit_ts": "TEXT",
    }
    for col, ddl in migrations.items():
        if col not in existing_cols:
            con.execute(f"ALTER TABLE strategy_positions ADD COLUMN {col} {ddl}")
    con.execute("UPDATE strategy_positions SET initial_qty=qty WHERE initial_qty IS NULL")
    con.execute("UPDATE strategy_positions SET initial_margin=margin WHERE initial_margin IS NULL")
    now = datetime.now(timezone.utc).isoformat()
    defaults = _default_config()
    for key in STRATEGY_NAMES:
        initial_equity = (
            defaults["hull_15m_initial_equity"]
            if key == HULL_ALPHA_15M_KEY
            else defaults["initial_equity"]
        )
        con.execute(
            "INSERT OR IGNORE INTO strategy_accounts(strategy_key,equity,peak_equity,realized_pnl,updated_at) VALUES(?,?,?,?,?)",
            (key, initial_equity, initial_equity, 0.0, now)
        )
        con.execute(
            "INSERT INTO strategy_equity_marks(strategy_key,ts,equity,peak_equity,drawdown_pct) "
            "SELECT ?,?,?,?,0 WHERE NOT EXISTS (SELECT 1 FROM strategy_equity_marks WHERE strategy_key=?)",
            (key, now, initial_equity, initial_equity, key)
        )
    con.commit()

def _num(value, default=None):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default

def _trend(mtf, tf):
    try:
        return str((mtf or {}).get(tf, {}).get("trend") or "UNKNOWN").upper()
    except Exception:
        return "UNKNOWN"

def _strategy_flags(symbol, candle_ts, ohlc, f, mtf, base_action, base_gate_passed, con, cfg):
    price = _num(ohlc.get("close"))
    high = _num(ohlc.get("high"), price)
    low = _num(ohlc.get("low"), price)
    open_price = _num(ohlc.get("open"), price)
    e20, e50 = _num(f.get("ema20")), _num(f.get("ema50"))
    rsi, adx = _num(f.get("rsi")), _num(f.get("adx"))
    vol, atr = _num(f.get("volume_ratio")), _num(f.get("atr"))
    macd = _num(f.get("macd_hist"))
    support, resistance = _num(f.get("support_20")), _num(f.get("resistance_20"))
    if None in (price, high, low, open_price, e20, e50, rsi, adx, vol, atr) or price <= 0 or atr <= 0:
        return {}, None
    t1, t4 = _trend(mtf, "1h"), _trend(mtf, "4h")
    dist_long_atr = (price - e20) / atr
    dist_short_atr = (e20 - price) / atr
    ema_bull = price > e20 and e20 > e50
    ema_bear = price < e20 and e20 < e50
    ema_distance_pct = abs(price - e20) / price * 100.0
    candle_body_atr = abs(price - open_price) / atr
    base_long = str(base_action).upper() == "BUY" and bool(base_gate_passed)
    base_short = str(base_action).upper() == "SELL" and bool(base_gate_passed)
    current_gate = base_long or base_short
    base_direction = "LONG" if base_long else "SHORT" if base_short else None

    flags = {key: False for key in STRATEGY_NAMES}
    direction_by_key = {}
    flags["CURRENT_GATE"] = current_gate
    flags["CURRENT_GATE_PARTIAL_30_70"] = current_gate
    if current_gate:
        direction_by_key["CURRENT_GATE"] = base_direction
        direction_by_key["CURRENT_GATE_PARTIAL_30_70"] = base_direction

    if base_long or base_short:
        if base_long:
            flags["CURRENT_GATE_NO_CHASE"] = bool(0 <= dist_long_atr <= 1.5 and rsi <= 75)
        else:
            flags["CURRENT_GATE_NO_CHASE"] = bool(0 <= dist_short_atr <= 1.5 and rsi >= 20)
        if flags["CURRENT_GATE_NO_CHASE"]:
            direction_by_key["CURRENT_GATE_NO_CHASE"] = base_direction

    if base_short or t1 == "BEARISH":
        flags["SHORT_CONTINUATION_BASE"] = bool(t1 == "BEARISH" and t4 == "BEARISH" and adx >= 28 and vol >= 1.0 and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5)
        flags["SHORT_CONTINUATION_30_12"] = bool(t1 == "BEARISH" and t4 == "BEARISH" and adx >= 30 and vol >= 1.2 and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5)
        flags["SHORT_CONTINUATION_35_12"] = bool(t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2 and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5)
        support_break = support is not None and price <= support - 0.10 * atr
        flags["SHORT_MIXED_CONTINUATION"] = bool(t1 == "BEARISH" and t4 == "MIXED" and adx >= 30 and vol >= 1.5 and ema_bear and 25 <= rsi <= 60 and 0 <= dist_short_atr <= 1.5 and support_break)
        flags["SHORT_OVERSOLD_BREAKDOWN"] = bool(t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2 and rsi < 25 and macd is not None and macd < 0 and support_break and ema_bear and 0 <= dist_short_atr <= 1.5)
        flags["SHORT_OVERSOLD_BREAKDOWN_EXTENDED"] = bool(t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2 and rsi < 25 and macd is not None and macd < 0 and support_break and ema_bear and 0 <= dist_short_atr <= 4.0)
        for key in ("SHORT_CONTINUATION_BASE","SHORT_CONTINUATION_30_12","SHORT_CONTINUATION_35_12","SHORT_MIXED_CONTINUATION","SHORT_OVERSOLD_BREAKDOWN","SHORT_OVERSOLD_BREAKDOWN_EXTENDED"):
            if flags[key]:
                direction_by_key[key] = "SHORT"

    if base_long or t1 == "BULLISH":
        flags["LONG_CONFIRMATION"] = bool(t1 == "BULLISH" and t4 == "BULLISH" and adx >= 22 and vol >= 1.2 and 45 <= rsi <= 72 and ema_bull and 0 <= dist_long_atr <= 1.5)
        breakout = resistance is not None and price >= resistance + 0.10 * atr
        common_mixed = bool(t1 == "BULLISH" and t4 == "MIXED" and adx >= 22 and vol >= 1.2 and 50 <= rsi <= 72 and ema_bull and 0 <= dist_long_atr <= 1.5 and breakout)
        flags["LONG_MIXED_BREAKOUT_SIMPLE"] = common_mixed
        retest_ok = False
        if common_mixed:
            try:
                hist = con.execute(
                    "SELECT high,low,close FROM market_history WHERE symbol=? AND candle_ts>=? AND candle_ts<? ORDER BY candle_ts ASC",
                    (symbol, (datetime.fromisoformat(candle_ts) - timedelta(minutes=90)).isoformat(), candle_ts)
                ).fetchall()
                prior_break = False
                after_break_retest = False
                for item in hist:
                    if _num(item["close"], 0) >= resistance + 0.05 * atr:
                        prior_break = True
                    elif prior_break and _num(item["low"], price) <= resistance + 0.25 * atr and _num(item["high"], price) >= resistance - 0.25 * atr:
                        after_break_retest = True
                retest_ok = prior_break and after_break_retest
            except Exception:
                retest_ok = False
        flags["LONG_MIXED_BREAKOUT_RETEST"] = bool(common_mixed and retest_ok)
        for key in ("LONG_CONFIRMATION","LONG_MIXED_BREAKOUT_SIMPLE","LONG_MIXED_BREAKOUT_RETEST"):
            if flags[key]:
                direction_by_key[key] = "LONG"

    if base_long:
        flags["LONG_FILTER_B_VOLUME_12"] = bool(vol >= 1.2)
        flags["LONG_NO_CHASE_VOLUME_12"] = bool(0 <= dist_long_atr <= 1.5 and rsi <= 75 and vol >= 1.2)
        flags["LONG_FILTER_C_ADX_30"] = bool(adx >= 30)
        flags["LONG_FILTER_E_VOLUME_ADX"] = bool(vol >= 1.2 and adx >= 30)
        flags["LONG_FILTER_H_ALL_THREE"] = bool(vol >= 1.2 and adx >= 30 and price > e20 and ema_distance_pct <= float(cfg.get("long_h_ema20_distance_pct", 2.5)))
        for key in ("LONG_FILTER_B_VOLUME_12","LONG_NO_CHASE_VOLUME_12","LONG_FILTER_C_ADX_30","LONG_FILTER_E_VOLUME_ADX","LONG_FILTER_H_ALL_THREE"):
            if flags[key]:
                direction_by_key[key] = "LONG"

    # Multi-timeframe confirmation: 15m is the entry-timing layer; 1h and 4h
    # provide directional/regime confirmation. All contexts are CLOSED candles
    # as of the 15m reference close, so no future 1h/4h candle can leak in.
    def classify(ctx):
        trend = str((ctx or {}).get("trend") or "UNKNOWN").upper()
        if trend not in ("BULLISH", "BEARISH", "MIXED"):
            c = _num((ctx or {}).get("close")); a = _num((ctx or {}).get("ema20")); b = _num((ctx or {}).get("ema50")); m = _num((ctx or {}).get("macd_hist"))
            if None not in (c, a, b, m):
                trend = "BULLISH" if c > b and a > b and m > 0 else "BEARISH" if c < b and a < b and m < 0 else "MIXED"
        return trend

    def ema_aligned(ctx, direction):
        c, a, b = (_num((ctx or {}).get(k)) for k in ("close", "ema20", "ema50"))
        if None in (c, a, b):
            return False
        return (c > a > b) if direction == "LONG" else (c < a < b)

    def macd_aligned(ctx, direction):
        value = _num((ctx or {}).get("macd_hist"))
        return value is not None and (value > 0 if direction == "LONG" else value < 0)

    def metric(ctx, key):
        return _num((ctx or {}).get(key))

    tf15 = {
        "close": price, "ema20": e20, "ema50": e50, "rsi": rsi, "adx": adx,
        "macd_hist": macd, "atr": atr, "volume_ratio": vol,
        "support_20": support, "resistance_20": resistance,
    }
    tf15["trend"] = classify(tf15)
    tf_context = {"15m": tf15}
    for tf in ("1h", "4h"):
        src = dict((mtf or {}).get(tf) or {})
        src["trend"] = classify(src)
        tf_context[tf] = src
    t15, t1, t4 = (tf_context[tf]["trend"] for tf in ("15m", "1h", "4h"))

    # Persist a compact, identical 15m/1h/4h summary on every LONG/SHORT review.
    tf_summary = {}
    for tf, ctx in tf_context.items():
        tf_summary[tf] = {
            "trend": str(ctx.get("trend") or "UNKNOWN"),
            "close": metric(ctx, "close"), "ema20": metric(ctx, "ema20"),
            "ema50": metric(ctx, "ema50"), "rsi": metric(ctx, "rsi"),
            "adx": metric(ctx, "adx"), "macd_hist": metric(ctx, "macd_hist"),
            "volume_ratio": metric(ctx, "volume_ratio"),
        }

    lens_reviews = []
    for direction in ("LONG", "SHORT"):
        desired = "BULLISH" if direction == "LONG" else "BEARISH"
        is_long = direction == "LONG"
        ema15_ok = ema_aligned(tf_context["15m"], direction)
        ema1_ok = ema_aligned(tf_context["1h"], direction)
        ema4_ok = ema_aligned(tf_context["4h"], direction)
        macd15_ok = macd_aligned(tf_context["15m"], direction)
        macd1_ok = macd_aligned(tf_context["1h"], direction)
        macd4_ok = macd_aligned(tf_context["4h"], direction)
        t15_ok, t1_ok, t4_ok = (tf_context[tf]["trend"] == desired for tf in ("15m", "1h", "4h"))
        rsi15 = metric(tf_context["15m"], "rsi")
        rsi1 = metric(tf_context["1h"], "rsi")
        adx15 = metric(tf_context["15m"], "adx")
        adx1 = metric(tf_context["1h"], "adx")
        vol15 = metric(tf_context["15m"], "volume_ratio")
        vol1 = metric(tf_context["1h"], "volume_ratio")
        dist_atr = dist_long_atr if is_long else dist_short_atr
        rsi_band = (rsi15 is not None and (45 <= rsi15 <= 70 if is_long else 30 <= rsi15 <= 55))
        rsi1_band = (rsi1 is not None and (40 <= rsi1 <= 75 if is_long else 25 <= rsi1 <= 60))
        structure_break = (resistance is not None and price >= resistance + 0.10 * atr) if is_long else (support is not None and price <= support - 0.10 * atr)
        no_chase = 0.0 <= dist_atr <= 1.5
        pullback = 0.0 <= dist_atr <= 0.8
        candle_ok = candle_body_atr <= 1.5
        adx15_20 = adx15 is not None and adx15 >= 20
        adx15_22 = adx15 is not None and adx15 >= 22
        adx15_30 = adx15 is not None and adx15 >= 30
        adx1_18 = adx1 is not None and adx1 >= 18
        adx1_20 = adx1 is not None and adx1 >= 20
        vol15_08 = vol15 is not None and vol15 >= 0.8
        vol15_12 = vol15 is not None and vol15 >= 1.2
        vol1_08 = vol1 is not None and vol1 >= 0.8

        checks = {
            "trend_15m": (t15_ok, f"15m={t15}; reikia {desired}"),
            "trend_1h": (t1_ok, f"1h={t1}; reikia {desired}"),
            "trend_4h": (t4_ok, f"4h={t4}; reikia {desired}"),
            "trend_4h_allowed": (t4_ok or t4 == "MIXED", f"4h={t4}; leidžiama kryptis arba MIXED"),
            "ema_15m": (ema15_ok, f"15m EMA20/50 {('suderintos' if ema15_ok else 'nesuderintos')} {direction}"),
            "ema_1h": (ema1_ok, f"1h EMA20/50 {('suderintos' if ema1_ok else 'nesuderintos')} {direction}"),
            "ema_4h": (ema4_ok, f"4h EMA20/50 {('suderintos' if ema4_ok else 'nesuderintos')} {direction}"),
            "macd_15m": (macd15_ok, f"15m MACD {metric(tf_context['15m'], 'macd_hist')}; reikia {'+' if is_long else '-'}"),
            "macd_1h": (macd1_ok, f"1h MACD {metric(tf_context['1h'], 'macd_hist')}; reikia {'+' if is_long else '-'}"),
            "macd_4h": (macd4_ok, f"4h MACD {metric(tf_context['4h'], 'macd_hist')}; reikia {'+' if is_long else '-'}"),
            "adx_15m_20": (adx15_20, f"15m ADX {adx15 if adx15 is not None else 'nėra'}; riba 20"),
            "adx_15m_22": (adx15_22, f"15m ADX {adx15 if adx15 is not None else 'nėra'}; riba 22"),
            "adx_15m_30": (adx15_30, f"15m ADX {adx15 if adx15 is not None else 'nėra'}; riba 30"),
            "adx_1h_18": (adx1_18, f"1h ADX {adx1 if adx1 is not None else 'nėra'}; riba 18"),
            "adx_1h_20": (adx1_20, f"1h ADX {adx1 if adx1 is not None else 'nėra'}; riba 20"),
            "volume_15m_08": (vol15_08, f"15m Volume {vol15 if vol15 is not None else 'nėra'}x; riba 0.8x"),
            "volume_15m_12": (vol15_12, f"15m Volume {vol15 if vol15 is not None else 'nėra'}x; riba 1.2x"),
            "volume_1h_08": (vol1_08, f"1h Volume {vol1 if vol1 is not None else 'nėra'}x; riba 0.8x"),
            "rsi_15m": (rsi_band, f"15m RSI {rsi15 if rsi15 is not None else 'nėra'}; juosta {'45–70' if is_long else '30–55'}"),
            "rsi_1h": (rsi1_band, f"1h RSI {rsi1 if rsi1 is not None else 'nėra'}; juosta {'40–75' if is_long else '25–60'}"),
            "pullback_15m": (pullback, f"15m atstumas nuo EMA20 {dist_atr:.2f} ATR; reikia 0–0.8"),
            "not_overextended_15m": (no_chase, f"15m atstumas nuo EMA20 {dist_atr:.2f} ATR; maks. 1.5"),
            "breakout_15m": (structure_break, f"15m {'Resistance' if is_long else 'Support'} {'pramuštas' if structure_break else 'nepramuštas'} 0.10 ATR"),
            "candle_size_15m": (candle_ok, f"15m žvakės kūnas {candle_body_atr:.2f} ATR; maks. 1.5"),
        }

        raw_history = f.get("recent_bars")
        history = []
        if isinstance(raw_history, list):
            for item in raw_history:
                if not isinstance(item, dict):
                    continue
                bar = {key: _num(item.get(key)) for key in (
                    "open", "high", "low", "close", "volume", "atr", "vwap",
                    "bb_upper", "bb_lower", "ema20",
                )}
                if all(bar[key] is not None for key in ("open", "high", "low", "close")):
                    history.append(bar)
        if not history or history[-1]["close"] != price:
            history.append({
                "open": open_price, "high": high, "low": low, "close": price,
                "volume": _num(f.get("volume")), "atr": atr,
                "vwap": _num(f.get("vwap")), "bb_upper": _num(f.get("bb_upper")),
                "bb_lower": _num(f.get("bb_lower")), "ema20": e20,
            })
        prior = history[:-1]
        recent = prior[-20:]
        prior_high = max((bar["high"] for bar in recent), default=None)
        prior_low = min((bar["low"] for bar in recent), default=None)
        swing_high = max((bar["high"] for bar in prior[-5:]), default=None)
        swing_low = min((bar["low"] for bar in prior[-5:]), default=None)
        candle_range = max(high - low, 1e-12)
        lower_wick = min(open_price, price) - low
        upper_wick = high - max(open_price, price)
        desired_sign = 1 if is_long else -1
        prior_trend = "UNKNOWN"
        if len(prior) >= 2:
            prior_trend = "BULLISH" if prior[-1]["close"] > prior[-2]["close"] else "BEARISH"

        sweep_long = support is not None and low < support and price > support and lower_wick / candle_range >= 0.25
        sweep_short = resistance is not None and high > resistance and price < resistance and upper_wick / candle_range >= 0.25
        failed_bull_breakout = any(
            bar["high"] > (resistance or math.inf) and bar["close"] < (resistance or -math.inf)
            for bar in prior[-5:]
        ) or (resistance is not None and high > resistance and price < resistance)
        failed_bear_breakout = any(
            bar["low"] < (support or -math.inf) and bar["close"] > (support or math.inf)
            for bar in prior[-5:]
        ) or (support is not None and low < support and price > support)

        breakout_retest = False
        if len(prior) >= 2 and resistance is not None and support is not None:
            if is_long:
                broke = any(bar["close"] > resistance for bar in prior[-8:-1])
                breakout_retest = broke and low <= resistance + 0.25 * atr and price >= resistance
            else:
                broke = any(bar["close"] < support for bar in prior[-8:-1])
                breakout_retest = broke and high >= support - 0.25 * atr and price <= support

        fvg_found = False
        order_block_found = False
        zone_low = zone_high = None
        for index in range(max(2, len(history) - 12), len(history)):
            first, middle, last = history[index - 2], history[index - 1], history[index]
            if is_long and first["high"] < last["low"]:
                fvg_found = True
                zone_low, zone_high = first["high"], last["low"]
            elif not is_long and first["low"] > last["high"]:
                fvg_found = True
                zone_low, zone_high = last["high"], first["low"]
            if middle["close"] < middle["open"] and last["close"] > middle["high"] and last["close"] - last["open"] >= 0.5 * atr:
                order_block_found = is_long
            elif middle["close"] > middle["open"] and last["close"] < middle["low"] and last["open"] - last["close"] >= 0.5 * atr:
                order_block_found = not is_long
        fvg_order_block = fvg_found and order_block_found and (
            zone_low is None or zone_low <= price <= zone_high
        )

        vwap = _num(f.get("vwap"))
        relative_strength = _num(f.get("relative_strength_24h"))
        btc_corr = _num(f.get("btc_correlation_20"))
        btc_return = _num(f.get("btc_return_20"))
        cvd_divergence = str(f.get("cvd_divergence") or "").upper()
        oi_change = _num(f.get("oi_change_pct"))
        liquidation_bias = str(f.get("liquidation_cascade") or "").upper()
        liquidation_proxy = (
            liquidation_bias not in {"BULLISH", "BEARISH"}
            and vol is not None and vol >= 2.0 and high - low >= 2.0 * atr
        )
        if liquidation_proxy:
            liquidation_bias = "BULLISH" if price > open_price else "BEARISH" if price < open_price else ""

        bb_widths = []
        for bar in history[-21:]:
            if bar["bb_upper"] is not None and bar["bb_lower"] is not None and price > 0:
                bb_widths.append((bar["bb_upper"] - bar["bb_lower"]) / price)
        squeeze = False
        if len(bb_widths) >= 10:
            ordered_widths = sorted(bb_widths[:-1] or bb_widths)
            percentile_index = max(0, int((len(ordered_widths) - 1) * 0.2))
            current_width = bb_widths[-1]
            squeeze = current_width <= ordered_widths[percentile_index] and (
                price > open_price if is_long else price < open_price
            )

        closes = [bar["close"] for bar in history[-20:]]
        mean_reversion = False
        momentum_z = None
        if len(closes) >= 10:
            mean = sum(closes) / len(closes)
            variance = sum((value - mean) ** 2 for value in closes) / len(closes)
            stddev = math.sqrt(variance)
            if stddev > 0:
                zscore = (price - mean) / stddev
                mean_reversion = (zscore <= -2.0 and price > open_price) if is_long else (zscore >= 2.0 and price < open_price)
        returns = [
            (history[index]["close"] / history[index - 1]["close"] - 1.0)
            for index in range(max(1, len(history) - 20), len(history))
            if history[index - 1]["close"] > 0
        ]
        if len(returns) >= 10:
            ret_mean = sum(returns) / len(returns)
            ret_std = math.sqrt(sum((value - ret_mean) ** 2 for value in returns) / len(returns))
            if ret_std > 0:
                momentum_z = (returns[-1] - ret_mean) / ret_std

        trend_pullback = (
            t1 == desired and t4 == desired and 0 <= dist_atr <= 0.8
            and (price > open_price if is_long else price < open_price)
        )
        structure_shift = (
            swing_high is not None and prior_trend != "BULLISH" and price > swing_high
            if is_long else swing_low is not None and prior_trend != "BEARISH" and price < swing_low
        )
        evaluation = {
            "LENS_LIQUIDITY_SWEEP": (
                sweep_long if is_long else sweep_short,
                "Likvidumo lygis paimtas wick'u, o uždarymas grįžo į diapazoną.",
            ),
            "LENS_FAILED_BREAKOUT": (
                failed_bear_breakout if is_long else failed_bull_breakout,
                "Pramušimas nepatvirtintas; kaina grįžo už pramušto lygio.",
            ),
            "LENS_BREAKOUT_RETEST": (
                breakout_retest,
                "Lygis pramuštas ankstesnėje žvakėje ir dabar sėkmingai patikrintas.",
            ),
            "LENS_FVG_ORDER_BLOCK": (
                fvg_order_block,
                "Kainos zonoje sutampa FVG disbalansas ir priešingos žvakės Order Block.",
            ),
            "LENS_VWAP_ANALYSIS": (
                vwap is not None and (price >= vwap if is_long else price <= vwap),
                f"Kaina {'virš' if price >= (vwap or price) else 'žemiau'} VWAP ({vwap if vwap is not None else 'nėra'}).",
            ),
            "LENS_RELATIVE_STRENGTH": (
                relative_strength is not None and (relative_strength > 0 if is_long else relative_strength < 0),
                f"24h santykinis pokytis prieš rinkos medianą: {relative_strength if relative_strength is not None else 'duomenų nėra'} p. p.",
            ),
            "LENS_BTC_CORRELATION": (
                btc_corr is not None and btc_return is not None and abs(btc_corr) >= 0.5
                and (btc_return * btc_corr > 0 if is_long else btc_return * btc_corr < 0),
                f"BTC 20 žvakių koreliacija {btc_corr if btc_corr is not None else 'nėra'}; BTC grąža {btc_return if btc_return is not None else 'nėra'}.",
            ),
            "LENS_CVD_DIVERGENCE": (
                cvd_divergence == ("BULLISH" if is_long else "BEARISH"),
                "Agresyvių pirkimo/pardavimo srautų CVD divergencija patvirtina kryptį."
                if cvd_divergence in {"BULLISH", "BEARISH"}
                else "CVD divergencija nenustatyta – REJECT."
                if cvd_divergence == "NONE"
                else "CVD sandorių krypties duomenų nėra – griežtas REJECT.",
            ),
            "LENS_OPEN_INTEREST": (
                oi_change is not None and oi_change >= 0.1
                and (price > history[-2]["close"] if is_long and len(history) > 1
                     else price < history[-2]["close"] if len(history) > 1 else False),
                f"Open Interest duomenų nėra – griežtas REJECT."
                if oi_change is None
                else f"Open Interest pokytis {oi_change:.3f}%; reikia augimo ir kryptį patvirtinančios kainos.",
            ),
            "LENS_VOLATILITY_SQUEEZE": (
                squeeze,
                "Bollinger juostos suspaustos, o užsidarymo kryptis sutampa su signalu.",
            ),
            "LENS_MEAN_REVERSION": (
                mean_reversion,
                "Kaina nutolusi bent 2 standartiniais nuokrypiais ir žvakė rodo grįžimą.",
            ),
            "LENS_TREND_PULLBACK": (
                trend_pullback,
                "1h/4h tendencija sutampa; 15m korekcija iki EMA20 atšoko signalo kryptimi.",
            ),
            "LENS_MARKET_STRUCTURE_SHIFT": (
                structure_shift,
                "Uždarymas pralaužė paskutinį swing lygį prieš tai buvusios struktūros kryptimi.",
            ),
            "LENS_LIQUIDATION_CASCADE": (
                liquidation_bias == ("BULLISH" if is_long else "BEARISH"),
                "Didelis žvakės diapazonas ir apyvarta rodo kaskados požymius (kainos/apyvartos proxy, ne tiesioginis likvidacijų srautas)."
                if liquidation_proxy and liquidation_bias in {"BULLISH", "BEARISH"}
                else "Likvidacijų srautas patvirtina grandininį judėjimą."
                if liquidation_bias in {"BULLISH", "BEARISH"}
                else "Likvidacijų srauto šaltinio nėra – griežtas REJECT.",
            ),
            "LENS_STATISTICAL_MOMENTUM": (
                momentum_z is not None and (momentum_z >= 1.5 if is_long else momentum_z <= -1.5),
                f"Paskutinės grąžos z-score: {momentum_z if momentum_z is not None else 'nepakanka duomenų'}; riba ±1.5.",
            ),
        }
        for lens_key in LENS_KEYS:
            passed, reason_text = evaluation[lens_key]
            if passed:
                flags[lens_key] = True
                direction_by_key[lens_key] = direction
            lens_reviews.append({
                "symbol": symbol, "candle_ts": candle_ts, "direction": direction,
                "lens_key": lens_key, "passed": bool(passed),
                "score": 100.0 if passed else 0.0,
                "reason": reason_text if passed else reason_text + " Nepraėjo.",
                "checks": {lens_key.removeprefix("LENS_").lower(): bool(passed)},
                "metrics": {
                    "rsi": rsi, "adx": adx, "volume_ratio": vol,
                    "ema20_distance_atr": round(dist_atr, 4),
                    "candle_body_atr": round(candle_body_atr, 4),
                    "trend_15m": t15, "trend_1h": t1, "trend_4h": t4,
                    "price": price, "timeframes": tf_summary,
                    "relative_strength_24h": relative_strength,
                    "btc_correlation_20": btc_corr, "btc_return_20": btc_return,
                    "cvd_divergence": cvd_divergence or None,
                    "oi_change_pct": oi_change, "momentum_zscore": momentum_z,
                    "cvd_source": "BYBIT_PUBLIC_TRADES" if cvd_divergence in {"BULLISH", "BEARISH", "NONE"} else "UNAVAILABLE",
                    "oi_source": "BYBIT_OPEN_INTEREST" if oi_change is not None else "UNAVAILABLE",
                    "liquidation_cascade_source": "OHLCV_PROXY" if liquidation_proxy else "UNAVAILABLE",
                },
            })

    metrics = {
        "price": price, "high": high, "low": low, "ema20": e20, "ema50": e50,
        "rsi": rsi, "adx": adx, "volume_ratio": vol, "atr": atr,
        "macd_hist": macd, "support": support, "resistance": resistance,
        "ema20_distance_pct": ema_distance_pct, "candle_body_atr": candle_body_atr,
        "direction_by_key": direction_by_key, "lens_reviews": lens_reviews,
        "timeframes": tf_summary,
    }
    return flags, metrics


def preview_signal_lenses(symbol: str, candle_ts: str, ohlc: dict, features: dict, mtf: dict | None = None):
    """Return current confirmation outcomes without persisting or opening trades."""
    symbol = str(symbol or "").upper()
    candle_ts = datetime.fromisoformat(str(candle_ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    clean_ohlc = {k: float(ohlc[k]) for k in ("open", "high", "low", "close")}
    clean_features = {}
    for key, value in (features or {}).items():
        if key == "recent_bars" and isinstance(value, list):
            clean_features[key] = value
        elif key in {"cvd_divergence", "liquidation_cascade"} and isinstance(value, str):
            clean_features[key] = value.strip().upper()
        elif value is not None:
            number = _num(value)
            if number is not None:
                clean_features[key] = number
    # Evaluations use the supplied closed-candle and external market-data packet,
    # but never read portfolio state or write persistence from scan workers.
    cfg = _default_config()
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    try:
        _, metrics = _strategy_flags(symbol, candle_ts, clean_ohlc, clean_features,
                                     mtf or {}, "HOLD", False, con, cfg)
        return list((metrics or {}).get("lens_reviews", []))
    finally:
        con.close()


def _record_lens_reviews(con, reviews, created_at):
    inserted = 0
    for item in reviews or []:
        cur = con.execute(
            """INSERT OR IGNORE INTO signal_lens_reviews
            (symbol,candle_ts,direction,lens_key,passed,score,reason,checks_json,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (item["symbol"], item["candle_ts"], item["direction"], item["lens_key"],
             int(bool(item["passed"])), float(item["score"]), str(item["reason"])[:1000],
             json.dumps({"checks": item["checks"], "metrics": item["metrics"]},
                        ensure_ascii=False, separators=(",", ":")), created_at)
        )
        inserted += max(0, cur.rowcount)
    return inserted


def _account(con, key):
    return con.execute("SELECT * FROM strategy_accounts WHERE strategy_key=?", (key,)).fetchone()

def _account_update_equity(con, key, delta, now):
    row = _account(con, key)
    eq = float(row["equity"]) + float(delta)
    peak = max(float(row["peak_equity"]), eq)
    drawdown = max(0.0, (peak - eq) / peak * 100.0) if peak > 0 else 0.0
    con.execute("UPDATE strategy_accounts SET equity=?,peak_equity=?,realized_pnl=realized_pnl+?,updated_at=? WHERE strategy_key=?",
                (eq, peak, float(delta), now, key))
    con.execute(
        "INSERT INTO strategy_equity_marks(strategy_key,ts,equity,peak_equity,drawdown_pct) VALUES(?,?,?,?,?)",
        (key, now, eq, peak, drawdown)
    )

def _event(con, key, symbol, position_id, ts, event, detail="", price=None):
    con.execute(
        "INSERT INTO strategy_events(strategy_key,symbol,position_id,ts,event,detail,price) VALUES(?,?,?,?,?,?,?)",
        (key, symbol, position_id, ts, event, str(detail)[:500], price)
    )

def _close_position(con, pos, ts, trigger_price, reason, cfg):
    direction = str(pos["direction"]).upper()
    sign = 1.0 if direction == "LONG" else -1.0
    slip = float(cfg["slippage"])
    exit_fill = float(trigger_price) * (1.0 - slip if sign > 0 else 1.0 + slip)
    qty = float(pos["qty"])
    exit_fee = qty * exit_fill * float(cfg["fee_rate"])
    gross = sign * qty * (exit_fill - float(pos["entry_price"]))
    remaining_net = gross - float(pos["entry_fee"]) - exit_fee
    prior_partial_net = float(pos["partial_net_pnl_usdt"] or 0.0)
    net = prior_partial_net + remaining_net
    total_exit_fee = float(pos["partial_exit_fee"] or 0.0) + exit_fee
    initial_margin = float(pos["initial_margin"] or pos["margin"])
    roi = net / initial_margin * 100.0 if initial_margin > 0 else None
    con.execute(
        """UPDATE strategy_positions SET status='CLOSED',exit_ts=?,exit_price=?,exit_reason=?,
        exit_fee=?,pnl_usdt=?,roi_pct=? WHERE id=?""",
        (ts, exit_fill, reason, total_exit_fee, net, roi, pos["id"])
    )
    # The entry fee was debited at open; each exit credits gross less its exit fee.
    # Partial realized P/L was already credited at its partial exit and is not credited twice.
    _account_update_equity(con, pos["strategy_key"], gross - exit_fee, ts)
    partial_text = ""
    if float(pos["partial_qty"] or 0.0) > 0:
        partial_text = f"; partial qty {float(pos['partial_qty']):.8f}; partial net {prior_partial_net:+.4f}"
    _event(con, pos["strategy_key"], pos["symbol"], pos["id"], ts, "CLOSED",
           f"{reason}; total net P/L {net:+.4f} USDT; ROI {roi:+.2f}%{partial_text}" if roi is not None else reason,
           exit_fill)
    con.execute("UPDATE strategy_signals SET status=?,reason=? WHERE position_id=?",
                (reason, f"Closed: {reason}; total net P/L {net:+.4f} USDT", pos["id"]))
    return net


def _manage_open_positions(con, symbol, candle_ts, ohlc, atr, cfg, strategy_keys=None):
    ts_dt = datetime.fromisoformat(candle_ts)
    query = "SELECT * FROM strategy_positions WHERE symbol=? AND status='OPEN'"
    params = [symbol]
    if strategy_keys is not None:
        keys = tuple(strategy_keys)
        if not keys:
            return
        query += f" AND strategy_key IN ({','.join('?' for _ in keys)})"
        params.extend(keys)
    rows = con.execute(query + " ORDER BY strategy_key", params).fetchall()
    base_cfg = cfg
    for pos in rows:
        cfg = _config_for_strategy(base_cfg, str(pos["strategy_key"]))
        direction = str(pos["direction"]).upper()
        sign = 1 if direction == "LONG" else -1
        high, low, close = float(ohlc["high"]), float(ohlc["low"]), float(ohlc["close"])
        entry = float(pos["entry_price"])
        stop = float(pos["stop"])
        target = _num(pos["target"])
        favorable = (high - entry) / entry * 100.0 if sign > 0 else (entry - low) / entry * 100.0
        adverse = (entry - low) / entry * 100.0 if sign > 0 else (high - entry) / entry * 100.0
        mfe = max(float(pos["mfe_pct"] or 0), favorable)
        mae = max(float(pos["mae_pct"] or 0), adverse)
        con.execute("UPDATE strategy_positions SET highest_price=?,lowest_price=?,mfe_pct=?,mae_pct=?,last_candle_ts=? WHERE id=?",
                    (max(float(pos["highest_price"]), high), min(float(pos["lowest_price"]), low), mfe, mae, candle_ts, pos["id"]))
        # Conservative OHLC policy: if the same candle touches the active stop and target,
        # assume the stop happened first (no optimistic intrabar path inference).
        stop_hit = (low <= stop) if sign > 0 else (high >= stop)
        target_hit = False if int(pos["tp_activated"] or 0) else (
            (target is not None and high >= target) if sign > 0 else (target is not None and low <= target)
        )
        if stop_hit:
            reason = "TRAILING_STOP" if int(pos["tp_activated"] or 0) else "HARD_STOP"
            current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
            _close_position(con, current, candle_ts, stop, reason, cfg)
            continue
        if target_hit:
            mode = str(pos["management_mode"] or "FULL_TRAIL").upper()
            if mode == "FIXED_TP120":
                current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
                _close_position(con, current, candle_ts, float(target), "TP120", cfg)
                continue
            if mode in {"TP120_PARTIAL_50_TRAIL", "TP_ROI_PARTIAL_TRAIL"} and float(pos["partial_qty"] or 0.0) <= 0.0:
                fraction = max(0.05, min(0.95, float(cfg["partial_tp_fraction"])))
                part_qty = float(pos["qty"]) * fraction
                partial_fill = float(target) * (1.0 - cfg["slippage"] if sign > 0 else 1.0 + cfg["slippage"])
                partial_gross = sign * part_qty * (partial_fill - entry)
                partial_exit_fee = part_qty * partial_fill * float(cfg["fee_rate"])
                allocated_entry_fee = float(pos["entry_fee"]) * fraction
                partial_net = partial_gross - allocated_entry_fee - partial_exit_fee
                remaining_qty = float(pos["qty"]) - part_qty
                remaining_entry_fee = max(0.0, float(pos["entry_fee"]) - allocated_entry_fee)
                remaining_margin = float(pos["margin"]) * (1.0 - fraction)
                runner_stop = max(stop, float(target)) if sign > 0 else min(stop, float(target))
                con.execute(
                    """UPDATE strategy_positions SET qty=?,entry_fee=?,margin=?,partial_qty=partial_qty+?,
                    partial_net_pnl_usdt=partial_net_pnl_usdt+?,partial_exit_fee=partial_exit_fee+?,
                    partial_exit_price=?,partial_exit_ts=?,tp_activated=1,stop=?
                    WHERE id=?""",
                    (remaining_qty, remaining_entry_fee, remaining_margin, part_qty, partial_net,
                     partial_exit_fee, partial_fill, candle_ts, runner_stop, pos["id"]),
                )
                _account_update_equity(
                    con, pos["strategy_key"], partial_gross - partial_exit_fee, candle_ts
                )
                _event(
                    con, pos["strategy_key"], symbol, pos["id"], candle_ts, "TP_ROI_PARTIAL",
                    f"Closed {fraction * 100:.0f}% at {float(cfg.get('hull_15m_tp_roi_pct', 120.0)):g}% net margin ROI; "
                    "runner stop locked at target. "
                    f"Trailing starts from the next closed candle at {cfg['post_tp_trail_atr']:.2f} ATR. "
                    f"Partial net {partial_net:+.4f} USDT.",
                    partial_fill,
                )
                continue
            qty = float(pos["qty"])
            entry_fee = float(pos["entry_fee"])
            fee_rate = float(cfg["fee_rate"])
            slip = float(cfg["slippage"])
            # OHLC cannot reveal whether target or the newly activated BE
            # was touched first inside the same candle. Use BE-first (conservative).
            if sign > 0:
                pre_be_stop = (entry + entry_fee / qty) / ((1.0 - slip) * (1.0 - fee_rate))
                be_touched_same_candle = low <= pre_be_stop
            else:
                pre_be_stop = (entry - entry_fee / qty) / ((1.0 + slip) * (1.0 + fee_rate))
                be_touched_same_candle = high >= pre_be_stop
            if be_touched_same_candle:
                current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
                _close_position(con, current, candle_ts, pre_be_stop, "TP_BE_SAME_BAR_AMBIGUOUS", cfg)
                continue
            if mode == "PARTIAL_30_70" and float(pos["partial_qty"] or 0.0) <= 0.0:
                fraction = max(0.05, min(0.90, float(cfg.get("partial_tp_fraction", 0.30))))
                part_qty = qty * fraction
                partial_fill = float(target) * (1.0 - slip if sign > 0 else 1.0 + slip)
                partial_gross = sign * part_qty * (partial_fill - entry)
                partial_exit_fee = part_qty * partial_fill * fee_rate
                allocated_entry_fee = entry_fee * fraction
                partial_net = partial_gross - allocated_entry_fee - partial_exit_fee
                remaining_qty = qty - part_qty
                remaining_entry_fee = max(0.0, entry_fee - allocated_entry_fee)
                remaining_margin = float(pos["margin"]) * (1.0 - fraction)
                if remaining_qty <= 0:
                    current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
                    _close_position(con, current, candle_ts, float(target), "PARTIAL_TARGET_FULLY_CLOSED", cfg)
                    continue
                # Fee-adjusted breakeven is calculated for the remaining 70% only.
                if sign > 0:
                    be_stop = (entry + remaining_entry_fee / remaining_qty) / ((1.0 - slip) * (1.0 - fee_rate))
                    be_stop = max(stop, be_stop)
                else:
                    be_stop = (entry - remaining_entry_fee / remaining_qty) / ((1.0 + slip) * (1.0 + fee_rate))
                    be_stop = min(stop, be_stop)
                con.execute(
                    """UPDATE strategy_positions SET qty=?,entry_fee=?,margin=?,partial_qty=partial_qty+?,
                    partial_net_pnl_usdt=partial_net_pnl_usdt+?,partial_exit_fee=partial_exit_fee+?,
                    partial_exit_price=?,partial_exit_ts=?,tp_activated=1,stop=?,target=NULL
                    WHERE id=?""",
                    (remaining_qty, remaining_entry_fee, remaining_margin, part_qty, partial_net,
                     partial_exit_fee, partial_fill, candle_ts, be_stop, pos["id"])
                )
                # Entry fee already charged at open; credit only realized gross less partial exit fee.
                _account_update_equity(con, pos["strategy_key"], partial_gross - partial_exit_fee, candle_ts)
                _event(con, pos["strategy_key"], symbol, pos["id"], candle_ts, "PARTIAL_TP_30",
                       f"At {float(cfg.get('partial_tp_r',2.0)):.1f}R closed {fraction*100:.0f}% ({part_qty:.8f}); remaining {(1-fraction)*100:.0f}% moved to fee-adjusted BE then {cfg['post_tp_trail_atr']:.2f} ATR trailing. Partial net {partial_net:+.4f} USDT.",
                       partial_fill)
                continue
            # 100% trailing control: preserve the entire virtual position after 2R.
            if sign > 0:
                be_stop = (entry + entry_fee / qty) / ((1.0 - slip) * (1.0 - fee_rate))
                be_stop = max(stop, be_stop)
            else:
                be_stop = (entry - entry_fee / qty) / ((1.0 + slip) * (1.0 + fee_rate))
                be_stop = min(stop, be_stop)
            historical_target = target if pos["strategy_key"] in HULL_ALPHA_KEYS else None
            con.execute("UPDATE strategy_positions SET tp_activated=1,stop=?,target=? WHERE id=?",
                    (be_stop, historical_target, pos["id"]))
            _event(con, pos["strategy_key"], symbol, pos["id"], candle_ts, "TP_ACTIVATED",
               f"{float(cfg['partial_tp_r']):g}R target reached; stop moved to fee-adjusted breakeven; "
               "whole virtual position remains open.", target)
            continue
        if int(pos["tp_activated"] or 0):
            atr_now = max(float(atr), 0.0)
            if str(pos["management_mode"] or "").upper() in {"TP120_PARTIAL_50_TRAIL", "TP_ROI_PARTIAL_TRAIL"}:
                extreme = max(float(pos["highest_price"]), high) if sign > 0 else min(float(pos["lowest_price"]), low)
                proposed = extreme - sign * float(cfg["post_tp_trail_atr"]) * atr_now
                if target is not None:
                    proposed = max(float(target), proposed) if sign > 0 else min(float(target), proposed)
            else:
                proposed = close - sign * float(cfg["post_tp_trail_atr"]) * atr_now
            new_stop = max(stop, proposed) if sign > 0 else min(stop, proposed)
            tighter = new_stop > stop + abs(stop)*1e-10 if sign > 0 else new_stop < stop - abs(stop)*1e-10
            if tighter:
                con.execute("UPDATE strategy_positions SET stop=? WHERE id=?", (new_stop, pos["id"]))
                _event(con, pos["strategy_key"], symbol, pos["id"], candle_ts, "TRAIL_TIGHTENED",
                       f"Trailing stop tightened to {new_stop:.10f} ({cfg['post_tp_trail_atr']:.2f} ATR).", new_stop)
        try:
            age_hours = (ts_dt - datetime.fromisoformat(pos["entry_ts"])).total_seconds() / 3600.0
        except Exception:
            age_hours = 0.0
        max_hold_hours = float(cfg["max_hold_hours"])
        if (
            pos["strategy_key"] not in HULL_ALPHA_KEYS
            and str(pos["management_mode"] or "").upper()
            in {"FIXED_TP120", "TP120_PARTIAL_50_TRAIL", "TP_ROI_PARTIAL_TRAIL"}
        ):
            max_hold_hours = 12.0
        if max_hold_hours > 0 and age_hours >= max_hold_hours:
            current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
            _close_position(con, current, candle_ts, close, "TIME_STOP", cfg)


def _fixed_roi_target_price(entry_fill, direction, leverage, fee_rate, slippage, roi_pct):
    sign = 1 if direction == "LONG" else -1
    target_return = float(roi_pct) / 100.0 / float(leverage)
    if sign > 0:
        exit_fill_ratio = (1.0 + fee_rate + target_return) / (1.0 - fee_rate)
        target = float(entry_fill) * exit_fill_ratio / (1.0 - slippage)
    else:
        exit_fill_ratio = (1.0 - fee_rate - target_return) / (1.0 + fee_rate)
        target = float(entry_fill) * exit_fill_ratio / (1.0 + slippage)
    if not math.isfinite(target) or target <= 0:
        raise ValueError("Fixed ROI target is invalid for the supplied fees, leverage, and direction.")
    return target


def _record_signal(con, key, symbol, direction, candle_ts, px, metrics, status, reason, cfg):
    try:
        cfg = _config_for_strategy(cfg, key)
        account = _account(con, key)
        equity = max(0.0, float(account["equity"]))
        if status == "CANDIDATE":
            open_rows = con.execute("SELECT COUNT(*) n,COALESCE(SUM(margin),0) used FROM strategy_positions WHERE strategy_key=? AND status='OPEN'",
                                    (key,)).fetchone()
            if int(open_rows["n"]) >= int(cfg["max_open_positions"]):
                status, reason = "SKIPPED", "Strategy virtual portfolio reached max open positions."
            elif float(open_rows["used"]) >= equity * float(cfg["max_total_margin_pct"]) / 100.0:
                status, reason = "SKIPPED", "Strategy virtual portfolio reached max total MARGIN."
            else:
                margin_pct = float(cfg["margin_pct"])
                leverage = float(cfg["leverage"])
                margin = equity * margin_pct / 100.0
                available = max(0.0, equity * float(cfg["max_total_margin_pct"]) / 100.0 - float(open_rows["used"]))
                margin = min(margin, available)
                if margin <= 0:
                    status, reason = "SKIPPED", "No virtual margin available."
                else:
                    stop_move = float(cfg["stop_atr"]) * float(metrics["atr"])
                    stop_pct = stop_move / float(px) * 100.0
                    if stop_pct > float(cfg["max_stop_price_pct"]):
                        status, reason = "WIDE_STOP", f"Modeled {cfg['stop_atr']:.1f} ATR stop is {stop_pct:.2f}% of price; exceeds {cfg['max_stop_price_pct']:.2f}% PAPER guard."
                    else:
                        sign = 1 if direction == "LONG" else -1
                        slip = float(cfg["slippage"])
                        entry = float(px) * (1 + slip if sign > 0 else 1 - slip)
                        notional = margin * leverage
                        qty = notional / entry
                        fee = qty * entry * float(cfg["fee_rate"])
                        stop = entry - sign * stop_move
                        if key == HULL_ALPHA_15M_KEY:
                            target = _fixed_roi_target_price(
                                entry, direction, leverage, float(cfg["fee_rate"]),
                                slip, float(cfg["hull_15m_tp_roi_pct"]),
                            )
                            management_mode = "TP_ROI_PARTIAL_TRAIL"
                        else:
                            target = entry + sign * (float(cfg["hull_5m_target_r"] if key == HULL_ALPHA_5M_KEY else cfg.get("partial_tp_r", 2.0)) * stop_move)
                            management_mode = "PARTIAL_30_70" if key == "CURRENT_GATE_PARTIAL_30_70" else "FULL_TRAIL"
                        con.execute(
                            """INSERT INTO strategy_positions(strategy_key,symbol,direction,signal_ts,entry_ts,
                            entry_price,qty,margin,leverage,entry_fee,initial_stop,stop,target,tp_activated,status,
                            highest_price,lowest_price,mfe_pct,mae_pct,last_candle_ts,management_mode,initial_qty,initial_margin)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'OPEN',?,?,0,0,?,?,?,?)""",
                            (key,symbol,direction,candle_ts,candle_ts,entry,qty,margin,leverage,fee,stop,stop,target,
                             entry,entry,candle_ts,management_mode,qty,margin)
                        )
                        pos_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                        # Entry fee is paid immediately from that strategy's virtual equity.
                        _account_update_equity(con, key, -fee, candle_ts)
                        _event(con, key, symbol, pos_id, candle_ts, "OPENED",
                               f"{direction}; MARGIN {margin:.2f} USDT; nominal {notional:.2f}; {leverage:.1f}x; stop {stop_pct:.2f}% price.",
                               entry)
                        return status, reason, int(pos_id)
        return status, reason, None
    except sqlite3.IntegrityError:
        return "DUPLICATE", "This strategy already processed this symbol/candle.", None

def _update_history(con, symbol, candle_ts, ohlc, metrics):
    con.execute(
        """INSERT OR REPLACE INTO market_history(symbol,candle_ts,open,high,low,close,ema20,ema50,atr,resistance,support)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (symbol,candle_ts,ohlc["open"],ohlc["high"],ohlc["low"],ohlc["close"],
         metrics["ema20"],metrics["ema50"],metrics["atr"],metrics.get("resistance"),metrics.get("support"))
    )
    # Keep a rolling 48-hour/200 candle window per symbol for retest diagnostics.
    cutoff = (datetime.fromisoformat(candle_ts) - timedelta(hours=48)).isoformat()
    con.execute("DELETE FROM market_history WHERE symbol=? AND candle_ts<?", (symbol, cutoff))

def process_candle(symbol: str, candle_ts: str, ohlc: dict, features: dict,
                   mtf: dict | None, base_action: str, base_gate_passed: bool,
                   base_gate_reason: str = ""):
    """Observe one newly closed 15m candle; isolate errors from the live trading engine."""
    cfg = load_config()
    symbol = str(symbol).upper()
    candle_ts = datetime.fromisoformat(str(candle_ts).replace("Z","+00:00")).astimezone(timezone.utc).isoformat()
    ohlc = {k: float(ohlc[k]) for k in ("open","high","low","close")}
    with LOCK:
        con = _db()
        try:
            exists = con.execute("SELECT 1 FROM market_history WHERE symbol=? AND candle_ts=?", (symbol,candle_ts)).fetchone()
            if exists:
                return {"duplicate": True, "signals": 0}
            flags, metrics = _strategy_flags(symbol,candle_ts,ohlc,features,mtf or {},base_action,base_gate_passed,con,cfg)
            if not flags or metrics is None:
                return {"duplicate": False, "signals": 0, "reason": "missing indicators"}
            review_ts = datetime.now(timezone.utc).isoformat()
            # Persist all 15 LONG/SHORT confirmation outcomes for every newly
            # observed symbol candle, including full REJECT sets. This makes the
            # analysis meaningful across the entire selected market universe.
            lens_packet = metrics.get("lens_reviews", [])
            reviews_added = _record_lens_reviews(con, lens_packet, review_ts)
            regular_strategy_keys = tuple(
                key for key in STRATEGY_NAMES
                if key not in {"HULL_ALPHA_TREND_5M", HULL_ALPHA_15M_KEY}
            )
            _manage_open_positions(
                con, symbol, candle_ts, ohlc, metrics["atr"], cfg,
                strategy_keys=regular_strategy_keys,
            )
            _update_history(con,symbol,candle_ts,ohlc,metrics)
            added = 0
            for key, eligible in flags.items():
                if not eligible:
                    continue
                if key != "CURRENT_GATE" and key in EXPERIMENTS and not cfg["enabled"].get(key, True):
                    continue
                direction = metrics.get("direction_by_key", {}).get(key)
                if direction not in ("LONG", "SHORT"):
                    direction = "LONG" if key.startswith("LONG") or (key in {"CURRENT_GATE", "CURRENT_GATE_PARTIAL_30_70", "CURRENT_GATE_NO_CHASE"} and str(base_action).upper()=="BUY") else "SHORT"
                cooldown = con.execute(
                    "SELECT exit_ts FROM strategy_positions WHERE strategy_key=? AND symbol=? AND status='CLOSED' ORDER BY exit_ts DESC LIMIT 1",
                    (key,symbol)
                ).fetchone()
                if cooldown and cooldown["exit_ts"]:
                    try:
                        if datetime.fromisoformat(candle_ts)-datetime.fromisoformat(cooldown["exit_ts"]) < timedelta(minutes=int(cfg["cooldown_minutes"])):
                            status, reason, pos_id = "SKIPPED", "Post-exit cooldown is active for this strategy/symbol.", None
                        else:
                            status, reason, pos_id = "CANDIDATE", "Filter conditions passed.", None
                    except Exception:
                        status, reason, pos_id = "CANDIDATE", "Filter conditions passed.", None
                else:
                    status, reason, pos_id = "CANDIDATE", "Filter conditions passed.", None
                # Do not open a second virtual position for the same symbol in one strategy.
                existing = con.execute("SELECT 1 FROM strategy_positions WHERE strategy_key=? AND symbol=? AND status='OPEN'",
                                        (key,symbol)).fetchone()
                if existing:
                    status, reason, pos_id = "SKIPPED", "This strategy already has an open virtual position for this symbol.", None
                if status == "CANDIDATE":
                    status, reason, pos_id = _record_signal(con,key,symbol,direction,candle_ts,metrics["price"],metrics,status,reason,cfg)
                cur = con.execute(
                    """INSERT OR IGNORE INTO strategy_signals(strategy_key,symbol,direction,candle_ts,price,status,reason,position_id,
                    rsi,adx,volume_ratio,atr,ema20_distance_pct,created_at)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (key,symbol,direction,candle_ts,metrics["price"],status,reason,pos_id,metrics["rsi"],metrics["adx"],
                     metrics["volume_ratio"],metrics["atr"],metrics["ema20_distance_pct"],datetime.now(timezone.utc).isoformat())
                )
                if cur.rowcount:
                    added += 1
            con.commit()
            return {"duplicate": False, "signals": added, "lens_reviews": reviews_added}
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

def process_hull_alpha_5m_candle(symbol: str, candle_ts: str, ohlc: dict,
                                 features: dict, signal: dict):
    """Record and manage only the isolated 5m Hull/AlphaTrend PAPER portfolio."""
    key = "HULL_ALPHA_TREND_5M"
    cfg = load_config()
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        raise ValueError("symbol is required")
    ts = datetime.fromisoformat(str(candle_ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    clean_ohlc = {name: float(ohlc[name]) for name in ("open", "high", "low", "close")}
    if any(not math.isfinite(value) or value <= 0 for value in clean_ohlc.values()):
        raise ValueError("5m OHLC values must be finite and positive")
    candle_close = clean_ohlc["close"]
    price = _num(features.get("entry_price"), candle_close)
    if price is None or price <= 0:
        raise ValueError("5m entry price must be finite and positive")
    atr = _num(features.get("atr"))
    if atr is None or atr <= 0:
        raise ValueError("5m ATR must be finite and positive")
    strategy_cfg = _config_for_strategy(cfg, key)
    metrics = {
        "price": price,
        "atr": atr,
        "rsi": _num(features.get("rsi")),
        "adx": _num(features.get("adx")),
        "volume_ratio": _num(features.get("volume_ratio")),
        "ema20_distance_pct": _num(features.get("ema20_distance_pct")),
    }
    direction = str(signal.get("direction") or "").upper()
    if direction not in {"LONG", "SHORT"}:
        direction = ""
    with LOCK:
        con = _db()
        try:
            exists = con.execute(
                "SELECT 1 FROM strategy_5m_market_history WHERE symbol=? AND candle_ts=?",
                (symbol, ts),
            ).fetchone()
            if exists:
                return {"duplicate": True, "signal": False}
            con.execute(
                """INSERT INTO strategy_5m_market_history(symbol,candle_ts,open,high,low,close,atr)
                VALUES(?,?,?,?,?,?,?)""",
                (symbol, ts, clean_ohlc["open"], clean_ohlc["high"], clean_ohlc["low"],
                 candle_close, atr),
            )
            cutoff = (datetime.fromisoformat(ts) - timedelta(days=30)).isoformat()
            con.execute(
                "DELETE FROM strategy_5m_market_history WHERE symbol=? AND candle_ts<?",
                (symbol, cutoff),
            )
            _manage_open_positions(
                con, symbol, ts, clean_ohlc, atr, cfg, strategy_keys=(key,)
            )
            if not direction:
                con.commit()
                return {"duplicate": False, "signal": False}

            status = "BLOCKED"
            reason = str(signal.get("reason") or "Signal filters did not pass.")[:500]
            pos_id = None
            if not cfg["enabled"].get(key, True):
                status, reason = "DISABLED", "Forward PAPER strategy is disabled."
            elif bool(signal.get("passed")):
                mtf_reason = (
                    "AlphaTrend label, Hull direction, and 15m/1h/4h trends aligned."
                    if cfg["hull_5m_require_mtf_alignment"]
                    else "AlphaTrend and Hull aligned; higher-timeframe filter is disabled."
                )
                cooldown = con.execute(
                    "SELECT exit_ts FROM strategy_positions WHERE strategy_key=? AND symbol=? "
                    "AND status='CLOSED' ORDER BY exit_ts DESC LIMIT 1",
                    (key, symbol),
                ).fetchone()
                if cooldown and cooldown["exit_ts"]:
                    try:
                        if datetime.fromisoformat(ts) - datetime.fromisoformat(cooldown["exit_ts"]) < timedelta(
                            minutes=int(strategy_cfg["cooldown_minutes"])
                        ):
                            status, reason = "SKIPPED", "Post-exit cooldown is active for this strategy/symbol."
                        else:
                            status, reason = "CANDIDATE", mtf_reason
                    except ValueError:
                        status, reason = "CANDIDATE", mtf_reason
                else:
                    status, reason = "CANDIDATE", mtf_reason
                existing = con.execute(
                    "SELECT 1 FROM strategy_positions WHERE strategy_key=? AND symbol=? AND status='OPEN'",
                    (key, symbol),
                ).fetchone()
                if existing:
                    status, reason = "SKIPPED", "This strategy already has an open virtual position for this symbol."
                if status == "CANDIDATE":
                    status, reason, pos_id = _record_signal(
                        con, key, symbol, direction, ts, price, metrics, status, reason, cfg
                    )

            detail = reason
            if signal.get("hull_direction"):
                detail += f" Hull={signal['hull_direction']}."
            timeframe_trends = signal.get("timeframe_trends") or {}
            detail += (
                " MTF=" + "/".join(
                    f"{tf}:{timeframe_trends.get(tf, 'UNKNOWN')}" for tf in ("15m", "1h", "4h")
                ) + "."
                if cfg["hull_5m_require_mtf_alignment"]
                else " MTF=OFF."
            )
            con.execute(
                """INSERT OR IGNORE INTO strategy_signals
                (strategy_key,symbol,direction,candle_ts,price,status,reason,position_id,
                 rsi,adx,volume_ratio,atr,ema20_distance_pct,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, symbol, direction, ts, price, status, detail[:900], pos_id,
                 metrics["rsi"], metrics["adx"], metrics["volume_ratio"], atr,
                 metrics["ema20_distance_pct"], datetime.now(timezone.utc).isoformat()),
            )
            con.commit()
            return {"duplicate": False, "signal": True, "status": status, "position_id": pos_id}
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

def hull_alpha_5m_scan_state():
    """Return persisted 5m checkpoints and open symbols for restart-safe scans."""
    key = "HULL_ALPHA_TREND_5M"
    with LOCK:
        con = _db()
        try:
            latest = {
                str(row["symbol"]): str(row["candle_ts"])
                for row in con.execute(
                    "SELECT symbol,MAX(candle_ts) candle_ts FROM strategy_5m_market_history GROUP BY symbol"
                ).fetchall()
            }
            open_symbols = [
                str(row["symbol"])
                for row in con.execute(
                    "SELECT DISTINCT symbol FROM strategy_positions WHERE strategy_key=? AND status='OPEN'",
                    (key,),
                ).fetchall()
            ]
            return {"latest": latest, "open_symbols": open_symbols}
        finally:
            con.close()


def process_hull_alpha_15m_candle(symbol: str, candle_ts: str, ohlc: dict,
                                  features: dict, signal: dict):
    """Record and manage the isolated no-MTF 15m HULL/AlphaTrend PAPER portfolio."""
    key = HULL_ALPHA_15M_KEY
    cfg = load_config()
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        raise ValueError("symbol is required")
    ts = datetime.fromisoformat(str(candle_ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    clean_ohlc = {name: float(ohlc[name]) for name in ("open", "high", "low", "close")}
    if any(not math.isfinite(value) or value <= 0 for value in clean_ohlc.values()):
        raise ValueError("15m OHLC values must be finite and positive")
    price = _num(features.get("entry_price"), clean_ohlc["close"])
    atr = _num(features.get("atr"))
    if price is None or price <= 0:
        raise ValueError("15m entry price must be finite and positive")
    if atr is None or atr <= 0:
        raise ValueError("15m ATR must be finite and positive")
    strategy_cfg = _config_for_strategy(cfg, key)
    metrics = {
        "price": price,
        "atr": atr,
        "rsi": _num(features.get("rsi")),
        "adx": _num(features.get("adx")),
        "volume_ratio": _num(features.get("volume_ratio")),
        "ema20_distance_pct": _num(features.get("ema20_distance_pct")),
    }
    direction = str(signal.get("direction") or "").upper()
    if direction not in {"LONG", "SHORT"}:
        direction = ""
    with LOCK:
        con = _db()
        try:
            exists = con.execute(
                "SELECT 1 FROM strategy_15m_market_history WHERE symbol=? AND candle_ts=?",
                (symbol, ts),
            ).fetchone()
            if exists:
                return {"duplicate": True, "signal": False}
            con.execute(
                """INSERT INTO strategy_15m_market_history(symbol,candle_ts,open,high,low,close,atr)
                VALUES(?,?,?,?,?,?,?)""",
                (symbol, ts, clean_ohlc["open"], clean_ohlc["high"], clean_ohlc["low"],
                 clean_ohlc["close"], atr),
            )
            cutoff = (datetime.fromisoformat(ts) - timedelta(days=30)).isoformat()
            con.execute(
                "DELETE FROM strategy_15m_market_history WHERE symbol=? AND candle_ts<?",
                (symbol, cutoff),
            )
            _manage_open_positions(
                con, symbol, ts, clean_ohlc, atr, cfg, strategy_keys=(key,)
            )
            if not direction:
                con.commit()
                return {"duplicate": False, "signal": False}

            status = "BLOCKED"
            reason = str(signal.get("reason") or "Signal filters did not pass.")[:500]
            pos_id = None
            if not cfg["enabled"].get(key, True):
                status, reason = "DISABLED", "Forward PAPER strategy is disabled."
            elif bool(signal.get("passed")):
                cooldown = con.execute(
                    "SELECT exit_ts FROM strategy_positions WHERE strategy_key=? AND symbol=? "
                    "AND status='CLOSED' ORDER BY exit_ts DESC LIMIT 1",
                    (key, symbol),
                ).fetchone()
                if cooldown and cooldown["exit_ts"]:
                    try:
                        if datetime.fromisoformat(ts) - datetime.fromisoformat(cooldown["exit_ts"]) < timedelta(
                            minutes=int(strategy_cfg["cooldown_minutes"])
                        ):
                            status, reason = "SKIPPED", "Post-exit cooldown is active for this strategy/symbol."
                        else:
                            status, reason = "CANDIDATE", "AlphaTrend label and Hull direction aligned; no MTF gate."
                    except ValueError:
                        status, reason = "CANDIDATE", "AlphaTrend label and Hull direction aligned; no MTF gate."
                else:
                    status, reason = "CANDIDATE", "AlphaTrend label and Hull direction aligned; no MTF gate."
                existing = con.execute(
                    "SELECT 1 FROM strategy_positions WHERE strategy_key=? AND symbol=? AND status='OPEN'",
                    (key, symbol),
                ).fetchone()
                if existing:
                    status, reason = "SKIPPED", "This strategy already has an open virtual position for this symbol."
                if status == "CANDIDATE":
                    status, reason, pos_id = _record_signal(
                        con, key, symbol, direction, ts, price, metrics, status, reason, cfg
                    )

            detail = reason
            if signal.get("hull_direction"):
                detail += f" Hull={signal['hull_direction']}."
            con.execute(
                """INSERT OR IGNORE INTO strategy_signals
                (strategy_key,symbol,direction,candle_ts,price,status,reason,position_id,
                 rsi,adx,volume_ratio,atr,ema20_distance_pct,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, symbol, direction, ts, price, status, detail[:900], pos_id,
                 metrics["rsi"], metrics["adx"], metrics["volume_ratio"], atr,
                 metrics["ema20_distance_pct"], datetime.now(timezone.utc).isoformat()),
            )
            con.commit()
            return {"duplicate": False, "signal": True, "status": status, "position_id": pos_id}
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def hull_alpha_15m_scan_state():
    """Return persisted 15m checkpoints and open symbols for restart-safe scans."""
    key = HULL_ALPHA_15M_KEY
    with LOCK:
        con = _db()
        try:
            latest = {
                str(row["symbol"]): str(row["candle_ts"])
                for row in con.execute(
                    "SELECT symbol,MAX(candle_ts) candle_ts FROM strategy_15m_market_history GROUP BY symbol"
                ).fetchall()
            }
            open_symbols = [
                str(row["symbol"])
                for row in con.execute(
                    "SELECT DISTINCT symbol FROM strategy_positions WHERE strategy_key=? AND status='OPEN'",
                    (key,),
                ).fetchall()
            ]
            return {"latest": latest, "open_symbols": open_symbols}
        finally:
            con.close()


def hull_paper_dashboard_data():
    cfg = load_config()
    result = []
    with HULL_READ_LOCK:
        con = _readonly_db()
        try:
            for key in (HULL_ALPHA_5M_KEY, HULL_ALPHA_15M_KEY):
                timeframe = "5m" if key == HULL_ALPHA_5M_KEY else "15m"
                history_table = (
                    "strategy_5m_market_history"
                    if key == HULL_ALPHA_5M_KEY
                    else "strategy_15m_market_history"
                )
                account = con.execute(
                    "SELECT equity FROM strategy_accounts WHERE strategy_key=?",
                    (key,),
                ).fetchone()
                if account is None:
                    raise RuntimeError(f"Missing Forward PAPER account for {key}.")
                open_rows = con.execute(
                    "SELECT * FROM strategy_positions WHERE strategy_key=? AND status='OPEN' ORDER BY entry_ts DESC",
                    (key,),
                ).fetchall()
                closed = con.execute(
                    "SELECT COUNT(*) count, "
                    "COALESCE(SUM(CASE WHEN pnl_usdt>0 THEN 1 ELSE 0 END),0) wins, "
                    "COALESCE(SUM(CASE WHEN pnl_usdt<0 THEN 1 ELSE 0 END),0) losses, "
                    "COALESCE(SUM(CASE WHEN pnl_usdt>0 THEN pnl_usdt ELSE 0 END),0) gross_profit, "
                    "COALESCE(SUM(CASE WHEN pnl_usdt<0 THEN -pnl_usdt ELSE 0 END),0) gross_loss, "
                    "COALESCE(SUM(pnl_usdt),0) pnl "
                    "FROM strategy_positions WHERE strategy_key=? AND status='CLOSED'",
                    (key,),
                ).fetchone()
                config = _config_for_strategy(cfg, key)
                positions = []
                unrealized = 0.0
                for pos in open_rows:
                    last = con.execute(
                        f"SELECT candle_ts,close FROM {history_table} WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",
                        (pos["symbol"],),
                    ).fetchone()
                    mark = float(last["close"]) if last else None
                    position_unrealized = None
                    if mark is not None and float(pos["qty"]) > 0:
                        sign = 1 if pos["direction"] == "LONG" else -1
                        position_unrealized = (
                            sign * float(pos["qty"]) * (mark - float(pos["entry_price"]))
                            - float(pos["entry_fee"])
                            - float(pos["qty"]) * mark * float(config["fee_rate"])
                        )
                        unrealized += position_unrealized
                    partial_pnl = float(pos["partial_net_pnl_usdt"] or 0.0)
                    positions.append({
                        "id": int(pos["id"]),
                        "symbol": str(pos["symbol"]),
                        "direction": str(pos["direction"]),
                        "timeframe": timeframe,
                        "entry_ts": str(pos["entry_ts"]),
                        "entry_price": float(pos["entry_price"]),
                        "initial_stop": float(pos["initial_stop"]),
                        "active_stop": float(pos["stop"]),
                        "target": float(pos["target"]) if pos["target"] is not None else None,
                        "tp_activated": bool(pos["tp_activated"]),
                        "management_mode": str(pos["management_mode"] or ""),
                        "qty": float(pos["qty"]),
                        "margin": float(pos["margin"]),
                        "leverage": float(pos["leverage"]),
                        "mark_price": mark,
                        "last_candle_ts": str(last["candle_ts"]) if last else None,
                        "unrealized_pnl": position_unrealized,
                        "partial_realized_pnl": partial_pnl,
                        "net_pnl": partial_pnl + position_unrealized if position_unrealized is not None else None,
                    })
                count = int(closed["count"])
                wins = int(closed["wins"])
                losses = int(closed["losses"])
                gross_loss = float(closed["gross_loss"])
                gross_profit = float(closed["gross_profit"])
                account_equity = float(account["equity"])
                configured_margin = account_equity * float(config["margin_pct"]) / 100.0
                partial_open = float(con.execute(
                    "SELECT COALESCE(SUM(partial_net_pnl_usdt),0) FROM strategy_positions "
                    "WHERE strategy_key=? AND status='OPEN'",
                    (key,),
                ).fetchone()[0] or 0.0)
                result.append({
                    "key": key,
                    "name": STRATEGY_NAMES[key],
                    "timeframe": timeframe,
                    "enabled": bool(cfg["enabled"].get(key, True)),
                    "signals": int(con.execute(
                        "SELECT COUNT(*) FROM strategy_signals WHERE strategy_key=?",
                        (key,),
                    ).fetchone()[0] or 0),
                    "open_count": len(positions),
                    "margin_used": sum(position["margin"] for position in positions),
                    "closed": count,
                    "wins": wins,
                    "losses": losses,
                    "win_rate_pct": wins / (wins + losses) * 100.0 if wins + losses else None,
                    "profit_factor": gross_profit / gross_loss if gross_loss else (
                        "∞" if gross_profit > 0 else None
                    ),
                    "realized_pnl": float(closed["pnl"]) + partial_open,
                    "unrealized_pnl": unrealized,
                    "equity": account_equity,
                    "equity_with_unrealized": account_equity + unrealized,
                    "configured_margin_usdt": configured_margin,
                    "configured_nominal_usdt": configured_margin * float(config["leverage"]),
                    "configured_margin_pct": float(config["margin_pct"]),
                    "configured_leverage": float(config["leverage"]),
                    "last_signal_ts": con.execute(
                        "SELECT MAX(candle_ts) FROM strategy_signals WHERE strategy_key=?",
                        (key,),
                    ).fetchone()[0],
                    "positions": positions,
                })
            return {"strategies": result, "config": hull_config()}
        finally:
            con.close()


def hull_position_chart(position_id):
    try:
        position_id = int(position_id)
    except (TypeError, ValueError, OverflowError):
        return None
    with HULL_READ_LOCK:
        con = _readonly_db()
        try:
            pos = con.execute(
                "SELECT * FROM strategy_positions WHERE id=? AND strategy_key IN (?,?)",
                (position_id, HULL_ALPHA_5M_KEY, HULL_ALPHA_15M_KEY),
            ).fetchone()
            if pos is None:
                return None
            is_5m = pos["strategy_key"] == HULL_ALPHA_5M_KEY
            timeframe = "5m" if is_5m else "15m"
            interval_minutes = 5 if is_5m else 15
            history_table = "strategy_5m_market_history" if is_5m else "strategy_15m_market_history"
            entry_at = datetime.fromisoformat(str(pos["entry_ts"]))
            start_at = entry_at - timedelta(minutes=interval_minutes * 24)
            end_at = (
                datetime.fromisoformat(str(pos["exit_ts"]))
                if pos["exit_ts"]
                else datetime.now(timezone.utc)
            )
            rows = con.execute(
                f"SELECT candle_ts,open,high,low,close FROM {history_table} "
                "WHERE symbol=? AND candle_ts>=? AND candle_ts<=? ORDER BY candle_ts LIMIT 1000",
                (
                    pos["symbol"],
                    start_at.isoformat(),
                    end_at.isoformat(),
                ),
            ).fetchall()
            candles = []
            for row in rows:
                ts = datetime.fromisoformat(str(row["candle_ts"]))
                candles.append({
                    "time": int(ts.timestamp()),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                })
            events = [
                {
                    "event": str(row["event"]),
                    "ts": str(row["ts"]),
                    "price": float(row["price"]) if row["price"] is not None else None,
                    "detail": str(row["detail"] or ""),
                }
                for row in con.execute(
                    "SELECT event,ts,price,detail FROM strategy_events WHERE position_id=? ORDER BY ts,id",
                    (position_id,),
                ).fetchall()
            ]
            return {
                "id": position_id,
                "symbol": str(pos["symbol"]),
                "direction": str(pos["direction"]),
                "timeframe": timeframe,
                "status": str(pos["status"]),
                "entry_price": float(pos["entry_price"]),
                "initial_stop": float(pos["initial_stop"]),
                "active_stop": float(pos["stop"]),
                "target": float(pos["target"]) if pos["target"] is not None else None,
                "tp_activated": bool(pos["tp_activated"]),
                "entry_ts": str(pos["entry_ts"]),
                "exit_ts": str(pos["exit_ts"]) if pos["exit_ts"] else None,
                "exit_price": float(pos["exit_price"]) if pos["exit_price"] is not None else None,
                "candles": candles,
                "events": events,
            }
        finally:
            con.close()


def toggle_strategy(key: str, enabled: bool):
    return set_strategy_enabled(key, enabled)

def dashboard_data():
    cfg = load_config()
    with LOCK:
        con = _db()
        try:
            result = []
            for key, name in STRATEGY_NAMES.items():
                strategy_cfg = _config_for_strategy(cfg, key)
                account = _account(con,key)
                signals = con.execute(
                    "SELECT COUNT(*) n FROM strategy_signals WHERE strategy_key=?", (key,)
                ).fetchone()["n"]
                accepted = con.execute(
                    "SELECT COUNT(*) n FROM strategy_positions WHERE strategy_key=?", (key,)
                ).fetchone()["n"]
                open_rows = con.execute(
                    "SELECT COUNT(*) n,COALESCE(SUM(margin),0) margin FROM strategy_positions WHERE strategy_key=? AND status='OPEN'",
                    (key,)
                ).fetchone()
                partial_rows = con.execute(
                    "SELECT COUNT(*) n,COALESCE(SUM(partial_net_pnl_usdt),0) pnl "
                    "FROM strategy_positions WHERE strategy_key=? AND partial_qty>0",
                    (key,)
                ).fetchone()
                open_partial_pnl = float(con.execute(
                    "SELECT COALESCE(SUM(partial_net_pnl_usdt),0) FROM strategy_positions "
                    "WHERE strategy_key=? AND status='OPEN' AND partial_qty>0",
                    (key,)
                ).fetchone()[0] or 0.0)
                closed_rows = con.execute(
                    "SELECT COUNT(*) n,COALESCE(SUM(CASE WHEN pnl_usdt>0 THEN 1 ELSE 0 END),0) wins,"
                    "COALESCE(SUM(CASE WHEN pnl_usdt<0 THEN 1 ELSE 0 END),0) losses,"
                    "COALESCE(SUM(CASE WHEN pnl_usdt>0 THEN pnl_usdt ELSE 0 END),0) gross_profit,"
                    "COALESCE(SUM(CASE WHEN pnl_usdt<0 THEN -pnl_usdt ELSE 0 END),0) gross_loss,"
                    "COALESCE(AVG(roi_pct),0) avg_roi,COALESCE(AVG(mfe_pct),0) avg_mfe,"
                    "COALESCE(AVG(mae_pct),0) avg_mae,COALESCE(SUM(pnl_usdt),0) pnl "
                    "FROM strategy_positions WHERE strategy_key=? AND status='CLOSED'",
                    (key,)
                ).fetchone()
                wins, losses = int(closed_rows["wins"]), int(closed_rows["losses"])
                decisive = wins+losses
                pf = (float(closed_rows["gross_profit"])/float(closed_rows["gross_loss"])) if float(closed_rows["gross_loss"])>0 else ("∞" if float(closed_rows["gross_profit"])>0 else None)
                unrealized = 0.0
                # Use latest observed candle close for current virtual P/L; no live quote requests here.
                open_positions = con.execute("SELECT * FROM strategy_positions WHERE strategy_key=? AND status='OPEN'",(key,)).fetchall()
                for pos in open_positions:
                    history_table = (
                        "strategy_5m_market_history" if key == "HULL_ALPHA_TREND_5M"
                        else "strategy_15m_market_history" if key == HULL_ALPHA_15M_KEY
                        else "market_history"
                    )
                    last = con.execute(
                        f"SELECT close FROM {history_table} WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",
                        (pos["symbol"],),
                    ).fetchone()
                    if last and float(pos["qty"])>0:
                        sign = 1 if pos["direction"]=="LONG" else -1
                        mark = float(last["close"])
                        unrealized += sign*float(pos["qty"])*(mark-float(pos["entry_price"])) - float(pos["entry_fee"]) - float(pos["qty"])*mark*float(strategy_cfg["fee_rate"])
                first_signal_ts = con.execute(
                    "SELECT MIN(candle_ts) FROM strategy_signals WHERE strategy_key=?", (key,)
                ).fetchone()[0]
                result.append({
                    "key":key,"name":name,"enabled": bool(cfg["enabled"].get(key,True)) if key in EXPERIMENTS else True,
                    "locked": key in LIVE_REFERENCE,"signals":int(signals),"accepted":int(accepted),
                    "open":int(open_rows["n"]),"margin_used":round(float(open_rows["margin"]),4),
                    "closed":int(closed_rows["n"]),"wins":wins,"losses":losses,
                    "partial_closes":int(partial_rows["n"]),
                    "partial_realized_net_pnl":float(partial_rows["pnl"]),
                    "win_rate":(wins/decisive*100.0) if decisive else None,
                    "avg_roi_pct":float(closed_rows["avg_roi"]) if int(closed_rows["n"]) else None,
                    "avg_mfe_pct":float(closed_rows["avg_mfe"]) if int(closed_rows["n"]) else None,
                    "avg_mae_pct":float(closed_rows["avg_mae"]) if int(closed_rows["n"]) else None,
                    "profit_factor":pf,"realized_pnl":float(closed_rows["pnl"])+open_partial_pnl,
                    "open_partial_realized_pnl":open_partial_pnl,
                    "partial_realized_net_pnl":float(partial_rows["pnl"]),
                    "unrealized_pnl":unrealized,"equity":float(account["equity"]),
                    "max_drawdown_pct":float(con.execute("SELECT COALESCE(MAX(drawdown_pct),0) FROM strategy_equity_marks WHERE strategy_key=?",(key,)).fetchone()[0] or 0.0),
                    "first_signal_ts":first_signal_ts,
                    "last_signal_ts":con.execute("SELECT MAX(candle_ts) FROM strategy_signals WHERE strategy_key=?",(key,)).fetchone()[0]
                })
            last_event = con.execute("SELECT MAX(ts) FROM strategy_events").fetchone()[0]
            first_observed_candle = con.execute("SELECT MIN(candle_ts) FROM market_history").fetchone()[0]
            last_observed_candle = con.execute("SELECT MAX(candle_ts) FROM market_history").fetchone()[0]
            symbols_observed = int(con.execute("SELECT COUNT(DISTINCT symbol) FROM market_history").fetchone()[0] or 0)
            lens_reviews = []
            for lens_key in LENS_KEYS:
                aggregate = con.execute(
                    "SELECT COUNT(*) total,COALESCE(SUM(passed),0) passed FROM signal_lens_reviews WHERE lens_key=?",
                    (lens_key,)
                ).fetchone()
                strategy_row = next((row for row in result if row["key"] == lens_key), {})
                total = int(aggregate["total"] or 0)
                passed = int(aggregate["passed"] or 0)
                lens_reviews.append({
                    "key": lens_key, "name": STRATEGY_NAMES.get(lens_key, lens_key),
                    "evaluated": total, "passed": passed, "rejected": total-passed,
                    "pass_rate_pct": (passed/total*100.0) if total else None,
                    "virtual_signals": int(strategy_row.get("signals", 0)),
                    "closed": int(strategy_row.get("closed", 0)),
                    "wins": int(strategy_row.get("wins", 0)),
                    "losses": int(strategy_row.get("losses", 0)),
                    "win_rate": strategy_row.get("win_rate"),
                    "avg_roi_pct": strategy_row.get("avg_roi_pct"),
                    "profit_factor": strategy_row.get("profit_factor"),
                    "realized_pnl": strategy_row.get("realized_pnl", 0.0),
                })
            recent_lens_reviews = []
            for row in con.execute(
                "WITH ranked AS ("
                " SELECT symbol,candle_ts,direction,lens_key,passed,score,reason,checks_json,id,"
                " ROW_NUMBER() OVER (PARTITION BY symbol,direction,lens_key ORDER BY candle_ts DESC,id DESC) AS rn"
                " FROM signal_lens_reviews) "
                "SELECT symbol,candle_ts,direction,lens_key,passed,score,reason,checks_json "
                "FROM ranked WHERE rn=1 ORDER BY candle_ts DESC,symbol,direction,lens_key LIMIT 12000"
            ).fetchall():
                item = dict(row)
                try:
                    detail = json.loads(item.pop("checks_json") or "{}")
                except (TypeError, ValueError, json.JSONDecodeError):
                    detail = {}
                item["checks"] = detail.get("checks", {}) if isinstance(detail, dict) else {}
                item["metrics"] = detail.get("metrics", {}) if isinstance(detail, dict) else {}
                recent_lens_reviews.append(item)
            latest_lens_candle = con.execute("SELECT MAX(candle_ts) FROM signal_lens_reviews").fetchone()[0]
            latest_lens_symbols = 0
            if latest_lens_candle:
                latest_lens_symbols = int(con.execute(
                    "SELECT COUNT(DISTINCT symbol) FROM signal_lens_reviews WHERE candle_ts=?",
                    (latest_lens_candle,)
                ).fetchone()[0] or 0)
            return {
                "ok":True,"config":cfg,"strategies":result,"db_path":str(_paths()[0]),
                "last_event_ts":last_event,"first_observed_candle_ts":first_observed_candle,
                "last_observed_candle_ts":last_observed_candle,
                "symbols_observed":symbols_observed,
                "signal_lenses":lens_reviews,"recent_lens_reviews":recent_lens_reviews,
                "scan_mode":"PARALLEL",
                "scan_workers":max(1, min(8, int(os.getenv("ANALYSIS_WORKERS", "4")))),
                "scan_symbols_last_candle":latest_lens_symbols,
                "scan_last_candle_ts":latest_lens_candle,
                "scan_scope":"Visos aktyvios kripto USDT perpetual rinkos; siauresnis sąrašas tik pasirinkus SELECTED režimą",
                "confirmation_policy":"15m entry timing + closed 1h direction + closed 4h regime; 15 filters × LONG/SHORT, PASS and REJECT",
            }
        finally:
            con.close()


def symbol_analysis(symbol: str, as_of: str | None = None):
    """Return the canonical 15m/1h/4h + LONG/SHORT lens analysis for one symbol.

    Dashboard Live Analysis, the full AI Analysis page and Trade Details all read
    this same persisted review bundle. When ``as_of`` is supplied, the newest
    completed analysis candle at or before that timestamp is returned, which
    makes Trade Details show the conditions that existed when the trade opened.
    """
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        return {"available": False, "symbol": "", "directions": {}, "timeframes": {}}
    con = _db()
    try:
        cutoff = None
        if as_of:
            try:
                dt = datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                cutoff = dt.astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError):
                cutoff = str(as_of)
        if cutoff:
            latest = con.execute(
                "SELECT MAX(candle_ts) FROM signal_lens_reviews WHERE symbol=? AND candle_ts<=?",
                (symbol, cutoff),
            ).fetchone()[0]
        else:
            latest = con.execute(
                "SELECT MAX(candle_ts) FROM signal_lens_reviews WHERE symbol=?", (symbol,)
            ).fetchone()[0]
        if not latest:
            return {"available": False, "symbol": symbol, "as_of": cutoff,
                    "candle_ts": None, "timeframes": {}, "directions": {}}
        rows = con.execute(
            "SELECT direction,lens_key,passed,score,reason,checks_json,created_at "
            "FROM signal_lens_reviews WHERE symbol=? AND candle_ts=? "
            "ORDER BY direction,lens_key",
            (symbol, latest),
        ).fetchall()
        lens_order = {key: index for index, key in enumerate(LENS_KEYS)}
        rows = sorted(
            rows,
            key=lambda row: (str(row["direction"] or "").upper(),
                             lens_order.get(row["lens_key"], len(lens_order))),
        )
        directions = {"LONG": {"passed": 0, "evaluated": 0, "filters": []},
                      "SHORT": {"passed": 0, "evaluated": 0, "filters": []}}
        timeframes = {}
        created_at = None
        for row in rows:
            direction = str(row["direction"] or "").upper()
            if direction not in directions:
                continue
            try:
                detail = json.loads(row["checks_json"] or "{}")
            except (TypeError, ValueError, json.JSONDecodeError):
                detail = {}
            metrics = detail.get("metrics", {}) if isinstance(detail, dict) else {}
            checks = detail.get("checks", {}) if isinstance(detail, dict) else {}
            if not timeframes and isinstance(metrics.get("timeframes"), dict):
                timeframes = metrics.get("timeframes") or {}
            created_at = row["created_at"] or created_at
            item = {
                "key": row["lens_key"],
                "name": STRATEGY_NAMES.get(row["lens_key"], row["lens_key"]),
                "passed": bool(row["passed"]),
                "score": float(row["score"] or 0.0),
                "reason": str(row["reason"] or ""),
                "checks": checks if isinstance(checks, dict) else {},
                "metrics": metrics if isinstance(metrics, dict) else {},
            }
            directions[direction]["filters"].append(item)
            directions[direction]["evaluated"] += 1
            directions[direction]["passed"] += int(item["passed"])
        for item in directions.values():
            item["rejected"] = max(0, item["evaluated"] - item["passed"])
            item["pass_rate_pct"] = (item["passed"] / item["evaluated"] * 100.0) if item["evaluated"] else None
        return {
            "available": any(x["evaluated"] for x in directions.values()),
            "symbol": symbol, "as_of": cutoff, "candle_ts": latest,
            "created_at": created_at, "timeframes": timeframes,
            "directions": directions,
            "source": "signal_lens_reviews",
        }
    finally:
        con.close()

def self_test():
    """Exercise directional lenses, LONG/SHORT outcomes, and paired 30/70 management."""
    def evaluate(volume, adx, price=102.0, mtf=None, macd=0.2):
        f={"ema20":100.0,"ema50":99.0,"rsi":60.0,"adx":adx,"volume_ratio":volume,
           "atr":1.0,"macd_hist":macd,"support_20":95.0,"resistance_20":110.0,
           "vwap":100.0,"relative_strength_24h":1.0,"btc_correlation_20":0.8,
           "btc_return_20":0.01,"cvd_divergence":"BULLISH","oi_change_pct":1.0,
           "liquidation_cascade":"BULLISH"}
        o={"open":price-0.5,"high":price+1,"low":price-1,"close":price}
        mtf=mtf or {
            "1h":{"trend":"BULLISH","close":102.0,"ema20":100.0,"ema50":99.0,"rsi":60.0,"adx":25.0,"macd_hist":0.2,"volume_ratio":1.1},
            "4h":{"trend":"BULLISH","close":102.0,"ema20":100.0,"ema50":99.0,"rsi":60.0,"adx":22.0,"macd_hist":0.2,"volume_ratio":1.0},
        }
        with sqlite3.connect(":memory:") as c:
            return _strategy_flags("TESTUSDT",datetime.now(timezone.utc).isoformat(),o,f,mtf,"BUY",True,c,_default_config())
    flags, metrics=evaluate(1.3,31.0,102.0)
    assert flags["CURRENT_GATE_PARTIAL_30_70"]
    assert flags["LONG_FILTER_B_VOLUME_12"] and flags["LONG_FILTER_C_ADX_30"]
    assert flags["LONG_FILTER_E_VOLUME_ADX"] and flags["LONG_FILTER_H_ALL_THREE"]
    # New no-chase + volume strategy is accepted only when the base LONG is not extended.
    no_chase_flags, _ = evaluate(1.3,25.0,101.0)
    assert no_chase_flags["LONG_NO_CHASE_VOLUME_12"]
    assert flags["LENS_VWAP_ANALYSIS"] and flags["LENS_RELATIVE_STRENGTH"]
    assert flags["LENS_BTC_CORRELATION"] and flags["LENS_CVD_DIVERGENCE"]
    assert metrics["direction_by_key"]["CURRENT_GATE_PARTIAL_30_70"]=="LONG"
    assert len(metrics["lens_reviews"])==30
    assert set(metrics["timeframes"]) == {"15m", "1h", "4h"}
    # A 4h regime conflict must block full three-timeframe trend alignment.
    conflicted = {
        "1h": {"trend":"BULLISH","close":102.0,"ema20":100.0,"ema50":99.0,"rsi":60.0,"adx":25.0,"macd_hist":0.2,"volume_ratio":1.1},
        "4h": {"trend":"BEARISH","close":98.0,"ema20":100.0,"ema50":101.0,"rsi":40.0,"adx":22.0,"macd_hist":-0.2,"volume_ratio":1.0},
    }
    conflict_flags, _ = evaluate(1.3, 31.0, 100.4, mtf=conflicted)
    assert not conflict_flags["LENS_TREND_PULLBACK"]
    # Trend-aligned SHORT lens can evaluate independently even when the LOCAL candidate is HOLD.
    short_mtf={
        "1h":{"trend":"BEARISH","close":98.0,"ema20":100.0,"ema50":101.0,"rsi":40.0,"adx":25.0,"macd_hist":-0.2,"volume_ratio":1.1},
        "4h":{"trend":"BEARISH","close":98.0,"ema20":100.0,"ema50":101.0,"rsi":40.0,"adx":22.0,"macd_hist":-0.2,"volume_ratio":1.0},
    }
    short_f={"ema20":100.0,"ema50":101.0,"rsi":40.0,"adx":32.0,"volume_ratio":1.3,
             "atr":1.0,"macd_hist":-0.2,"support_20":99.0,"resistance_20":105.0,
             "vwap":100.0,"relative_strength_24h":-1.0,"btc_correlation_20":0.8,
             "btc_return_20":-0.01,"cvd_divergence":"BEARISH","oi_change_pct":1.0,
             "liquidation_cascade":"BEARISH"}
    short_o={"open":98.5,"high":99.0,"low":97.0,"close":98.0}
    with sqlite3.connect(":memory:") as c:
        short_flags, short_metrics=_strategy_flags("TESTUSDT",datetime.now(timezone.utc).isoformat(),
            short_o,short_f,short_mtf,"HOLD",False,c,_default_config())
    assert short_flags["LENS_VWAP_ANALYSIS"] and short_flags["LENS_RELATIVE_STRENGTH"]
    assert short_flags["LENS_CVD_DIVERGENCE"]
    assert short_metrics["direction_by_key"]["LENS_VWAP_ANALYSIS"]=="SHORT"
    print("FORWARD PAPER SELF-TEST PASSED: strategy filters, LONG/SHORT lenses, 15m+1h+4h context, 4h conflict guard, paired 30/70 key.")

