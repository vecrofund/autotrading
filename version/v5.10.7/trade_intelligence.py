#!/usr/bin/env python3
"""Deterministic, local trade-intelligence helpers for AutoTrading.

No LLM/API calls. Scores and diagnostics are explainable and persisted with trades.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _num(value, default=None):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _safe_json(value):
    if isinstance(value, dict):
        return {str(k): _safe_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_json(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def classify_market_regime(indicators: dict | None, timeframes: dict | None) -> str:
    """Classify the entry regime from CLOSED 15m/1h/4h context."""
    ind = indicators or {}
    tf = timeframes or {}
    price = _num(ind.get("close") or ind.get("price"))
    atr = _num(ind.get("atr"))
    adx = _num(ind.get("adx"))
    t1 = str((tf.get("1h") or {}).get("trend") or "UNKNOWN").upper()
    t4 = str((tf.get("4h") or {}).get("trend") or "UNKNOWN").upper()
    if price and atr and atr / max(price, 1e-12) >= 0.035:
        return "HIGH_VOLATILITY"
    if adx is not None and adx < 14:
        return "SIDEWAYS"
    if t1 in ("BULLISH", "BEARISH") and t1 == t4 and adx is not None and adx >= 25:
        return "STRONG_TREND"
    if t1 in ("BULLISH", "BEARISH") and t1 == t4:
        return "WEAK_TREND"
    return "MIXED_TREND"


def complete_timeframes(indicators: dict | None, timeframes: dict | None) -> dict:
    """Add the entry 15m context to the 1h/4h packet for a consistent audit."""
    ind = indicators or {}
    result = dict(timeframes or {})
    if not result.get("15m"):
        close = _num(ind.get("close") or ind.get("price"))
        ema20 = _num(ind.get("ema20"))
        ema50 = _num(ind.get("ema50"))
        macd = _num(ind.get("macd_hist"))
        if None not in (close, ema20, ema50, macd):
            trend = ("BULLISH" if close > ema50 and ema20 > ema50 and macd > 0
                     else "BEARISH" if close < ema50 and ema20 < ema50 and macd < 0
                     else "MIXED")
        else:
            trend = "UNKNOWN"
        result["15m"] = {
            "close": close, "ema20": ema20, "ema50": ema50,
            "rsi": _num(ind.get("rsi")), "adx": _num(ind.get("adx")),
            "macd_hist": macd, "volume_ratio": _num(ind.get("volume_ratio")),
            "atr": _num(ind.get("atr")), "trend": trend,
        }
    return result


def score_entry_quality(direction: str, indicators: dict | None,
                        timeframes: dict | None, lens_reviews: list | None) -> dict:
    """Explainable 0-100 entry-quality score. Advisory only; not a hard entry gate."""
    direction = str(direction or "").upper()
    ind = indicators or {}
    tf = complete_timeframes(ind, timeframes)
    sign = "BULLISH" if direction == "LONG" else "BEARISH"
    points = 0.0
    factors = []

    def add(name, value, reason):
        nonlocal points
        points += float(value)
        factors.append({"factor": name, "points": round(float(value), 1), "reason": reason})

    aligned = 0
    for frame in ("15m", "1h", "4h"):
        trend = str((tf.get(frame) or {}).get("trend") or "UNKNOWN").upper()
        if trend == sign:
            aligned += 1
            add(f"{frame}_trend", 7, f"{frame} kryptis {trend}")
        elif trend in ("BULLISH", "BEARISH"):
            add(f"{frame}_trend_conflict", -4, f"{frame} kryptis prieštarauja {direction}")

    # EMA structure: each complete alignment contributes 5 points.
    ema_aligned = 0
    for frame in ("15m", "1h", "4h"):
        ctx = (tf.get(frame) or {})
        close = _num(ctx.get("close"))
        ema20 = _num(ctx.get("ema20"))
        ema50 = _num(ctx.get("ema50"))
        ok = close is not None and ema20 is not None and ema50 is not None and (
            close > ema20 > ema50 if direction == "LONG" else close < ema20 < ema50
        )
        if ok:
            ema_aligned += 1
            add(f"{frame}_ema", 5, f"{frame} EMA20/50 suderintos")

    # MACD alignment
    macd_aligned = 0
    for frame in ("15m", "1h", "4h"):
        macd = _num((tf.get(frame) or {}).get("macd_hist"))
        ok = macd is not None and (macd > 0 if direction == "LONG" else macd < 0)
        if ok:
            macd_aligned += 1
            add(f"{frame}_macd", 4, f"{frame} MACD patvirtina {direction}")

    rsi = _num(ind.get("rsi"))
    if direction == "SHORT":
        if rsi is not None and 35 <= rsi <= 50:
            add("rsi_entry_zone", 14, f"SHORT RSI {rsi:.1f} patenka į pageidaujamą 35–50 zoną")
        elif rsi is not None and 30 <= rsi < 35:
            add("rsi_entry_zone", 5, f"SHORT RSI {rsi:.1f} žemiau pageidaujamos zonos; didesnė išsekimo rizika")
        elif rsi is not None and rsi < 30:
            add("rsi_entry_zone", -12, f"SHORT RSI {rsi:.1f} – perparduota zona, galimas pavėluotas įėjimas")
        elif rsi is not None and 50 < rsi <= 55:
            add("rsi_entry_zone", 5, f"SHORT RSI {rsi:.1f} dar priimtina, bet ne optimali zona")
        elif rsi is not None:
            add("rsi_entry_zone", -3, f"SHORT RSI {rsi:.1f} už pageidaujamos 35–50 zonos")
    else:
        if rsi is not None and 45 <= rsi <= 65:
            add("rsi_entry_zone", 14, f"LONG RSI {rsi:.1f} patenka į neutralią-momentum 45–65 zoną")
        elif rsi is not None and 35 <= rsi < 45:
            add("rsi_entry_zone", 5, f"LONG RSI {rsi:.1f} silpnesnė, bet dar stebima zona")
        elif rsi is not None and rsi > 72:
            add("rsi_entry_zone", -12, f"LONG RSI {rsi:.1f} – galimas pavėluotas/perpirktas įėjimas")
        elif rsi is not None:
            add("rsi_entry_zone", -3, f"LONG RSI {rsi:.1f} už pageidaujamos 45–65 zonos")

    adx = _num(ind.get("adx"))
    if adx is not None:
        if 20 <= adx <= 40:
            add("adx", 8, f"ADX {adx:.1f} rodo naudojamą, bet ne ekstremalų trendą")
        elif 14 <= adx < 20:
            add("adx", 3, f"ADX {adx:.1f} – silpnas trendas")
        elif adx > 40:
            add("adx", -4, f"ADX {adx:.1f} > 40 – vėlyvo / išsitempusio trendo rizikos įspėjimas; ne hard gate")
        else:
            add("adx", -6, f"ADX {adx:.1f} rodo silpną trendą")

    volume = _num(ind.get("volume_ratio"))
    if volume is not None:
        if volume >= 1.2:
            add("volume", 8, f"Volume {volume:.2f}x ≥ 1.2x")
        elif volume >= 0.8:
            add("volume", 4, f"Volume {volume:.2f}x ≥ 0.8x")
        else:
            add("volume", -4, f"Volume {volume:.2f}x per silpnas")

    price = _num(ind.get("close") or ind.get("price"))
    ema20 = _num(ind.get("ema20"))
    atr = _num(ind.get("atr"))
    if None not in (price, ema20, atr) and atr > 0:
        dist_atr = ((price - ema20) if direction == "LONG" else (ema20 - price)) / atr
        if 0 <= dist_atr <= 0.8:
            add("entry_distance", 8, f"Atstumas nuo EMA20 {dist_atr:.2f} ATR – tinkama įėjimo zona")
        elif 0 <= dist_atr <= 1.5:
            add("entry_distance", 5, f"Atstumas nuo EMA20 {dist_atr:.2f} ATR – dar nepertempta")
        elif dist_atr > 1.5:
            add("entry_distance", -8, f"Atstumas nuo EMA20 {dist_atr:.2f} ATR – pavėluoto įėjimo rizika")
        else:
            add("entry_distance", -2, f"Kaina dar nepalankioje EMA20 pusėje")

    reviews = [x for x in (lens_reviews or []) if str(x.get("direction") or "").upper() == direction]
    lens_passes = sum(1 for x in reviews if bool(x.get("passed")))
    lens_complete = len({str(x.get("lens_key")) for x in reviews}) >= 5
    add("lens_confirmations", lens_passes * 3, f"LENS {lens_passes}/5 PASS" + ("" if lens_complete else " (nepilnas paketas)"))
    if not lens_complete:
        add("lens_missing_penalty", -10, "LENS patvirtinimo paketas nepilnas")

    raw = max(0.0, min(100.0, points))
    regime = classify_market_regime(ind, tf)
    return {
        "score": round(raw, 1),
        "grade": "A" if raw >= 85 else "B" if raw >= 75 else "C" if raw >= 65 else "D",
        "direction": direction,
        "regime": regime,
        "rsi": rsi,
        "short_rsi_preferred_35_50": bool(direction == "SHORT" and rsi is not None and 35 <= rsi <= 50),
        "lens_passes": lens_passes,
        "lens_complete": lens_complete,
        "timeframe_alignment_count": aligned,
        "ema_alignment_count": ema_aligned,
        "macd_alignment_count": macd_aligned,
        "factors": factors,
        "mode": "ADVISORY_ONLY",
        "note": "Score is a diagnostic ranking, not a calibrated win probability and not a hard entry gate."
    }


def excursion_from_bar(direction: str, entry: float, initial_stop: float,
                       high: float, low: float, old_mfe_r: float = 0.0,
                       old_mae_r: float = 0.0, old_mfe_pct: float = 0.0,
                       old_mae_pct: float = 0.0) -> dict:
    """Return cumulative price-based MFE/MAE; values are positive magnitudes."""
    direction = str(direction or "LONG").upper()
    risk = abs(float(entry) - float(initial_stop))
    if risk <= 0 or entry <= 0:
        return {"mfe_r": old_mfe_r, "mae_r": old_mae_r,
                "mfe_pct": old_mfe_pct, "mae_pct": old_mae_pct}
    if direction == "LONG":
        favorable = max(0.0, float(high) - entry)
        adverse = max(0.0, entry - float(low))
    else:
        favorable = max(0.0, entry - float(low))
        adverse = max(0.0, float(high) - entry)
    return {
        "mfe_r": max(float(old_mfe_r or 0), favorable / risk),
        "mae_r": max(float(old_mae_r or 0), adverse / risk),
        "mfe_pct": max(float(old_mfe_pct or 0), favorable / entry * 100.0),
        "mae_pct": max(float(old_mae_pct or 0), adverse / entry * 100.0),
    }


def _profit_factor(values):
    wins = sum(x for x in values if x > 0)
    losses = -sum(x for x in values if x < 0)
    return wins / losses if losses > 0 else (None if wins <= 0 else "INF")


def chronological_walk_forward(trades: list[dict], folds: int = 5, min_total: int = 30) -> dict:
    """Rolling chronological OOS monitor over realized trades; never tunes parameters."""
    clean = [t for t in trades if t.get("entry_ts") and _num(t.get("pnl")) is not None]
    clean.sort(key=lambda t: str(t.get("entry_ts") or ""))
    if len(clean) < min_total:
        return {"status": "INSUFFICIENT_SAMPLE", "trades": len(clean),
                "minimum": min_total, "folds": [], "method": "chronological realized-trade OOS monitor",
                "note": "Not a strategy-parameter optimization. Need more fully recorded trades."}
    folds = max(3, min(10, int(folds)))
    chunk_size = int(math.ceil(len(clean) / folds))
    chunks = [clean[i:i + chunk_size] for i in range(0, len(clean), chunk_size)]
    results = []
    for i, chunk in enumerate(chunks, 1):
        pnl = [_num(t.get("pnl"), 0.0) or 0.0 for t in chunk]
        results.append({
            "fold": i, "from": chunk[0].get("entry_ts"), "to": chunk[-1].get("entry_ts"),
            "trades": len(chunk), "wins": sum(1 for x in pnl if x > 0),
            "win_rate_pct": round(sum(1 for x in pnl if x > 0) / len(pnl) * 100, 1) if pnl else None,
            "net_pnl": round(sum(pnl), 4), "profit_factor": _profit_factor(pnl),
            "avg_pnl": round(statistics.mean(pnl), 4) if pnl else None,
            "positive": bool(pnl and sum(pnl) > 0)
        })
    return {"status": "READY", "trades": len(clean), "minimum": min_total, "folds": results,
            "method": "chronological realized-trade OOS monitor",
            "note": "Chronological out-of-sample monitoring only; no parameter fitting. Genuine strategy walk-forward needs OHLC signal replay and frozen train/validation rules."}


def _regime_from_trade(trade):
    regime = trade.get("entry_regime")
    if regime:
        return str(regime)
    try:
        payload = json.loads(trade.get("entry_analysis_json") or "{}")
        return str(payload.get("regime") or payload.get("entry_regime") or "UNKNOWN")
    except Exception:
        return "UNKNOWN"


def build_dashboard_report(con: sqlite3.Connection) -> dict:
    """Compact audit metrics for dashboard / API; missing legacy values remain null."""
    trade_cols = {r[1] for r in con.execute("PRAGMA table_info(trades)")}
    state_cols = {r[1] for r in con.execute("PRAGMA table_info(state)")}
    trades = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY entry_ts,id").fetchall()]
    state_rows = [dict(r) for r in con.execute("SELECT * FROM state WHERE qty>0").fetchall()]
    closed = [t for t in trades if _num(t.get("pnl")) is not None]
    pnl_values = [_num(t.get("pnl"), 0.0) or 0.0 for t in closed]
    regimes = defaultdict(list)
    rsi_groups = defaultdict(list)
    quality_groups = defaultdict(list)
    adx_groups = defaultdict(list)
    adx_source_counts = Counter()
    excursion_rows = []
    rsi_source_counts = Counter()
    for t in closed:
        regime = _regime_from_trade(t)
        regimes[regime].append(float(t.get("pnl") or 0))
        score = _num(t.get("entry_quality_score"))
        if score is not None:
            band = "A (85–100)" if score >= 85 else "B (75–84)" if score >= 75 else "C (65–74)" if score >= 65 else "D (<65)"
            quality_groups[band].append(float(t.get("pnl") or 0))
        direction_label = str(t.get("direction") or "").upper()
        entry_adx = None
        adx_source = "entry_analysis_json"
        try:
            audit_payload = json.loads(t.get("entry_analysis_json") or "{}")
            entry_adx = _num((audit_payload.get("indicators") or {}).get("adx"))
        except Exception:
            entry_adx = None
        if entry_adx is None and t.get("entry_ts") and direction_label in ("LONG", "SHORT"):
            try:
                expected_action_for_adx = "BUY" if direction_label == "LONG" else "SELL"
                adx_snap = con.execute(
                    "SELECT ts,adx,action FROM market_snapshots WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                    (str(t.get("symbol") or "").upper(), str(t.get("entry_ts")))
                ).fetchone()
                if adx_snap and str(adx_snap["action"] or "").upper() == expected_action_for_adx:
                    adx_age = (datetime.fromisoformat(str(t["entry_ts"]).replace("Z", "+00:00")) -
                               datetime.fromisoformat(str(adx_snap["ts"]).replace("Z", "+00:00"))).total_seconds()
                    candidate_adx = _num(adx_snap["adx"])
                    if 0 <= adx_age <= 15 * 60 and candidate_adx is not None:
                        entry_adx = candidate_adx
                        adx_source = "pre_entry_market_snapshot_proxy"
            except Exception:
                entry_adx = None
        if entry_adx is not None and direction_label in ("LONG", "SHORT"):
            adx_source_counts[adx_source] += 1
            adx_band = "<14" if entry_adx < 14 else "14–20" if entry_adx < 20 else "20–30" if entry_adx < 30 else "30–40" if entry_adx <= 40 else ">40"
            adx_groups[f"{direction_label} · {adx_band}"].append(float(t.get("pnl") or 0))
        elif direction_label in ("LONG", "SHORT"):
            adx_source_counts["missing"] += 1
        if direction_label == "SHORT":
            rsi = _num(t.get("entry_rsi"))
            rsi_source = "trade_entry_record"
            if rsi is None:
                try:
                    p = json.loads(t.get("entry_analysis_json") or "{}")
                    rsi = _num((p.get("indicators") or {}).get("rsi"))
                    if rsi is not None:
                        rsi_source = "entry_analysis_json"
                except Exception:
                    rsi = None
            # Legacy rows often predate entry provenance but have a nearby
            # pre-entry market snapshot. Use only a direction-matching snapshot
            # no more than 15 minutes before entry; label it as a proxy.
            if rsi is None and t.get("entry_ts"):
                try:
                    expected_action = "SELL"
                    snap = con.execute(
                        "SELECT ts,rsi,action FROM market_snapshots WHERE symbol=? AND ts<=? "
                        "ORDER BY ts DESC LIMIT 1",
                        (str(t.get("symbol") or "").upper(), str(t.get("entry_ts")))
                    ).fetchone()
                    if snap and str(snap["action"] or "").upper() == expected_action:
                        age = (datetime.fromisoformat(str(t["entry_ts"]).replace("Z", "+00:00")) -
                               datetime.fromisoformat(str(snap["ts"]).replace("Z", "+00:00"))).total_seconds()
                        candidate_rsi = _num(snap["rsi"])
                        if 0 <= age <= 15 * 60 and candidate_rsi is not None:
                            rsi = candidate_rsi
                            rsi_source = "pre_entry_market_snapshot_proxy"
                except Exception:
                    rsi = None
            if rsi is not None:
                rsi_source_counts[rsi_source] += 1
                band = "<35" if rsi < 35 else "35–50" if rsi <= 50 else ">50"
                rsi_groups[band].append(float(t.get("pnl") or 0))
            else:
                rsi_source_counts["missing"] += 1
        if _num(t.get("mfe_r")) is not None and _num(t.get("mae_r")) is not None and (float(t.get("mfe_r") or 0) > 0 or float(t.get("mae_r") or 0) > 0):
            excursion_rows.append(t)

    def group(items):
        vals = list(items)
        return {"trades": len(vals), "wins": sum(1 for x in vals if x > 0),
                "win_rate_pct": round(sum(1 for x in vals if x > 0) / len(vals) * 100, 1) if vals else None,
                "net_pnl": round(sum(vals), 4),
                "profit_factor": _profit_factor(vals),
                "avg_pnl": round(statistics.mean(vals), 4) if vals else None}

    regime_rows = [{"regime": k, **group(v)} for k, v in sorted(regimes.items())]
    quality_rows = [{"quality": k, **group(v)} for k, v in sorted(quality_groups.items())]
    rsi_rows = [{"rsi_band": k, **group(v)} for k, v in sorted(rsi_groups.items())]
    adx_rows = [{"adx_band": k, **group(v)} for k, v in sorted(adx_groups.items())]
    open_risk = 0.0
    open_notional = 0.0
    open_direction = Counter()
    open_missing_stop_symbols = []
    for p in state_rows:
        qty = abs(_num(p.get("qty"), 0.0) or 0.0)
        entry = _num(p.get("entry"), 0.0) or 0.0
        stop = _num(p.get("stop"))
        if stop is None or stop <= 0:
            open_missing_stop_symbols.append(str(p.get("symbol") or "?"))
        else:
            open_risk += qty * abs(entry - stop)
        open_notional += qty * entry
        open_direction[str(p.get("direction") or "LONG").upper()] += qty * entry
    cash = 0.0
    start = None
    try:
        row = con.execute("SELECT cash,starting_capital FROM portfolio WHERE id=1").fetchone()
        if row:
            cash = _num(row["cash"], 0.0) or 0.0
            start = _num(row["starting_capital"])
    except Exception:
        pass
    # Use current marked equity where the latest stored market close exists.
    # Fall back to reserved margin + free cash without inventing a market price.
    reserved_margin = 0.0
    unrealized = 0.0
    for p in state_rows:
        qty = abs(_num(p.get("qty"), 0.0) or 0.0)
        entry = _num(p.get("entry"), 0.0) or 0.0
        margin = _num(p.get("margin"), 0.0) or 0.0
        reserved_margin += margin
        try:
            last = con.execute("SELECT close FROM market_candles WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",
                               (str(p.get("symbol") or "").upper(),)).fetchone()
        except Exception:
            last = None
        mark = _num(last[0]) if last else entry
        direction_sign = 1.0 if str(p.get("direction") or "LONG").upper() == "LONG" else -1.0
        if mark is not None and entry > 0:
            unrealized += direction_sign * qty * (mark-entry)
    equity_ref = max(0.0, cash + reserved_margin + unrealized)
    risk_pct = open_risk / equity_ref * 100.0 if equity_ref else None
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for value in pnl_values:
        cumulative += value
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    bars = 0
    try:
        bars = int(con.execute("SELECT COUNT(*) FROM trade_ohlc_bars").fetchone()[0])
    except Exception:
        bars = 0
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "closed_trades": len(closed), "closed_pnl": round(sum(pnl_values), 4),
        "max_drawdown_usdt_closed_trade_sequence": round(max_drawdown, 4),
        "win_rate_pct": round(sum(1 for x in pnl_values if x > 0) / len(pnl_values) * 100, 1) if pnl_values else None,
        "profit_factor": _profit_factor(pnl_values),
        "mfe_mae_ohlc_trades": len(excursion_rows), "mfe_mae_missing_trades": max(0, len(closed)-len(excursion_rows)),
        "avg_mfe_r": round(statistics.mean([float(t.get("mfe_r") or 0) for t in excursion_rows]), 3) if excursion_rows else None,
        "avg_mae_r": round(statistics.mean([float(t.get("mae_r") or 0) for t in excursion_rows]), 3) if excursion_rows else None,
        "entry_quality": quality_rows, "market_regimes": regime_rows, "short_rsi_entry_bands": rsi_rows,
        "entry_adx_bands": adx_rows, "entry_adx_source_counts": dict(adx_source_counts),
        "short_rsi_source_counts": dict(rsi_source_counts),
        "open_positions": len(state_rows), "open_risk_usdt": round(open_risk, 4) if not open_missing_stop_symbols else None,
        "open_risk_pct_reference_equity": round(risk_pct, 3) if risk_pct is not None and not open_missing_stop_symbols else None,
        "open_positions_missing_stop": open_missing_stop_symbols,
        "open_notional_usdt": round(open_notional, 4),
        "long_notional_usdt": round(open_direction["LONG"], 4),
        "short_notional_usdt": round(open_direction["SHORT"], 4),
        "ohlc_bars_stored": bars,
        "tp_sl_replay_status": "OHLC_READY" if bars > 0 else "WAITING_FOR_OHLC_CAPTURE",
        "walk_forward": chronological_walk_forward(closed),
        "local_agents": [
            {"name": "Entry Quality Agent", "mode": "LOCAL_RULES", "status": "ACTIVE"},
            {"name": "Market Regime Agent", "mode": "LOCAL_RULES", "status": "ACTIVE"},
            {"name": "Confirmation Agent (LENS)", "mode": "LOCAL_RULES", "status": "ACTIVE"},
            {"name": "Portfolio Risk Agent", "mode": "LOCAL_RULES", "status": "ACTIVE"},
            {"name": "Exit Review Agent", "mode": "LOCAL_RULES", "status": "ACTIVE"},
            {"name": "Coordinator", "mode": "LOCAL_RULES", "status": "ACTIVE"}
        ],
        "methodology": {
            "mae_mfe": "OHLC-based for trades captured after the update; legacy trades remain unavailable unless candle history exists.",
            "entry_quality": "Explainable diagnostic score, not calibrated win probability; advisory-only until validated.",
            "regime": "Entry regime stored with each new trade; legacy trades may be UNKNOWN.",
            "tp_sl_replay": "Conservative OHLC replay should assume stop-first when both stop and TP touch in one candle.",
            "walk_forward": "Sequential realized-trade OOS monitor only; not parameter fitting."
        }
    }


def portfolio_risk_gate(con: sqlite3.Connection, symbol: str, direction: str,
                        proposed_qty: float, entry: float, stop: float,
                        equity: float, max_risk_pct: float = 5.0) -> tuple[bool, str, dict]:
    """Fail closed only on the configured portfolio stop-risk budget; correlation adds a surcharge."""
    symbol = str(symbol or "").upper()
    direction = str(direction or "LONG").upper()
    equity = max(0.0, float(equity or 0.0))
    if equity <= 0:
        return False, "Portfolio risk unavailable: equity <= 0", {"risk_pct": None}
    if direction not in ("LONG", "SHORT") or float(proposed_qty or 0) <= 0 or float(entry or 0) <= 0 or float(stop or 0) <= 0:
        return False, "Portfolio risk inputs invalid: direction/qty/entry/stop", {"risk_pct": None}
    rows = [dict(r) for r in con.execute(
        "SELECT symbol,direction,qty,entry,stop FROM state WHERE qty>0 AND symbol<>?",
        (symbol,)
    ).fetchall()]
    incomplete = [str(r.get("symbol") or "?") for r in rows
                  if _num(r.get("qty"), 0.0) is None or _num(r.get("entry")) is None
                  or _num(r.get("stop")) is None or _num(r.get("stop")) <= 0]
    if incomplete:
        return False, "Portfolio risk unavailable: open positions missing a valid stop (" + ", ".join(incomplete[:8]) + ")", {
            "risk_pct": None, "missing_stop_symbols": incomplete
        }
    current_risk = sum(abs(float(r["qty"] or 0)) * abs(float(r["entry"] or 0) - float(r["stop"])) for r in rows)
    candidate_risk = abs(float(proposed_qty)) * abs(float(entry) - float(stop))
    correlation = None
    corr_partner = None
    # Compare overlapping 15m close returns for the candidate and currently open symbols.
    try:
        syms = [symbol] + [str(r["symbol"]).upper() for r in rows if str(r["direction"] or "").upper() == direction]
        data = {}
        for s in syms:
            vals = con.execute(
                "SELECT candle_ts,close FROM market_candles WHERE symbol=? ORDER BY candle_ts DESC LIMIT 80",
                (s,)
            ).fetchall()
            data[s] = {str(x["candle_ts"]): float(x["close"]) for x in vals if x["close"] is not None}
        candidate = data.get(symbol, {})
        for other in syms[1:]:
            a = data.get(other, {})
            common = sorted(set(candidate) & set(a))
            if len(common) < 21:
                continue
            ra = [(candidate[b] / candidate[a0] - 1.0) for a0, b in zip(common[:-1], common[1:]) if candidate[a0] > 0]
            rb = [(a[b] / a[a0] - 1.0) for a0, b in zip(common[:-1], common[1:]) if a[a0] > 0]
            n = min(len(ra), len(rb))
            if n < 20:
                continue
            ma, mb = statistics.mean(ra[:n]), statistics.mean(rb[:n])
            va = sum((x-ma)**2 for x in ra[:n]); vb = sum((x-mb)**2 for x in rb[:n])
            if va <= 0 or vb <= 0:
                continue
            corr = sum((x-ma)*(y-mb) for x,y in zip(ra[:n],rb[:n])) / math.sqrt(va*vb)
            if correlation is None or corr > correlation:
                correlation, corr_partner = corr, other
    except Exception:
        correlation, corr_partner = None, None
    surcharge = candidate_risk * max(0.0, (float(correlation or 0.0) - 0.70) / 0.30) * 0.50 if correlation is not None else 0.0
    total_weighted = current_risk + candidate_risk + surcharge
    risk_pct = total_weighted / equity * 100.0
    detail = {
        "current_stop_risk_usdt": round(current_risk, 4),
        "candidate_stop_risk_usdt": round(candidate_risk, 4),
        "correlation_surcharge_usdt": round(surcharge, 4),
        "correlation": round(correlation, 4) if correlation is not None else None,
        "correlated_symbol": corr_partner,
        "total_weighted_risk_usdt": round(total_weighted, 4),
        "risk_pct_equity": round(risk_pct, 3),
        "max_risk_pct": float(max_risk_pct)
    }
    if risk_pct > max_risk_pct:
        return False, f"Portfolio risk limit: projected stop risk {risk_pct:.2f}% > {max_risk_pct:.2f}% equity", detail
    return True, f"Portfolio risk OK: {risk_pct:.2f}% / {max_risk_pct:.2f}% equity", detail


def persist_market_candles(con: sqlite3.Connection, symbol: str, raw_frame,
                           keep_per_symbol: int = 400) -> int:
    """Store real closed 15m OHLC for audit/replay/correlation; timestamp is candle close time."""
    if raw_frame is None or len(raw_frame) == 0:
        return 0
    rows = []
    tail = raw_frame.tail(max(20, int(keep_per_symbol)))
    for _, r in tail.iterrows():
        try:
            # Use candle CLOSE time, not open time, so bars can be ordered safely
            # relative to the actual position entry timestamp.
            close_ms = int(getattr(r, "close_time", r.open_time))
            ts = datetime.fromtimestamp(close_ms / 1000.0, tz=timezone.utc).isoformat()
            rows.append((str(symbol).upper(), ts, float(r.open), float(r.high),
                         float(r.low), float(r.close), float(getattr(r, "volume", 0) or 0)))
        except Exception:
            continue
    if not rows:
        return 0
    con.executemany(
        "INSERT OR IGNORE INTO market_candles(symbol,candle_ts,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?)",
        rows
    )
    con.execute(
        """DELETE FROM market_candles WHERE symbol=? AND candle_ts NOT IN
           (SELECT candle_ts FROM market_candles WHERE symbol=? ORDER BY candle_ts DESC LIMIT ?)""",
        (str(symbol).upper(), str(symbol).upper(), max(20, int(keep_per_symbol)))
    )
    return len(rows)


def update_live_excursions(con: sqlite3.Connection, symbol: str, candle_ts: str | None,
                           high: float, low: float, close: float | None = None) -> bool:
    row = con.execute("SELECT qty,entry,initial_stop,direction,mfe_r,mae_r,mfe_pct,mae_pct FROM state WHERE symbol=? AND qty>0",
                      (str(symbol).upper(),)).fetchone()
    if not row:
        return False
    entry = _num(row["entry"]); initial = _num(row["initial_stop"])
    if entry is None or initial is None:
        return False
    result = excursion_from_bar(row["direction"], entry, initial, float(high), float(low),
                                row["mfe_r"] or 0, row["mae_r"] or 0,
                                row["mfe_pct"] or 0, row["mae_pct"] or 0)
    con.execute("""UPDATE state SET mfe_r=?,mae_r=?,mfe_pct=?,mae_pct=? WHERE symbol=?""",
                (result["mfe_r"], result["mae_r"], result["mfe_pct"], result["mae_pct"], str(symbol).upper()))
    if candle_ts:
        con.execute(
            "INSERT OR IGNORE INTO trade_ohlc_bars(symbol,candle_ts,open,high,low,close) "
            "SELECT symbol,candle_ts,open,high,low,close FROM market_candles WHERE symbol=? AND candle_ts=?",
            (str(symbol).upper(), str(candle_ts))
        )
    return True


def main():
    parser = argparse.ArgumentParser(description="AutoTrading deterministic trade intelligence report")
    parser.add_argument("--db", required=True, help="Main PAPER SQLite database")
    parser.add_argument("--out", default="trade_intelligence_report.json")
    args = parser.parse_args()
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    report = build_dashboard_report(con)
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    con.close()


if __name__ == "__main__":
    main()


def run_local_specialist_agents(direction: str, indicators: dict | None,
                                timeframes: dict | None, lens_reviews: list | None) -> dict:
    """Run independent deterministic specialists and aggregate their diagnostics locally.

    These are rule-based software components, not LLM agents and do not call any API.
    """
    direction = str(direction or "").upper()
    ind = indicators or {}
    tf = complete_timeframes(ind, timeframes)
    quality = score_entry_quality(direction, ind, tf, lens_reviews)
    regime = classify_market_regime(ind, tf)
    reviews = [x for x in (lens_reviews or []) if str(x.get("direction") or "").upper() == direction]
    lens_count = sum(1 for x in reviews if bool(x.get("passed")))
    lens_keys = {str(x.get("lens_key") or "") for x in reviews}
    lens_complete = len(lens_keys) >= 5
    trend = str((tf.get("1h") or {}).get("trend") or "UNKNOWN").upper()
    macro = str((tf.get("4h") or {}).get("trend") or "UNKNOWN").upper()
    expected = "BULLISH" if direction == "LONG" else "BEARISH"
    timeframe_agent = {"status": "PASS" if trend == macro == expected else "REVIEW",
                       "1h": trend, "4h": macro, "direction": direction}
    confirmation_agent = {"status": "PASS" if lens_complete and lens_count >= 2 else "REVIEW",
                          "passed": lens_count, "total": 5, "complete": lens_complete}
    regime_agent = {"status": "BLOCK" if regime in ("SIDEWAYS", "HIGH_VOLATILITY", "MIXED_TREND") else "REVIEW",
                    "regime": regime}
    quality_agent = {"status": "REVIEW", "score": quality["score"], "grade": quality["grade"],
                     "note": quality["note"]}
    agents = {
        "Entry Quality": quality_agent,
        "Timeframe Alignment": timeframe_agent,
        "LENS Confirmation": confirmation_agent,
        "Market Regime": regime_agent,
        "Portfolio Risk": {"status": "PENDING_EXECUTION_CHECK"},
        "Exit Management": {"status": "ACTIVE_FOR_OPEN_POSITIONS_ONLY"},
    }
    # This coordinator is explanatory. The main entry_gate and execution controls remain authoritative.
    return {"mode": "LOCAL_RULES_NO_API", "direction": direction, "quality": quality,
            "regime": regime, "lens_passes": lens_count, "lens_complete": lens_complete,
            "agents": agents, "coordinator": {"status": "REVIEW_REQUIRED",
                "note": "Final permission is determined only by deterministic entry_gate and execution risk checks."}}
