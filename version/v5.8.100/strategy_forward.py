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
    "LONG_FILTER_C_ADX_30": "LONG Filter C · ADX ≥30",
    "LONG_FILTER_E_VOLUME_ADX": "LONG Filter E · Volume + ADX",
    "LONG_FILTER_H_ALL_THREE": "LONG Filter H · All three filters",
}
# Explicit idempotent registration for the four historical LONG-filter variants.
# Keep these keys in the live Forward PAPER observer as well as the offline backtest.
STRATEGY_NAMES.update({
    "LONG_FILTER_B_VOLUME_12": "LONG Filter B · Volume ≥1.2",
    "LONG_FILTER_C_ADX_30": "LONG Filter C · ADX ≥30",
    "LONG_FILTER_E_VOLUME_ADX": "LONG Filter E · Volume + ADX",
    "LONG_FILTER_H_ALL_THREE": "LONG Filter H · All three filters",
})
LIVE_REFERENCE = {"CURRENT_GATE"}
EXPERIMENTS = set(STRATEGY_NAMES) - LIVE_REFERENCE

def _paths():
    root = Path.home() / "autotrading" / "strategies"
    return root / "forward_paper.sqlite3", root / "forward_config.json"

def _default_config():
    return {
        "initial_equity": 250.0,
        "margin_pct": 3.0,
        "leverage": 10.0,
        "stop_atr": 1.8,
        "post_tp_trail_atr": 1.5,
        "max_stop_price_pct": 6.0,
        "max_open_positions": 3,
        "max_total_margin_pct": 9.0,
        "max_hold_hours": 48.0,
        "fee_rate": 0.00055,
        "slippage": 0.00020,
        "cooldown_minutes": 30,
        "long_h_ema20_distance_pct": 2.5,
        "enabled": {k: True for k in EXPERIMENTS},
    }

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
    CREATE INDEX IF NOT EXISTS idx_market_history_symbol_ts ON market_history(symbol,candle_ts);
    """)
    now = datetime.now(timezone.utc).isoformat()
    for key in STRATEGY_NAMES:
        con.execute(
            "INSERT OR IGNORE INTO strategy_accounts(strategy_key,equity,peak_equity,realized_pnl,updated_at) VALUES(?,?,?,?,?)",
            (key, _default_config()["initial_equity"], _default_config()["initial_equity"], 0.0, now)
        )
        con.execute(
            "INSERT INTO strategy_equity_marks(strategy_key,ts,equity,peak_equity,drawdown_pct) "
            "SELECT ?,?,?,?,0 WHERE NOT EXISTS (SELECT 1 FROM strategy_equity_marks WHERE strategy_key=?)",
            (key, now, _default_config()["initial_equity"], _default_config()["initial_equity"], key)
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
    e20, e50 = _num(f.get("ema20")), _num(f.get("ema50"))
    rsi, adx = _num(f.get("rsi")), _num(f.get("adx"))
    vol, atr = _num(f.get("volume_ratio")), _num(f.get("atr"))
    macd = _num(f.get("macd_hist"))
    support, resistance = _num(f.get("support_20")), _num(f.get("resistance_20"))
    if None in (price, high, low, e20, e50, rsi, adx, vol, atr) or price <= 0 or atr <= 0:
        return {}, None
    t1, t4 = _trend(mtf, "1h"), _trend(mtf, "4h")
    dist_long_atr = (price - e20) / atr
    dist_short_atr = (e20 - price) / atr
    ema_bull = price > e20 and e20 > e50
    ema_bear = price < e20 and e20 < e50
    ema_distance_pct = abs(price - e20) / price * 100.0
    base_long = str(base_action).upper() == "BUY" and bool(base_gate_passed)
    base_short = str(base_action).upper() == "SELL" and bool(base_gate_passed)
    current_gate = base_long or base_short
    flags = {key: False for key in STRATEGY_NAMES}
    flags["CURRENT_GATE"] = current_gate
    if base_long or base_short:
        if base_long:
            flags["CURRENT_GATE_NO_CHASE"] = bool(0 <= dist_long_atr <= 1.5 and rsi <= 75)
        else:
            flags["CURRENT_GATE_NO_CHASE"] = bool(0 <= dist_short_atr <= 1.5 and rsi >= 20)
    if base_short or t1 == "BEARISH":
        flags["SHORT_CONTINUATION_BASE"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 28 and vol >= 1.0
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5
        )
        flags["SHORT_CONTINUATION_30_12"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 30 and vol >= 1.2
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5
        )
        flags["SHORT_CONTINUATION_35_12"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short_atr <= 1.5
        )
        support_break = support is not None and price <= support - 0.10 * atr
        flags["SHORT_MIXED_CONTINUATION"] = bool(
            t1 == "BEARISH" and t4 == "MIXED" and adx >= 30 and vol >= 1.5
            and ema_bear and 25 <= rsi <= 60 and 0 <= dist_short_atr <= 1.5 and support_break
        )
        flags["SHORT_OVERSOLD_BREAKDOWN"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and rsi < 25 and macd is not None and macd < 0 and support_break
            and ema_bear and 0 <= dist_short_atr <= 1.5
        )
        flags["SHORT_OVERSOLD_BREAKDOWN_EXTENDED"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and rsi < 25 and macd is not None and macd < 0 and support_break
            and ema_bear and 0 <= dist_short_atr <= 4.0
        )
    if base_long or t1 == "BULLISH":
        flags["LONG_CONFIRMATION"] = bool(
            t1 == "BULLISH" and t4 == "BULLISH" and adx >= 22 and vol >= 1.2
            and 45 <= rsi <= 72 and ema_bull and 0 <= dist_long_atr <= 1.5
        )
        breakout = resistance is not None and price >= resistance + 0.10 * atr
        common_mixed = bool(
            t1 == "BULLISH" and t4 == "MIXED" and adx >= 22 and vol >= 1.2
            and 50 <= rsi <= 72 and ema_bull and 0 <= dist_long_atr <= 1.5 and breakout
        )
        flags["LONG_MIXED_BREAKOUT_SIMPLE"] = common_mixed
        # A confirmed retest must have a past breakout, then a later touch of resistance.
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
    # User's prior LONG filter experiment: B=Volume, C=ADX, E=B+C, H=A+B+C.
    # A is explicitly reconstructed as EMA20 distance <= 2.5%; keep threshold configurable.
    if base_long:
        flags["LONG_FILTER_B_VOLUME_12"] = bool(vol >= 1.2)
        flags["LONG_FILTER_C_ADX_30"] = bool(adx >= 30)
        flags["LONG_FILTER_E_VOLUME_ADX"] = bool(vol >= 1.2 and adx >= 30)
        flags["LONG_FILTER_H_ALL_THREE"] = bool(
            vol >= 1.2 and adx >= 30 and price > e20
            and ema_distance_pct <= float(cfg.get("long_h_ema20_distance_pct", 2.5))
        )
    return flags, {
        "price": price, "high": high, "low": low, "ema20": e20, "ema50": e50,
        "rsi": rsi, "adx": adx, "volume_ratio": vol, "atr": atr,
        "macd_hist": macd, "support": support, "resistance": resistance,
        "ema20_distance_pct": ema_distance_pct,
    }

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
    net = gross - float(pos["entry_fee"]) - exit_fee
    margin = float(pos["margin"])
    roi = net / margin * 100.0 if margin > 0 else None
    con.execute(
        """UPDATE strategy_positions SET status='CLOSED',exit_ts=?,exit_price=?,exit_reason=?,
        exit_fee=?,pnl_usdt=?,roi_pct=? WHERE id=?""",
        (ts, exit_fill, reason, exit_fee, net, roi, pos["id"])
    )
    # Entry fee was debited at open; add gross less exit fee when closing.
    _account_update_equity(con, pos["strategy_key"], gross - exit_fee, ts)
    _event(con, pos["strategy_key"], pos["symbol"], pos["id"], ts, "CLOSED",
           f"{reason}; net P/L {net:+.4f} USDT; ROI {roi:+.2f}%" if roi is not None else reason, exit_fill)
    con.execute("UPDATE strategy_signals SET status=?,reason=? WHERE position_id=?",
                (reason, f"Closed: {reason}; net P/L {net:+.4f} USDT", pos["id"]))
    return net

def _manage_open_positions(con, symbol, candle_ts, ohlc, atr, cfg):
    ts_dt = datetime.fromisoformat(candle_ts)
    rows = con.execute(
        "SELECT * FROM strategy_positions WHERE symbol=? AND status='OPEN' ORDER BY strategy_key",
        (symbol,)
    ).fetchall()
    for pos in rows:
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
        # Conservative OHLC policy: if the same candle touches stop and target,
        # assume stop happened first (no optimistic intrabar path inference).
        stop_hit = (low <= stop) if sign > 0 else (high >= stop)
        target_hit = False if int(pos["tp_activated"] or 0) else (
            (target is not None and high >= target) if sign > 0 else (target is not None and low <= target)
        )
        if stop_hit:
            reason = "TRAILING_STOP" if int(pos["tp_activated"] or 0) else "HARD_STOP"
            _close_position(con, pos, candle_ts, stop, reason, cfg)
            continue
        if target_hit:
            qty = float(pos["qty"])
            entry_fee = float(pos["entry_fee"])
            fee_rate = float(cfg["fee_rate"])
            slip = float(cfg["slippage"])
            if sign > 0:
                be_stop = (entry + entry_fee / qty) / ((1.0 - slip) * (1.0 - fee_rate))
                be_stop = max(stop, be_stop)
            else:
                be_stop = (entry - entry_fee / qty) / ((1.0 + slip) * (1.0 + fee_rate))
                be_stop = min(stop, be_stop)
            con.execute("UPDATE strategy_positions SET tp_activated=1,stop=?,target=NULL WHERE id=?",
                        (be_stop, pos["id"]))
            _event(con, pos["strategy_key"], symbol, pos["id"], candle_ts, "TP_ACTIVATED",
                   "2R target reached; stop moved to fee-adjusted breakeven; whole virtual position remains open.", close)
            continue
        if int(pos["tp_activated"] or 0):
            atr_now = max(float(atr), 0.0)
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
        if age_hours >= float(cfg["max_hold_hours"]):
            current = con.execute("SELECT * FROM strategy_positions WHERE id=?", (pos["id"],)).fetchone()
            _close_position(con, current, candle_ts, close, "TIME_STOP", cfg)

def _record_signal(con, key, symbol, direction, candle_ts, px, metrics, status, reason, cfg):
    try:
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
                margin = equity * float(cfg["margin_pct"]) / 100.0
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
                        notional = margin * float(cfg["leverage"])
                        qty = notional / entry
                        fee = qty * entry * float(cfg["fee_rate"])
                        stop = entry - sign * stop_move
                        target = entry + sign * (2.0 * stop_move)
                        con.execute(
                            """INSERT INTO strategy_positions(strategy_key,symbol,direction,signal_ts,entry_ts,
                            entry_price,qty,margin,leverage,entry_fee,initial_stop,stop,target,tp_activated,status,
                            highest_price,lowest_price,mfe_pct,mae_pct,last_candle_ts)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,'OPEN',?,?,0,0,?)""",
                            (key,symbol,direction,candle_ts,candle_ts,entry,qty,margin,cfg["leverage"],fee,stop,stop,target,
                             entry,entry,candle_ts)
                        )
                        pos_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                        # Entry fee is paid immediately from that strategy's virtual equity.
                        _account_update_equity(con, key, -fee, candle_ts)
                        _event(con, key, symbol, pos_id, candle_ts, "OPENED",
                               f"{direction}; MARGIN {margin:.2f} USDT; nominal {notional:.2f}; {cfg['leverage']:.1f}x; stop {stop_pct:.2f}% price.",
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
            _manage_open_positions(con,symbol,candle_ts,ohlc,metrics["atr"],cfg)
            _update_history(con,symbol,candle_ts,ohlc,metrics)
            added = 0
            for key, eligible in flags.items():
                if not eligible:
                    continue
                if key != "CURRENT_GATE" and key in EXPERIMENTS and not cfg["enabled"].get(key, True):
                    continue
                direction = "LONG" if key.startswith("LONG") or (key == "CURRENT_GATE" and str(base_action).upper()=="BUY") or (key=="CURRENT_GATE_NO_CHASE" and str(base_action).upper()=="BUY") else "SHORT"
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
            return {"duplicate": False, "signals": added}
        except Exception:
            con.rollback()
            raise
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
                    last = con.execute("SELECT close FROM market_history WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",(pos["symbol"],)).fetchone()
                    if last and float(pos["qty"])>0:
                        sign = 1 if pos["direction"]=="LONG" else -1
                        mark = float(last["close"])
                        unrealized += sign*float(pos["qty"])*(mark-float(pos["entry_price"])) - float(pos["entry_fee"]) - float(pos["qty"])*mark*float(cfg["fee_rate"])
                result.append({
                    "key":key,"name":name,"enabled": bool(cfg["enabled"].get(key,True)) if key in EXPERIMENTS else True,
                    "locked": key in LIVE_REFERENCE,"signals":int(signals),"accepted":int(accepted),
                    "open":int(open_rows["n"]),"margin_used":round(float(open_rows["margin"]),4),
                    "closed":int(closed_rows["n"]),"wins":wins,"losses":losses,
                    "win_rate":(wins/decisive*100.0) if decisive else None,
                    "avg_roi_pct":float(closed_rows["avg_roi"]) if int(closed_rows["n"]) else None,
                    "avg_mfe_pct":float(closed_rows["avg_mfe"]) if int(closed_rows["n"]) else None,
                    "avg_mae_pct":float(closed_rows["avg_mae"]) if int(closed_rows["n"]) else None,
                    "profit_factor":pf,"realized_pnl":float(closed_rows["pnl"]),
                    "unrealized_pnl":unrealized,"equity":float(account["equity"]),
                    "max_drawdown_pct":float(con.execute("SELECT COALESCE(MAX(drawdown_pct),0) FROM strategy_equity_marks WHERE strategy_key=?",(key,)).fetchone()[0] or 0.0),
                    "last_signal_ts":con.execute("SELECT MAX(candle_ts) FROM strategy_signals WHERE strategy_key=?",(key,)).fetchone()[0]
                })
            last_event = con.execute("SELECT MAX(ts) FROM strategy_events").fetchone()[0]
            last_observed_candle = con.execute("SELECT MAX(candle_ts) FROM market_history").fetchone()[0]
            symbols_observed = int(con.execute("SELECT COUNT(DISTINCT symbol) FROM market_history").fetchone()[0] or 0)
            return {
                "ok":True,"config":cfg,"strategies":result,"db_path":str(_paths()[0]),
                "last_event_ts":last_event,"last_observed_candle_ts":last_observed_candle,
                "symbols_observed":symbols_observed
            }
        finally:
            con.close()

def self_test():
    """Exercise isolated B/C/E/H LONG filters plus stop/fee accounting."""
    def evaluate(volume, adx, price=102.0):
        f={"ema20":100.0,"ema50":99.0,"rsi":60.0,"adx":adx,"volume_ratio":volume,
           "atr":1.0,"macd_hist":0.2,"support_20":95.0,"resistance_20":110.0}
        o={"open":price-0.5,"high":price+1,"low":price-1,"close":price}
        mtf={"1h":{"trend":"BULLISH"},"4h":{"trend":"BULLISH"}}
        with sqlite3.connect(":memory:") as c:
            return _strategy_flags("TESTUSDT",datetime.now(timezone.utc).isoformat(),o,f,mtf,"BUY",True,c,_default_config())[0]
    # B: only the Volume filter passes.
    flags=evaluate(1.3,25.0)
    assert flags["LONG_FILTER_B_VOLUME_12"] and not flags["LONG_FILTER_C_ADX_30"]
    assert not flags["LONG_FILTER_E_VOLUME_ADX"] and not flags["LONG_FILTER_H_ALL_THREE"]
    # C: only the ADX filter passes.
    flags=evaluate(1.0,31.0)
    assert not flags["LONG_FILTER_B_VOLUME_12"] and flags["LONG_FILTER_C_ADX_30"]
    assert not flags["LONG_FILTER_E_VOLUME_ADX"] and not flags["LONG_FILTER_H_ALL_THREE"]
    # E: Volume + ADX; H additionally requires the third filter A (EMA20 distance <= configured 2.5%).
    flags=evaluate(1.3,31.0,102.0)
    assert flags["LONG_FILTER_B_VOLUME_12"] and flags["LONG_FILTER_C_ADX_30"]
    assert flags["LONG_FILTER_E_VOLUME_ADX"] and flags["LONG_FILTER_H_ALL_THREE"]
    flags=evaluate(1.3,31.0,104.0)
    assert flags["LONG_FILTER_E_VOLUME_ADX"] and not flags["LONG_FILTER_H_ALL_THREE"]
    required = {"LONG_FILTER_B_VOLUME_12","LONG_FILTER_C_ADX_30","LONG_FILTER_E_VOLUME_ADX","LONG_FILTER_H_ALL_THREE"}
    assert required.issubset(STRATEGY_NAMES)
    assert required.issubset(EXPERIMENTS)
    print("FORWARD PAPER SELF-TEST PASSED: B/C/E/H thresholds, registration and H third-filter guard.")

