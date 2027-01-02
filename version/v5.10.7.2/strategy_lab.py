#!/usr/bin/env python3
"""AutoTrading PAPER Strategy Lab v1.3 - read-only strategy research.

Uses market_snapshots only (SQLite read-only). No bot, config, positions or DB writes.
Snapshot-based forward test, not candle-accurate OHLC backtest.
"""
from __future__ import annotations
import argparse, csv, math, re, sqlite3, statistics, sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

TREND_RE = re.compile(r"\b(1h|4h)\s*=\s*(BULLISH|BEARISH|MIXED|MISSING)\b", re.I)
STRATEGIES = [
    "CURRENT_GATE",
    "CURRENT_GATE_NO_CHASE",
    "SHORT_CONTINUATION_BASE",
    "SHORT_CONTINUATION_30_12",
    "SHORT_CONTINUATION_35_12",
    "SHORT_MIXED_CONTINUATION",
    "SHORT_OVERSOLD_BREAKDOWN",
    "SHORT_OVERSOLD_BREAKDOWN_EXTENDED",
    "LONG_FILTER_B_VOLUME_12",
    "LONG_FILTER_C_ADX_30",
    "LONG_FILTER_E_VOLUME_ADX",
    "LONG_FILTER_H_ALL_THREE",
    "LONG_NO_CHASE_VOLUME_12",
    "LENS_TREND_ALIGNMENT",
    "LENS_MOMENTUM_VOLUME",
    "LENS_PULLBACK_ENTRY",
    "LENS_BREAKOUT_CONFIRMATION",
    "LENS_EXHAUSTION_GUARD",
    "LONG_CONFIRMATION",
    "LONG_MIXED_BREAKOUT_SIMPLE",
    "LONG_MIXED_BREAKOUT_RETEST",
]


def parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fnum(value: Any) -> Optional[float]:
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def parse_trends(text: str) -> Tuple[str, str]:
    found = {m.group(1).lower(): m.group(2).upper() for m in TREND_RE.finditer(text or "")}
    return found.get("1h", "UNKNOWN"), found.get("4h", "UNKNOWN")


def load_db(db_path: Path):
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(market_snapshots)")}
        required = {"ts", "symbol", "price", "ema20", "ema50", "rsi", "adx", "macd_hist", "atr", "volume_ratio", "support_20", "resistance_20", "action", "confidence", "gate_passed", "gate_reason", "rationale"}
        missing = sorted(required - cols)
        if missing:
            raise RuntimeError("market_snapshots trūksta stulpelių: " + ", ".join(missing))
        raw = [dict(r) for r in conn.execute("SELECT * FROM market_snapshots WHERE ts IS NOT NULL AND symbol IS NOT NULL AND price IS NOT NULL ORDER BY ts, symbol")]
    finally:
        conn.close()
    by_symbol: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in raw:
        r["_dt"] = parse_ts(r["ts"])
        r["_trend1h"], r["_trend4h"] = parse_trends(r.get("rationale") or "")
        action = str(r.get("action") or "").upper()
        r["_direction"] = "LONG" if action == "BUY" else "SHORT" if action == "SELL" else ""
        px, e20, atr = fnum(r.get("price")), fnum(r.get("ema20")), fnum(r.get("atr"))
        r["_dist_signed"] = (px - e20) / atr if px is not None and e20 is not None and atr is not None and atr > 0 else None
        by_symbol[r["symbol"]].append(r)
    # Add deterministic previous-snapshot references for each symbol (avoids repeated full scans).
    for seq in by_symbol.values():
        for i, r in enumerate(seq):
            r["_seq"] = seq
            r["_seq_index"] = i
    return raw, by_symbol


def retest_confirmed(row: Dict[str, Any], lookback_min: int = 90, near_atr: float = 0.25, reclaim_atr: float = 0.10) -> bool:
    """Approximate breakout -> pullback/retest near resistance -> reclaim, using snapshots only."""
    px = fnum(row.get("price")); resistance = fnum(row.get("resistance_20")); atr = fnum(row.get("atr"))
    if px is None or resistance is None or atr is None or atr <= 0:
        return False
    if px < resistance + reclaim_atr * atr:
        return False
    seq = row.get("_seq", [])
    idx = row.get("_seq_index", 0)
    cut = row["_dt"] - timedelta(minutes=lookback_min)
    hist = [x for x in seq[:idx] if x["_dt"] >= cut and fnum(x.get("price")) is not None]
    # Need a prior close/sample above the level, then a later visit to the retest band.
    broke_indices = [i for i, x in enumerate(hist) if fnum(x.get("price")) >= resistance + 0.05 * atr]
    if not broke_indices:
        return False
    first_break = broke_indices[0]
    for x in hist[first_break + 1:]:
        old_px = fnum(x.get("price"))
        if old_px is not None and abs(old_px - resistance) <= near_atr * atr:
            return True
    return False


def strategy_flags(row: Dict[str, Any]) -> Dict[str, bool]:
    direction = row.get("_direction")
    px = fnum(row.get("price")); e20 = fnum(row.get("ema20")); e50 = fnum(row.get("ema50"))
    rsi = fnum(row.get("rsi")); adx = fnum(row.get("adx")); vol = fnum(row.get("volume_ratio")); atr = fnum(row.get("atr")); macd = fnum(row.get("macd_hist"))
    support = fnum(row.get("support_20")); resistance = fnum(row.get("resistance_20"))
    t1, t4 = row.get("_trend1h", "UNKNOWN"), row.get("_trend4h", "UNKNOWN")
    flags = {s: False for s in STRATEGIES}
    flags["CURRENT_GATE"] = bool(direction in ("LONG", "SHORT") and int(row.get("gate_passed") or 0) == 1)
    if px is None or e20 is None or e50 is None or atr is None or atr <= 0 or rsi is None or adx is None or vol is None:
        return flags
    dist_long = (px - e20) / atr
    dist_short = (e20 - px) / atr
    ema_bull = px > e20 and e20 > e50
    ema_bear = px < e20 and e20 < e50

    if direction == "SHORT":
        flags["CURRENT_GATE_NO_CHASE"] = bool(flags["CURRENT_GATE"] and 0 <= dist_short <= 1.5 and rsi >= 20)
        # Original / relaxed comparison branch.
        flags["SHORT_CONTINUATION_BASE"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 28 and vol >= 1.0
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short <= 1.5
        )
        # User-requested main branch: strengthen ADX and relative volume.
        flags["SHORT_CONTINUATION_30_12"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 30 and vol >= 1.2
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short <= 1.5
        )
        flags["SHORT_CONTINUATION_35_12"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and ema_bear and 25 <= rsi <= 70 and 0 <= dist_short <= 1.5
        )
        support_break = support is not None and px <= support - 0.10 * atr
        flags["SHORT_MIXED_CONTINUATION"] = bool(
            t1 == "BEARISH" and t4 == "MIXED" and adx >= 30 and vol >= 1.5
            and ema_bear and 25 <= rsi <= 60 and 0 <= dist_short <= 1.5 and support_break
        )
        # Explicit RSI<25 exception: only on aligned high-strength breakdown.
        flags["SHORT_OVERSOLD_BREAKDOWN"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and rsi < 25 and macd is not None and macd < 0 and support_break
            and ema_bear and 0 <= dist_short <= 1.5
        )
        # Research-only extended variant: permits continuation up to 4 ATR below
        # EMA20 after a confirmed support breakdown. This explicitly tests the
        # trade-off between missing a strong second leg and chasing exhaustion.
        flags["SHORT_OVERSOLD_BREAKDOWN_EXTENDED"] = bool(
            t1 == "BEARISH" and t4 == "BEARISH" and adx >= 35 and vol >= 1.2
            and rsi < 25 and macd is not None and macd < 0 and support_break
            and ema_bear and 0 <= dist_short <= 4.0
        )
    elif direction == "LONG":
        flags["CURRENT_GATE_NO_CHASE"] = bool(flags["CURRENT_GATE"] and 0 <= dist_long <= 1.5 and rsi <= 75)
        # Historical LONG filter study requested by the user:
        # B=Volume >=1.2x; C=ADX >=30; E=B+C; H=A+B+C.
        # A is provisionally reconstructed as price above EMA20 and <=2.5% distance.
        if flags["CURRENT_GATE"]:
            ema20_distance_pct = abs(px - e20) / px * 100.0 if px > 0 else math.inf
            flags["LONG_FILTER_B_VOLUME_12"] = bool(vol >= 1.2)
            flags["LONG_FILTER_C_ADX_30"] = bool(adx >= 30)
            flags["LONG_FILTER_E_VOLUME_ADX"] = bool(vol >= 1.2 and adx >= 30)
            flags["LONG_FILTER_H_ALL_THREE"] = bool(
                vol >= 1.2 and adx >= 30 and px > e20 and ema20_distance_pct <= 2.5
            )
            # Combined quality branch: valid LONG gate + no-chase + relative-volume confirmation.
            flags["LONG_NO_CHASE_VOLUME_12"] = bool(
                0 <= dist_long <= 1.5 and rsi <= 75 and vol >= 1.2
            )
        flags["LONG_CONFIRMATION"] = bool(
            t1 == "BULLISH" and t4 == "BULLISH" and adx >= 22 and vol >= 1.2
            and 45 <= rsi <= 72 and ema_bull and 0 <= dist_long <= 1.5
        )
        # 4h MIXED is not enough by itself: compare simple breakout to actual
        # snapshot-based breakout/retest/reclaim confirmation.
        breakout = resistance is not None and px >= resistance + 0.10 * atr
        common_mixed = bool(
            t1 == "BULLISH" and t4 == "MIXED" and adx >= 22 and vol >= 1.2
            and 50 <= rsi <= 72 and ema_bull and 0 <= dist_long <= 1.5 and breakout
        )
        flags["LONG_MIXED_BREAKOUT_SIMPLE"] = common_mixed
        flags["LONG_MIXED_BREAKOUT_RETEST"] = bool(common_mixed and retest_confirmed(row))

    # Historical signal-quality lenses: re-score the same recorded BUY/SELL candidates.
    # This is intentionally a candidate-pool comparison; Forward PAPER lenses also
    # evaluate both directional hypotheses on every newly scanned 15m candle.
    if direction in ("LONG", "SHORT"):
        is_long = direction == "LONG"
        t1_ok = t1 == ("BULLISH" if is_long else "BEARISH")
        t4_ok = t4 == ("BULLISH" if is_long else "BEARISH")
        ema_ok = ema_bull if is_long else ema_bear
        macd_ok = (macd is not None and macd > 0) if is_long else (macd is not None and macd < 0)
        dist = dist_long if is_long else dist_short
        rsi_ok = (45 <= rsi <= 70) if is_long else (30 <= rsi <= 55)
        structure_break = (
            resistance is not None and px >= resistance + 0.10 * atr
        ) if is_long else (
            support is not None and px <= support - 0.10 * atr
        )
        body_atr = fnum(row.get("candle_body_atr"))
        if body_atr is None:
            op = fnum(row.get("open"))
            body_atr = abs(px-op)/atr if op is not None else 0.0
        trend_ok = t1_ok and t4_ok
        flags["LENS_TREND_ALIGNMENT"] = bool(
            trend_ok and ema_ok and macd_ok and adx >= 22 and rsi_ok
        )
        flags["LENS_MOMENTUM_VOLUME"] = bool(
            trend_ok and ema_ok and macd_ok and adx >= 30 and vol >= 1.2 and rsi_ok
        )
        flags["LENS_PULLBACK_ENTRY"] = bool(
            trend_ok and ema_ok and macd_ok and adx >= 20 and vol >= 0.8
            and 0 <= dist <= 0.8 and rsi_ok
        )
        flags["LENS_BREAKOUT_CONFIRMATION"] = bool(
            t1_ok and (t4_ok or t4 == "MIXED") and ema_ok and macd_ok
            and adx >= 22 and vol >= 1.2 and structure_break
        )
        flags["LENS_EXHAUSTION_GUARD"] = bool(
            trend_ok and ema_ok and macd_ok and adx >= 20 and vol >= 0.8
            and 0 <= dist <= 1.5 and rsi_ok and body_atr <= 1.5
        )
    return flags


def future_rows(row: Dict[str, Any], horizon: timedelta) -> List[Dict[str, Any]]:
    seq = row.get("_seq", [])
    idx = row.get("_seq_index", 0)
    end_dt = row["_dt"] + horizon
    return [x for x in seq[idx + 1:] if x["_dt"] <= end_dt and fnum(x.get("price")) is not None]


def outcome_result(outcome: str, roi: Optional[float], exit_px: Optional[float], exit_dt: Optional[datetime], mfe: Optional[float], mae: Optional[float], stop_pct: Optional[float], tp_activated: Optional[bool] = None):
    return {
        "outcome": outcome, "net_roi_pct": roi, "exit_price": exit_px,
        "hold_min": None if exit_dt is None else exit_dt,
        "mfe_price_pct_to_exit": mfe, "mae_price_pct_to_exit": mae,
        "stop_distance_pct": stop_pct, "tp_activated": tp_activated,
    }


def simulate_fixed(row: Dict[str, Any], future: Sequence[Dict[str, Any]], target_roi: float, args) -> Dict[str, Any]:
    entry = fnum(row.get("price")); atr = fnum(row.get("atr")); direction = row.get("_direction")
    if entry is None or atr is None or entry <= 0 or atr <= 0 or not future:
        return {"outcome": "NO_FOLLOWUP", "net_roi_pct": None, "exit_price": None, "hold_min": None, "mfe_price_pct_to_exit": None, "mae_price_pct_to_exit": None, "stop_distance_pct": None, "tp_activated": None}
    sign = 1.0 if direction == "LONG" else -1.0
    stop_move = args.stop_atr * atr / entry
    stop_pct = stop_move * 100
    if stop_pct > args.max_stop_price_pct:
        return {"outcome": "WIDE_STOP", "net_roi_pct": None, "exit_price": None, "hold_min": None, "mfe_price_pct_to_exit": None, "mae_price_pct_to_exit": None, "stop_distance_pct": stop_pct, "tp_activated": None}
    stop_px = entry * (1 - sign * stop_move)
    target_move = target_roi / (args.leverage * 100.0)
    target_px = entry * (1 + sign * target_move)
    path = []
    exit_px = fnum(future[-1].get("price")); exit_dt = future[-1]["_dt"]; outcome = "TIMEOUT"
    for item in future:
        px = fnum(item.get("price"))
        if px is None:
            continue
        move = sign * (px / entry - 1.0)
        path.append(move)
        stop_hit = px <= stop_px if sign > 0 else px >= stop_px
        target_hit = px >= target_px if sign > 0 else px <= target_px
        if stop_hit:
            exit_px, exit_dt, outcome = stop_px, item["_dt"], "STOP"
            break
        if target_hit:
            exit_px, exit_dt, outcome = target_px, item["_dt"], "TARGET"
            break
    else:
        pass
    if outcome == "TIMEOUT" and future[-1]["_dt"] < row["_dt"] + timedelta(hours=args.horizon_hours):
        return {"outcome": "CENSORED", "net_roi_pct": None, "exit_price": exit_px, "hold_min": (exit_dt-row["_dt"]).total_seconds()/60, "mfe_price_pct_to_exit": max(0, max(path, default=0))*100, "mae_price_pct_to_exit": max(0, -min(path, default=0))*100, "stop_distance_pct": stop_pct, "tp_activated": None}
    price_roi = sign * (exit_px / entry - 1.0) * 100
    fee_roi = 2 * args.fee_per_side * args.leverage * 100
    return {"outcome": outcome, "net_roi_pct": price_roi * args.leverage - fee_roi, "exit_price": exit_px,
            "hold_min": (exit_dt-row["_dt"]).total_seconds()/60, "mfe_price_pct_to_exit": max(0, max(path, default=0))*100,
            "mae_price_pct_to_exit": max(0, -min(path, default=0))*100, "stop_distance_pct": stop_pct, "tp_activated": None}


def simulate_be_trailing(row: Dict[str, Any], future: Sequence[Dict[str, Any]], args) -> Dict[str, Any]:
    """Initial 1.8 ATR stop; at +2R move stop to fee-adjusted BE; thereafter 1.5 ATR trail."""
    entry = fnum(row.get("price")); atr0 = fnum(row.get("atr")); direction = row.get("_direction")
    if entry is None or atr0 is None or entry <= 0 or atr0 <= 0 or not future:
        return {"outcome": "NO_FOLLOWUP", "net_roi_pct": None, "exit_price": None, "hold_min": None, "mfe_price_pct_to_exit": None, "mae_price_pct_to_exit": None, "stop_distance_pct": None, "tp_activated": False, "milestones": {}}
    sign = 1.0 if direction == "LONG" else -1.0
    risk_px = args.stop_atr * atr0
    stop_dist_pct = risk_px / entry * 100
    if stop_dist_pct > args.max_stop_price_pct:
        return {"outcome": "WIDE_STOP", "net_roi_pct": None, "exit_price": None, "hold_min": None, "mfe_price_pct_to_exit": None, "mae_price_pct_to_exit": None, "stop_distance_pct": stop_dist_pct, "tp_activated": False, "milestones": {}}
    initial_stop = entry - sign * risk_px
    # BE price offsets entry sufficiently to cover approximate round-trip fees.
    be_move = 2.0 * args.fee_per_side
    be_stop = entry * (1.0 + sign * be_move)
    stop_px = initial_stop
    activated = False
    best_px = entry
    path_to_exit: List[float] = []
    milestones: Dict[int, bool] = {int(x): False for x in args.targets}
    exit_px = fnum(future[-1].get("price")); exit_dt = future[-1]["_dt"]; outcome = "TIMEOUT"
    for item in future:
        px = fnum(item.get("price")); atr_now = fnum(item.get("atr")) or atr0
        if px is None or px <= 0:
            continue
        move = sign * (px / entry - 1.0)
        path_to_exit.append(move)
        margin_roi_before_fee = move * args.leverage * 100.0
        for target in milestones:
            if margin_roi_before_fee >= target:
                milestones[target] = True
        # Test the stop that was already active before observing this sample.
        stop_hit = px <= stop_px if sign > 0 else px >= stop_px
        if stop_hit:
            exit_px, exit_dt, outcome = stop_px, item["_dt"], "TRAIL_STOP" if activated else "INITIAL_STOP"
            break
        # Update favourable extreme and activation after price observation.
        if sign > 0:
            best_px = max(best_px, px)
        else:
            best_px = min(best_px, px)
        r_multiple = (sign * (best_px - entry)) / risk_px
        if not activated and r_multiple >= 2.0:
            activated = True
            stop_px = be_stop
        elif activated:
            trail = best_px - sign * (1.5 * atr_now)
            if sign > 0:
                stop_px = max(stop_px, be_stop, trail)
            else:
                stop_px = min(stop_px, be_stop, trail)
    # If horizon isn't fully observed and no stop fired, mark censored.
    if outcome == "TIMEOUT" and future[-1]["_dt"] < row["_dt"] + timedelta(hours=args.horizon_hours):
        return {"outcome": "CENSORED", "net_roi_pct": None, "exit_price": exit_px,
                "hold_min": (exit_dt-row["_dt"]).total_seconds()/60, "mfe_price_pct_to_exit": max(0,max(path_to_exit,default=0))*100,
                "mae_price_pct_to_exit": max(0,-min(path_to_exit,default=0))*100, "stop_distance_pct": stop_dist_pct,
                "tp_activated": activated, "milestones": milestones}
    # If no stop hit, close at last observed sample (end of horizon).
    gross_price_pct = sign * (exit_px / entry - 1.0) * 100
    net_roi = gross_price_pct * args.leverage - 2*args.fee_per_side*args.leverage*100
    return {"outcome": outcome, "net_roi_pct": net_roi, "exit_price": exit_px,
            "hold_min": (exit_dt-row["_dt"]).total_seconds()/60, "mfe_price_pct_to_exit": max(0,max(path_to_exit,default=0))*100,
            "mae_price_pct_to_exit": max(0,-min(path_to_exit,default=0))*100, "stop_distance_pct": stop_dist_pct,
            "tp_activated": activated, "milestones": milestones}


def dedupe(candidates: List[Dict[str, Any]], cooldown_min: int) -> List[Dict[str, Any]]:
    out=[]; last={}; cooldown=timedelta(minutes=cooldown_min)
    for r in sorted(candidates,key=lambda x:(x["_dt"],x["symbol"])):
        prev=last.get(r["symbol"])
        if prev is not None and r["_dt"]-prev < cooldown:
            continue
        out.append(r); last[r["symbol"]]=r["_dt"]
    return out


def pf(values: Sequence[float]) -> Optional[float]:
    wins=sum(x for x in values if x>0); losses=-sum(x for x in values if x<0)
    if losses==0: return None if wins==0 else float("inf")
    return wins/losses


def fmt(x: Optional[float], n=2) -> str:
    if x is None: return "—"
    if isinstance(x,float) and math.isinf(x): return "∞"
    return f"{x:.{n}f}"


def write_csv(path: Path, rows: List[Dict[str, Any]]) -> None:
    if not rows:
        path.write_text("\n",encoding="utf-8"); return
    keys=[]
    for r in rows:
        for k in r:
            if k not in keys: keys.append(k)
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=keys,extrasaction="ignore"); w.writeheader()
        for r in rows:
            clean={}
            for k,v in r.items():
                if isinstance(v,datetime): clean[k]=v.isoformat()
                elif isinstance(v,float) and not math.isfinite(v): clean[k]=""
                elif isinstance(v,dict): clean[k]=";".join(f"{a}:{int(b)}" for a,b in v.items())
                else: clean[k]=v
            w.writerow(clean)


def summarize_strategy(name: str, chosen: List[Dict[str,Any]], sim_rows: List[Dict[str,Any]], target: float, margin_usdt: float) -> Dict[str,Any]:
    outcomes=[x["outcome"] for x in sim_rows]
    valid=[x for x in sim_rows if x.get("net_roi_pct") is not None]
    rois=[x["net_roi_pct"] for x in valid]
    return {
        "strategy":name,"target_roi_pct":target,"selected":len(chosen),"with_forward_data":len(sim_rows),
        "valid":len(valid),"target_hits":outcomes.count("TARGET"),"stop_hits":outcomes.count("STOP"),
        "wide_stop":outcomes.count("WIDE_STOP"),"censored":outcomes.count("CENSORED"),"no_followup":outcomes.count("NO_FOLLOWUP"),
        "win_rate_pct":sum(v>0 for v in rois)/len(rois)*100 if rois else None,
        "avg_net_roi_pct":statistics.mean(rois) if rois else None,
        "median_net_roi_pct":statistics.median(rois) if rois else None,"profit_factor":pf(rois) if rois else None,
        "noncompounded_pnl_usdt":sum(rois)*margin_usdt/100 if rois else None,
    }



def walk_forward_60_20_20(candidates, chosen, future_rows_fn, args, horizon):
    """Evaluate frozen strategy rules in chronological 60/20/20 time segments.

    No parameters are fit on validation/holdout. Each segment's forward data is
    clipped to that segment's end, preventing price observations from leaking
    across the boundary. Since inputs are market snapshots, this is a preliminary
    snapshot replay, not an OHLC execution backtest.
    """
    times = sorted({r["_dt"] for r in candidates if r.get("_dt") is not None})
    if len(times) < 10:
        return [], {"status": "INSUFFICIENT_HISTORY", "time_points": len(times)}
    t0, t1 = times[0], times[-1]
    i60 = min(len(times)-1, max(1, int((len(times)-1)*0.60)))
    i80 = min(len(times)-1, max(i60+1, int((len(times)-1)*0.80)))
    cut60, cut80 = times[i60], times[i80]
    segments = [
        ("TRAIN", t0, cut60, lambda t: t <= cut60),
        ("VALIDATION", cut60, cut80, lambda t: cut60 < t <= cut80),
        ("HOLDOUT", cut80, t1, lambda t: t > cut80),
    ]
    out=[]
    for name in STRATEGIES:
        for seg, start, end, predicate in segments:
            selected=[r for r in chosen.get(name,[]) if predicate(r["_dt"])]
            results=[]; censored=0; no_followup=0; wide=0
            for row in selected:
                fut=[x for x in future_rows_fn(row,horizon) if x.get("_dt") is not None and x["_dt"] <= end]
                sim=simulate_be_trailing(row,fut,args)
                if sim.get("net_roi_pct") is not None:
                    results.append(sim)
                elif sim.get("outcome")=="CENSORED": censored+=1
                elif sim.get("outcome")=="WIDE_STOP": wide+=1
                else: no_followup+=1
            vals=[float(x["net_roi_pct"]) for x in results]
            wins=sum(1 for v in vals if v>0); losses=sum(1 for v in vals if v<0)
            gross_win=sum(v for v in vals if v>0); gross_loss=-sum(v for v in vals if v<0)
            pf=(gross_win/gross_loss) if gross_loss>0 else (None if gross_win<=0 else float("inf"))
            out.append({"strategy":name,"segment":seg,"from_utc":start.isoformat(),"to_utc":end.isoformat(),
                "signals":len(selected),"resolved":len(vals),"censored":censored,"wide_stop":wide,"no_followup":no_followup,
                "wins":wins,"losses":losses,"win_rate_pct":(wins/len(vals)*100) if vals else None,
                "avg_net_roi_pct":statistics.mean(vals) if vals else None,"profit_factor":pf,
                "noncompounded_pnl_usdt":sum(vals)*args.equity*args.margin_pct/10000 if vals else None})
    return out, {"status":"READY","time_points":len(times),"from_utc":t0.isoformat(),"to_utc":t1.isoformat(),
                 "train_end_utc":cut60.isoformat(),"validation_end_utc":cut80.isoformat(),
                 "method":"fixed rules, chronological 60/20/20 snapshot replay; no holdout tuning"}


def run(args) -> int:
    db=Path(args.db).expanduser()
    if not db.is_file(): print(f"ERROR: DB nerastas: {db}",file=sys.stderr); return 2
    rows,by_symbol=load_db(db)
    candidates=[r for r in rows if r.get("_direction") in ("LONG","SHORT")]
    tz=ZoneInfo(args.timezone)
    if args.date:
        candidates=[r for r in candidates if r["_dt"].astimezone(tz).date().isoformat()==args.date]
    horizon=timedelta(hours=args.horizon_hours)
    chosen={}
    for name in STRATEGIES:
        eligible=[r for r in candidates if strategy_flags(r)[name]]
        chosen[name]=dedupe(eligible,args.cooldown_minutes)

    margin_usdt=args.equity*args.margin_pct/100
    details=[]; summaries=[]; trail_summaries=[]
    for name in STRATEGIES:
        for row in chosen[name]:
            fut=future_rows(row,horizon)
            d={"strategy":name,"signal_ts_utc":row["ts"],"symbol":row["symbol"],"direction":row["_direction"],
               "entry_price":fnum(row.get("price")),"confidence":fnum(row.get("confidence")),"gate_passed":int(row.get("gate_passed") or 0),
               "gate_reason":row.get("gate_reason"),"trend_1h":row.get("_trend1h"),"trend_4h":row.get("_trend4h"),
               "rsi":fnum(row.get("rsi")),"adx":fnum(row.get("adx")),"volume_ratio":fnum(row.get("volume_ratio")),
               "ema20_distance_signed_atr":row.get("_dist_signed"),"atr":fnum(row.get("atr")),
               "modeled_stop_pct":(args.stop_atr*fnum(row.get("atr"))/fnum(row.get("price"))*100) if fnum(row.get("atr")) and fnum(row.get("price")) else None,
               "estimated_stop_loss_pct_margin":((args.stop_atr*fnum(row.get("atr"))/fnum(row.get("price"))*args.leverage*100) if fnum(row.get("atr")) and fnum(row.get("price")) else None),
               "estimated_stop_loss_usdt":(margin_usdt*((args.stop_atr*fnum(row.get("atr"))/fnum(row.get("price"))*args.leverage*100 + 2*args.fee_per_side*args.leverage*100)/100) if fnum(row.get("atr")) and fnum(row.get("price")) else None),
               "estimated_stop_loss_pct_equity":((args.margin_pct*(args.stop_atr*fnum(row.get("atr"))/fnum(row.get("price"))*args.leverage*100 + 2*args.fee_per_side*args.leverage*100)/100) if fnum(row.get("atr")) and fnum(row.get("price")) else None),
               "support_20":fnum(row.get("support_20")),"resistance_20":fnum(row.get("resistance_20")),
               "forward_samples":len(fut),"margin_usdt":margin_usdt,"leverage":args.leverage,"rationale":row.get("rationale")}
            for target in args.targets:
                sim=simulate_fixed(row,fut,target,args)
                key=int(target)
                for outkey,source in [("outcome","outcome"),("net_roi_pct","net_roi_pct"),("exit_price","exit_price"),("hold_min","hold_min"),("mfe_price_pct","mfe_price_pct_to_exit"),("mae_price_pct","mae_price_pct_to_exit"),("stop_distance_pct","stop_distance_pct")]:
                    d[f"target_{key}_{outkey}"]=sim.get(source)
                d[f"target_{key}_pnl_usdt"]=(margin_usdt*sim["net_roi_pct"]/100) if sim.get("net_roi_pct") is not None else None
            trail=simulate_be_trailing(row,fut,args)
            for k in ("outcome","net_roi_pct","exit_price","hold_min","mfe_price_pct_to_exit","mae_price_pct_to_exit","stop_distance_pct","tp_activated"):
                d[f"be_trail_{k}"]=trail.get(k)
            d["be_trail_pnl_usdt"]=(margin_usdt*trail["net_roi_pct"]/100) if trail.get("net_roi_pct") is not None else None
            for k,v in trail.get("milestones",{}).items(): d[f"be_trail_mfe_hit_{k}_roi"]=int(v)
            details.append(d)
        for target in args.targets:
            sims=[simulate_fixed(r,future_rows(r,horizon),target,args) for r in chosen[name]]
            summaries.append(summarize_strategy(name,chosen[name],sims,target,margin_usdt))
        trails=[simulate_be_trailing(r,future_rows(r,horizon),args) for r in chosen[name]]
        valid=[x for x in trails if x.get("net_roi_pct") is not None]
        vals=[x["net_roi_pct"] for x in valid]
        trail_summaries.append({"strategy":name,"selected":len(chosen[name]),"valid":len(valid),
            "tp_activated":sum(bool(x.get("tp_activated")) for x in trails),
            "initial_stop_hits":sum(x["outcome"]=="INITIAL_STOP" for x in valid),
            "trailing_stop_hits":sum(x["outcome"]=="TRAIL_STOP" for x in valid),
            "censored":sum(x["outcome"]=="CENSORED" for x in trails),"wide_stop":sum(x["outcome"]=="WIDE_STOP" for x in trails),
            "avg_net_roi_pct":statistics.mean(vals) if vals else None,"median_net_roi_pct":statistics.median(vals) if vals else None,
            "profit_factor":pf(vals) if vals else None,"noncompounded_pnl_usdt":sum(vals)*margin_usdt/100 if vals else None})

    wf_rows, wf_meta = walk_forward_60_20_20(candidates, chosen, future_rows, args, horizon)

    out=Path(args.out_dir).expanduser() if args.out_dir else db.parent/"strategy_lab_reports_v1_3"
    out.mkdir(parents=True,exist_ok=True)
    suffix=args.date or "all_data"
    sig_path=out/f"signals_{suffix}.csv"; sum_path=out/f"summary_{suffix}.csv"; trail_path=out/f"management_2R_BE_1p5ATR_{suffix}.csv"; report_path=out/f"report_{suffix}.md"
    write_csv(sig_path,details); write_csv(sum_path,summaries); write_csv(trail_path,trail_summaries)
    wf_path=out/f"walk_forward_60_20_20_{suffix}.csv"
    write_csv(wf_path,wf_rows)

    snap_min=min((x["_dt"] for x in rows),default=None); snap_max=max((x["_dt"] for x in rows),default=None)
    report=["# PAPER Strategy Lab v1.3 – strategijų palyginimas","",f"- DB: `{db}`",f"- Snapshot įrašai: {len(rows):,}; simboliai: {len(by_symbol):,}",
      f"- DB laikotarpis UTC: {snap_min.isoformat() if snap_min else 'n/a'} – {snap_max.isoformat() if snap_max else 'n/a'}",
      f"- Atrinkti BUY/SELL kandidatai: {len(candidates):,}; data: {args.date or 'visa DB istorija'} ({args.timezone})",
      f"- Forward horizontas: {args.horizon_hours:g}h; cooldown: {args.cooldown_minutes} min.; leverage: {args.leverage:g}×; MARGIN: {args.margin_pct:g}% Equity = {margin_usdt:.2f} USDT, kai Equity={args.equity:g} USDT.",
      f"- Stopas: {args.stop_atr:g} ATR; max stopo filtras: {args.max_stop_price_pct:g}% kainos; komisinių prielaida: {args.fee_per_side*100:.3f}% kiekvienai pusei.","",
      "> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.",""]
    for target in args.targets:
        report += [f"## Fiksuoto ROI tikslo testas: +{target:g}% nuo maržos","",
          "| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |",
          "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        for s in [x for x in summaries if x["target_roi_pct"]==target]:
            report.append(f"| {s['strategy']} | {s['selected']} | {s['valid']} | {s['target_hits']} | {s['stop_hits']} | {s['wide_stop']} | {s['censored']} | {(fmt(s['win_rate_pct'])+'%') if s['win_rate_pct'] is not None else '—'} | {(fmt(s['avg_net_roi_pct'])+'%') if s['avg_net_roi_pct'] is not None else '—'} | {fmt(s['profit_factor'])} | {fmt(s['noncompounded_pnl_usdt'])} |")
        report.append("")
    report += ["## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing","",
      "Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.",
      "| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |",
      "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for s in trail_summaries:
        report.append(f"| {s['strategy']} | {s['selected']} | {s['valid']} | {s['tp_activated']} | {s['initial_stop_hits']} | {s['trailing_stop_hits']} | {s['censored']} | {s['wide_stop']} | {(fmt(s['avg_net_roi_pct'])+'%') if s['avg_net_roi_pct'] is not None else '—'} | {fmt(s['profit_factor'])} | {fmt(s['noncompounded_pnl_usdt'])} |")
    report += ["", "## Chronologinis Walk-Forward 60/20/20", "",
      f"- Statusas: {wf_meta.get('status')}; laikotarpis: {wf_meta.get('from_utc','—')} – {wf_meta.get('to_utc','—')}",
      f"- Train pabaiga: {wf_meta.get('train_end_utc','—')}; validation pabaiga: {wf_meta.get('validation_end_utc','—')}",
      "- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.",
      "| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for w in wf_rows:
        report.append(f"| {w['strategy']} | {w['segment']} | {w['signals']} | {w['resolved']} | {w['censored']} | {(fmt(w['win_rate_pct'])+'%') if w['win_rate_pct'] is not None else '—'} | {(fmt(w['avg_net_roi_pct'])+'%') if w['avg_net_roi_pct'] is not None else '—'} | {fmt(w['profit_factor'])} | {fmt(w['noncompounded_pnl_usdt'])} |")
    report += ["", "## Strategijų taisyklės", "",
      "- CURRENT_GATE: DB `gate_passed=1` BUY/SELL kandidatai.",
      "- CURRENT_GATE_NO_CHASE: dabartinis priimtas signalas, kaina teisingoje EMA20 pusėje, ne toliau kaip 1,5 ATR; RSI LONG≤75 / SHORT≥20.",
      "- SHORT_CONTINUATION_BASE: 1h+4h bearish, ADX≥28, volume≥1,0×, EMA20<EMA50, kaina žemiau EMA20, RSI 25–70, 0–1,5 ATR nuo EMA20.",
      "- SHORT_CONTINUATION_30_12: ta pati taisyklė, bet ADX≥30 ir volume≥1,2× (pagrindinis siūlytas SHORT filtras).",
      "- SHORT_CONTINUATION_35_12: ta pati taisyklė, bet ADX≥35 ir volume≥1,2× (griežtesnė alternatyva).",
      "- SHORT_MIXED_CONTINUATION: 1h bearish / 4h mixed, ADX≥30, volume≥1,5×, EMA bearish, support pramuštas bent 0,1 ATR.",
      "- SHORT_OVERSOLD_BREAKDOWN: 1h+4h bearish, ADX≥35, volume≥1,2×, RSI<25, MACD<0, support pramuštas bent 0,1 ATR ir ne daugiau kaip 1,5 ATR žemiau EMA20.",
      "- SHORT_OVERSOLD_BREAKDOWN_EXTENDED: tos pačios stipraus breakdown sąlygos, bet leidžiama iki 4 ATR žemiau EMA20. Tai tik tyrimo variantas, ne rekomenduojamas aktyvus įėjimas.",
      "- LONG_FILTER_B_VOLUME_12: bazinis CURRENT_GATE LONG kandidatas + Volume ratio >=1,2x.",
      "- LONG_FILTER_C_ADX_30: bazinis CURRENT_GATE LONG kandidatas + ADX >=30.",
      "- LONG_FILTER_E_VOLUME_ADX: bazinis CURRENT_GATE LONG kandidatas + Volume >=1,2x ir ADX >=30.",
      "- LONG_FILTER_H_ALL_THREE: E + laikinas trečias filtras A: kaina virš EMA20 ir ne daugiau kaip 2,5% nuo EMA20. A apibrėžimą galima pakeisti, jei ankstesnė taisyklė buvo kitokia.",
      "- LONG_NO_CHASE_VOLUME_12: bazinis LONG gate + kaina 0–1,5 ATR virš EMA20, RSI ≤75 ir Volume ≥1,2×. Naujas eksperimentinis kandidatas.",
      "- LENS_TREND_ALIGNMENT: vertina 1h+4h sutapimą, EMA20/50, MACD, ADX>=22 ir RSI juostą.",
      "- LENS_MOMENTUM_VOLUME: trendas + EMA/MACD, ADX>=30, Volume>=1,2x ir RSI juosta.",
      "- LENS_PULLBACK_ENTRY: trendas + EMA/MACD, kaina 0–0,8 ATR nuo EMA20, ADX>=20, Volume>=0,8x.",
      "- LENS_BREAKOUT_CONFIRMATION: 1h kryptis (4h sutampa arba MIXED), 20 periodų support/resistance breakout>=0,1 ATR, ADX>=22, Volume>=1,2x.",
      "- LENS_EXHAUSTION_GUARD: trendas + EMA/MACD, atstumas nuo EMA20<=1,5 ATR, RSI ne ekstremalus, candle body<=1,5 ATR.",
      "- LONG_CONFIRMATION: 1h+4h bullish, ADX≥22, volume≥1,2×, RSI 45–72, EMA bullish ir ne daugiau kaip 1,5 ATR virš EMA20.",
      "- LONG_MIXED_BREAKOUT_SIMPLE: 1h bullish / 4h mixed, pramušta resistance_20 bent 0,1 ATR, ADX≥22, volume≥1,2×, RSI 50–72, EMA bullish.",
      "- LONG_MIXED_BREAKOUT_RETEST: tie patys LONG mixed kriterijai, bet papildomai snapshot sekoje per paskutines 90 min. turi būti buvęs pramušimas, grįžimas į ±0,25 ATR nuo resistance ir dabartinis reclaim bent 0,1 ATR virš jos.","",
      "## Ankstesnės analizės įžvalgų įtraukimas","",
      "1. No-Chase: vengti pavėluoto įėjimo, kai kaina per toli nuo EMA20 (daugiau nei 1,5 ATR). LONG ir SHORT pusė tikrinama atskirai.",
      "2. RSI oversold: RSI<25 nėra automatinis SHORT draudimas, tačiau leidžiama tik esant abiejų periodų bearish tendencijai, ADX≥35, volume≥1,2×, neigiamam MACD ir support breakdown patvirtinimui.",
      "3. LONG: MIXED 4h kontekste neleidžiama pirkti vien dėl signalo; atskirai palyginamas paprastas breakout ir snapshot-based retest/reclaim.",
      "4. Stopo rizika: 1,8 ATR stopas, viršijantis max stopo procentą, žymimas WideSL ir neįtraukiamas į pelningumo statistiką. Tai nėra tiksli Bybit likvidacijos formulė.",
      "5. Signalų koncentracija: ši ataskaita vertina kiekvieną strategiją atskirai. Ji nemodeliuoja 3% MARGIN bendros 10% maržos ribos, max atvirų pozicijų ar vienalaikių koreliuotų SHORT pozicijų.",
      "6. CSV papildomai pateikia modeliuojamą stopo nuostolį nuo maržos ir Equity. 3% MARGIN savaime negarantuoja, kad stopo rizika bus tik 0,5% Equity; ją lemia ATR stopo plotis.","",
      "## Esminiai apribojimai","",
      "- Naudojami `market_snapshots` kainų mėginiai, paprastai apie 15 min., ne 1m OHLC. Tiksli stopo/TP įvykių tvarka tarp mėginių nežinoma.",
      "- Fiksuoto ROI scenarijuje pozicija uždaroma ties +40/+80/+130% ROI arba 1,8 ATR stopu; tai lyginamasis išėjimų testas.",
      "- Valdymo scenarijuje 2R aktyvuoja BE, po to 1,5 ATR trailing; momentinės ATR reikšmės paimamos iš snapshot įrašų.",
      "- Komisiniai modeliuojami kaip 0,055% įėjimui ir 0,055% išėjimui; funding, praslydimas ir tikslūs orderių fill neįtraukti.",
      "- Signalai, kuriems trūksta pilno forward horizonto, pažymimi CENSORED ir neskaičiuojami kaip TP/SL laimėjimai.",
      "- Mažos imtys nėra strategijos patvirtinimas. Rezultatai skirti kandidatų atrankai ir tolesniam PAPER forward-testui, ne aktyvios strategijos pakeitimui.","",
      "## Failai","",f"- `{sig_path.name}` – atrinktų signalų detalės.",f"- `{sum_path.name}` – fiksuotų ROI tikslų suvestinė.",f"- `{trail_path.name}` – 2R/BE/ATR trailing suvestinė.",f"- `{wf_path.name}` – chronologinis 60/20/20 OOS palyginimas."]
    report_path.write_text("\n".join(report)+"\n",encoding="utf-8")

    print("\nPAPER STRATEGY LAB v1.3 – BAIGTA")
    print(f"DB:         {db}")
    print(f"Snapshots:  {len(rows):,} | symbols: {len(by_symbol):,} | BUY/SELL candidates: {len(candidates):,}")
    print(f"Period:     {snap_min.isoformat() if snap_min else 'n/a'} – {snap_max.isoformat() if snap_max else 'n/a'} (UTC)")
    print(f"Reports:    {out}")
    for target in args.targets:
        print(f"\nFiksuotas +{target:g}% ROI nuo MARGIN:")
        print(f"{'Strategy':<31} {'N':>4} {'Valid':>5} {'TP':>4} {'SL':>4} {'Wide':>5} {'Cens':>5} {'WR':>7} {'AvgROI':>9} {'PF':>7}")
        for s in [x for x in summaries if x['target_roi_pct']==target]:
            print(f"{s['strategy']:<31} {s['selected']:>4} {s['valid']:>5} {s['target_hits']:>4} {s['stop_hits']:>4} {s['wide_stop']:>5} {s['censored']:>5} {(fmt(s['win_rate_pct'])+'%'):>7} {(fmt(s['avg_net_roi_pct'])+'%'):>9} {fmt(s['profit_factor']):>7}")
    print("\nValdymas 2R -> BE -> 1.5 ATR trailing:")
    for s in trail_summaries:
        print(f"{s['strategy']:<31} N={s['selected']:>3} Valid={s['valid']:>3} TPact={s['tp_activated']:>3} InitSL={s['initial_stop_hits']:>3} TrailSL={s['trailing_stop_hits']:>3} Wide={s['wide_stop']:>3} Cens={s['censored']:>3} AvgROI={fmt(s['avg_net_roi_pct'])}% PF={fmt(s['profit_factor'])}")
    print("\nPASTABA: snapshot pagrindu atliktas preliminarus testas, ne OHLC backtestas ir ne aktyvios strategijos pakeitimas.")
    return 0


def build_parser():
    p=argparse.ArgumentParser(description="Read-only AutoTrading PAPER strategy comparison v1.3")
    p.add_argument("--db",required=True); p.add_argument("--out-dir",default=None)
    p.add_argument("--date",default=None,help="YYYY-MM-DD pagal --timezone; forward snapshot imami ir po nurodytos dienos ribos iki horizonto")
    p.add_argument("--timezone",default="Europe/Vilnius")
    p.add_argument("--horizon-hours",type=float,default=4.0); p.add_argument("--cooldown-minutes",type=int,default=60)
    p.add_argument("--leverage",type=float,default=10.0); p.add_argument("--margin-pct",type=float,default=3.0); p.add_argument("--equity",type=float,default=250.0)
    p.add_argument("--stop-atr",type=float,default=1.8); p.add_argument("--max-stop-price-pct",type=float,default=7.0)
    p.add_argument("--fee-per-side",type=float,default=0.00055); p.add_argument("--targets",type=float,nargs="+",default=[40.0,80.0,130.0])
    return p

if __name__=="__main__":
    parser=build_parser(); args=parser.parse_args()
    if args.leverage<=0 or args.margin_pct<=0 or args.equity<=0 or args.stop_atr<=0 or args.max_stop_price_pct<=0 or args.horizon_hours<=0 or args.cooldown_minutes<0 or args.fee_per_side<0:
        parser.error("Leverage, MARGIN, Equity, stop, stop cap and horizon must be positive; cooldown and fee may be zero.")
    raise SystemExit(run(args))
