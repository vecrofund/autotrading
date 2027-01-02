#!/usr/bin/env python3
"""Offline first-hit study of PAPER signal candidates and ROI target ladders.

Uses only the local 15m/1h/4h archive. Entries are next-15m-open, net ROI
thresholds include configured taker fees and slippage, and same-bar stop/target
ambiguity is resolved in favor of the stop. This is not an exchange execution
simulator: it has no Mark Price, historical funding, order book, or portfolio
capacity model.
"""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CURRENT = ROOT / "current"
if str(CURRENT) not in sys.path:
    sys.path.insert(0, str(CURRENT))

import indicators  # noqa: E402
import local_strategy_engine  # noqa: E402

DEFAULT_DB = ROOT / "research" / "market_archive.sqlite3"
LEVERAGE = 10.0
FEE_RATE = 0.00055
SLIPPAGE = 0.00020
MAX_HOLD_HOURS = 48
TARGETS_ROI = (80, 120, 150, 200)
STOPS_ROI = (-50, -80)
BAR_MS = 15 * 60 * 1000


def trigger_price_for_net_roi(entry_fill: float, side: str, roi_pct: float,
                              leverage: float = LEVERAGE, fee_rate: float = FEE_RATE,
                              slippage: float = SLIPPAGE) -> float:
    """Convert a net margin ROI threshold to the last-price trigger.

    The entry and exit each include adverse slippage and taker fees. The
    returned trigger assumes a normal fill at that last price (not a gap).
    """
    if not all(math.isfinite(x) for x in (entry_fill, roi_pct, leverage, fee_rate, slippage)):
        raise ValueError("ROI trigger inputs must be finite")
    if entry_fill <= 0 or leverage <= 0 or not 0 <= fee_rate < 1 or not 0 <= slippage < 1:
        raise ValueError("invalid entry, leverage, fee, or slippage")
    direction = str(side).upper()
    roi = float(roi_pct) / 100.0
    if direction == "LONG":
        exit_fill_ratio = (1.0 + roi / leverage + fee_rate) / (1.0 - fee_rate)
        return entry_fill * exit_fill_ratio / (1.0 - slippage)
    if direction == "SHORT":
        exit_fill_ratio = (1.0 - roi / leverage - fee_rate) / (1.0 + fee_rate)
        if exit_fill_ratio <= 0:
            raise ValueError("short ROI target implies a non-positive exit price")
        return entry_fill * exit_fill_ratio / (1.0 + slippage)
    raise ValueError("side must be LONG or SHORT")


def _net_roi(entry_fill: float, exit_reference: float, side: str,
             leverage: float = LEVERAGE, fee_rate: float = FEE_RATE,
             slippage: float = SLIPPAGE) -> float:
    sign = 1.0 if side == "LONG" else -1.0
    exit_fill = exit_reference * (1.0 - slippage if sign > 0 else 1.0 + slippage)
    gross = sign * (exit_fill - entry_fill)
    fees = fee_rate * (entry_fill + exit_fill)
    return 100.0 * leverage * (gross - fees) / entry_fill


def simulate_first_hit(entry_open: float, future: pd.DataFrame, side: str,
                       stop_roi: float, target_roi: float,
                       leverage: float = LEVERAGE, fee_rate: float = FEE_RATE,
                       slippage: float = SLIPPAGE) -> dict[str, Any]:
    """Walk OHLC bars conservatively and return the first stop/target/timeout."""
    sign = 1 if side == "LONG" else -1 if side == "SHORT" else 0
    if not sign or not math.isfinite(float(entry_open)) or entry_open <= 0:
        raise ValueError("valid entry price and LONG/SHORT side are required")
    entry_fill = entry_open * (1.0 + slippage if sign > 0 else 1.0 - slippage)
    stop_px = trigger_price_for_net_roi(entry_fill, side, stop_roi, leverage, fee_rate, slippage)
    target_px = trigger_price_for_net_roi(entry_fill, side, target_roi, leverage, fee_rate, slippage)
    best_price = entry_fill
    for bar_number, bar in enumerate(future.itertuples(index=False), 1):
        op, hi, lo, close = map(float, (bar.open, bar.high, bar.low, bar.close))
        if not (0 < lo <= min(op, close) <= max(op, close) <= hi):
            raise ValueError("invalid OHLC row in forward path")
        if sign > 0:
            best_price = max(best_price, hi)
            # A gap through the stop receives the worse opening fill. A gap
            # through a limit target is conservatively filled at its trigger.
            if op <= stop_px:
                outcome, ref = "STOP", op
            elif op >= target_px:
                outcome, ref = "TARGET", target_px
            elif lo <= stop_px and hi >= target_px:
                outcome, ref = "STOP", stop_px
            elif lo <= stop_px:
                outcome, ref = "STOP", stop_px
            elif hi >= target_px:
                outcome, ref = "TARGET", target_px
            else:
                continue
        else:
            best_price = min(best_price, lo)
            if op >= stop_px:
                outcome, ref = "STOP", op
            elif op <= target_px:
                outcome, ref = "TARGET", target_px
            elif hi >= stop_px and lo <= target_px:
                outcome, ref = "STOP", stop_px
            elif hi >= stop_px:
                outcome, ref = "STOP", stop_px
            elif lo <= target_px:
                outcome, ref = "TARGET", target_px
            else:
                continue
        return {
            "outcome": outcome,
            "net_roi_pct": _net_roi(entry_fill, ref, side, leverage, fee_rate, slippage),
            "mfe_net_roi_pct": _net_roi(entry_fill, best_price, side, leverage, fee_rate, slippage),
            "bars_held": bar_number,
        }
    if future.empty:
        raise ValueError("forward path is empty")
    last_close = float(future.iloc[-1]["close"])
    return {
        "outcome": "TIMEOUT",
        "net_roi_pct": _net_roi(entry_fill, last_close, side, leverage, fee_rate, slippage),
        "mfe_net_roi_pct": _net_roi(entry_fill, best_price, side, leverage, fee_rate, slippage),
        "bars_held": len(future),
    }


def simulate_three_stage(entry_open: float, future: pd.DataFrame, side: str,
                         leverage: float = LEVERAGE, fee_rate: float = FEE_RATE,
                         slippage: float = SLIPPAGE) -> dict[str, Any]:
    """Replay V5.10.7.6's three-stage closed-15m exit logic for 48 hours."""
    if side not in {"LONG", "SHORT"} or entry_open <= 0:
        raise ValueError("valid entry price and LONG/SHORT side are required")
    sign = 1 if side == "LONG" else -1
    entry = entry_open * (1.0 + slippage if sign > 0 else 1.0 - slippage)
    stop = entry * (0.98 if sign > 0 else 1.02)
    peak = trough = entry
    be_done = trail_on = False
    mfe = entry
    for bar in future.itertuples(index=False):
        op, hi, lo, close = map(float, (bar.open, bar.high, bar.low, bar.close))
        # Match the live code's ordering: test the old stop before using this
        # candle's favorable high/low. Gap-through fills are worse at the open.
        if sign > 0 and lo <= stop:
            ref, stage = min(op, stop), "TRAILING_STOP" if trail_on else "BREAKEVEN_STOP" if be_done else "INITIAL_STOP"
            return {"outcome": stage, "net_roi_pct": _net_roi(entry, ref, side, leverage, fee_rate, slippage),
                    "mfe_net_roi_pct": _net_roi(entry, mfe, side, leverage, fee_rate, slippage)}
        if sign < 0 and hi >= stop:
            ref, stage = max(op, stop), "TRAILING_STOP" if trail_on else "BREAKEVEN_STOP" if be_done else "INITIAL_STOP"
            return {"outcome": stage, "net_roi_pct": _net_roi(entry, ref, side, leverage, fee_rate, slippage),
                    "mfe_net_roi_pct": _net_roi(entry, mfe, side, leverage, fee_rate, slippage)}
        old_stop, old_be, old_trail = stop, be_done, trail_on
        if sign > 0:
            peak = max(peak, hi)
            mfe = max(mfe, hi)
            favorable = peak / entry - 1.0
        else:
            trough = min(trough, lo)
            mfe = min(mfe, lo)
            favorable = (entry - trough) / entry
        if not be_done and favorable + 1e-12 >= 0.01:
            be_stop = entry * (1.0015 if sign > 0 else 0.9985)
            stop = max(stop, be_stop) if sign > 0 else min(stop, be_stop)
            be_done = True
        if favorable + 1e-12 >= 0.02:
            trail_on = True
        if trail_on:
            trail_stop = peak * 0.992 if sign > 0 else trough * 1.008
            stop = max(stop, trail_stop) if sign > 0 else min(stop, trail_stop)
        changed = (stop != old_stop or be_done != old_be or trail_on != old_trail)
        crossed = close <= stop if sign > 0 else close >= stop
        if changed and crossed:
            return {"outcome": "CLOSED_BAR_TRAILING_STOP" if trail_on else "CLOSED_BAR_BREAKEVEN_STOP",
                    "net_roi_pct": _net_roi(entry, close, side, leverage, fee_rate, slippage),
                    "mfe_net_roi_pct": _net_roi(entry, mfe, side, leverage, fee_rate, slippage)}
    if future.empty:
        raise ValueError("forward path is empty")
    close = float(future.iloc[-1].close)
    return {"outcome": "TIMEOUT", "net_roi_pct": _net_roi(entry, close, side, leverage, fee_rate, slippage),
            "mfe_net_roi_pct": _net_roi(entry, mfe, side, leverage, fee_rate, slippage)}


def _load_frame(con: sqlite3.Connection, symbol: str, timeframe: str) -> pd.DataFrame:
    rows = con.execute(
        "SELECT open_time_ms,close_time_ms,open,high,low,close,volume,turnover "
        "FROM candles WHERE symbol=? AND timeframe=? ORDER BY open_time_ms",
        (symbol, timeframe),
    ).fetchall()
    return pd.DataFrame(rows, columns=("open_time", "close_time", "open", "high", "low", "close", "volume", "turnover"))


def _htf_features(raw: pd.DataFrame) -> pd.DataFrame:
    """Compute only closed-candle fields used by current MTF trend rules."""
    d = raw.copy()
    d["ema20"] = d.close.ewm(span=20, adjust=False).mean()
    d["ema50"] = d.close.ewm(span=50, adjust=False).mean()
    fast = d.close.ewm(span=12, adjust=False).mean()
    slow = d.close.ewm(span=26, adjust=False).mean()
    d["macd_hist"] = (fast - slow) - (fast - slow).ewm(span=9, adjust=False).mean()
    d["trend"] = np.where(
        (d.close > d.ema50) & (d.ema20 > d.ema50) & (d.macd_hist > 0), "BULLISH",
        np.where((d.close < d.ema50) & (d.ema20 < d.ema50) & (d.macd_hist < 0), "BEARISH", "MIXED"),
    )
    return d


def _local_engine_actions(frame: pd.DataFrame, t1: np.ndarray, t4: np.ndarray) -> np.ndarray:
    """Vectorized reproduction of local_strategy_engine.evaluate() entry scores."""
    close = frame.close.to_numpy(float)
    ema20, ema50, ema200 = (frame[k].to_numpy(float) for k in ("ema20", "ema50", "ema200"))
    rsi, adx = frame.rsi.to_numpy(float), frame.adx.to_numpy(float)
    macd, roc = frame.macd_hist.to_numpy(float), frame.roc.to_numpy(float)
    volume_ratio = frame.volume.to_numpy(float) / np.maximum(frame.vol_sma20.to_numpy(float), 1e-12)
    cmf, mfi = frame.cmf.to_numpy(float), frame.mfi.to_numpy(float)
    st = frame.supertrend.to_numpy(float)
    atr = frame.atr.to_numpy(float)
    support, resistance = frame.support_20.to_numpy(float), frame.resistance_20.to_numpy(float)
    up = t1 == "BULLISH"
    down = t1 == "BEARISH"
    up4 = t4 == "BULLISH"
    down4 = t4 == "BEARISH"
    aligned_long, aligned_short = up & up4, down & down4

    def score(long_side: bool) -> np.ndarray:
        sign = 1 if long_side else -1
        x = np.zeros(len(frame), dtype=float)
        x += np.where(sign * (close - ema20) > 0, 10, 0)
        x += np.where(sign * (ema20 - ema50) > 0, 8, 0)
        x += np.where(sign * (ema50 - ema200) > 0, 7, 0)
        x += np.where(sign * macd > 0, 8, 0)
        if long_side:
            x += np.where((rsi >= 42) & (rsi <= 68), 6, np.where((rsi > 35) & (rsi < 72), 2, 0))
        else:
            x += np.where((rsi >= 32) & (rsi <= 58), 6, np.where((rsi > 28) & (rsi < 65), 2, 0))
        x += np.where(sign * roc > 0, 6, 0)
        x += np.where(volume_ratio >= 0.85, 7, np.where(volume_ratio >= 0.65, 4, 0))
        x += np.where(sign * cmf > 0.03, 4, 0)
        x += np.where(mfi >= 50 if long_side else mfi <= 50, 4, 0)
        expected = "BULLISH" if long_side else "BEARISH"
        x += np.where(t1 == expected, 12, 0)
        x += np.where(t4 == expected, 8, np.where(t4 == "MIXED", 3, 0))
        gap = (resistance - close) / atr if long_side else (close - support) / atr
        gap = np.where(gap < 0, 3.0, gap)
        x += np.where(gap >= 2.5, 15, np.where(gap >= 1.8, 11, np.where(gap >= 1.0, 6, 0)))
        x += np.where((adx >= 18) & (adx <= 45), 5, np.where((adx >= 14) & (adx < 18), 2, 0))
        x -= np.where((rsi >= 74) | (rsi <= 30), 12, 0) if long_side else np.where((rsi <= 26) | (rsi >= 70), 12, 0)
        x -= np.where(volume_ratio < 0.5, 12, 0)
        x -= np.where(sign * st < 0, 8, 0)
        return np.clip(x, 0, 100)

    long_score, short_score = score(True), score(False)
    threshold = np.where(adx < 20, 88, 82)
    eligible = (atr / close < 0.035) & (adx >= 14) & aligned_long
    long_ok = eligible & (long_score >= threshold) & ((long_score - short_score) >= 12) & (volume_ratio >= 0.65)
    eligible_short = (atr / close < 0.035) & (adx >= 14) & aligned_short
    short_ok = eligible_short & (short_score >= threshold) & ((short_score - long_score) >= 12) & (volume_ratio >= 0.65)
    # Current local engine blocks mixed MTF; all remaining trends must agree.
    out = np.zeros(len(frame), dtype=np.int8)
    out[long_ok] = 1
    out[short_ok] = -1
    return out


def _candidate_masks(frame: pd.DataFrame, t1: np.ndarray, t4: np.ndarray) -> dict[str, np.ndarray]:
    close = frame.close.to_numpy(float)
    prev_close = frame.close.shift(1).to_numpy(float)
    ema20, ema50 = frame.ema20.to_numpy(float), frame.ema50.to_numpy(float)
    low, high = frame.low.to_numpy(float), frame.high.to_numpy(float)
    rsi, adx, atr = frame.rsi.to_numpy(float), frame.adx.to_numpy(float), frame.atr.to_numpy(float)
    vol = frame.volume.to_numpy(float) / np.maximum(frame.vol_sma20.to_numpy(float), 1e-12)
    support, resistance = frame.support_20.to_numpy(float), frame.resistance_20.to_numpy(float)
    up, down = (t1 == "BULLISH") & (t4 == "BULLISH"), (t1 == "BEARISH") & (t4 == "BEARISH")
    calm = atr / close < 0.035
    pullback_long = up & calm & (prev_close <= frame.ema20.shift(1).to_numpy(float)) & (close > ema20) & (low <= ema20) & (ema20 > ema50) & (rsi >= 45) & (rsi <= 65) & (adx >= 18) & (vol >= 0.8)
    pullback_short = down & calm & (prev_close >= frame.ema20.shift(1).to_numpy(float)) & (close < ema20) & (high >= ema20) & (ema20 < ema50) & (rsi >= 35) & (rsi <= 55) & (adx >= 18) & (vol >= 0.8)
    breakout_long = up & calm & (close > resistance) & (adx >= 20) & (vol >= 1.2) & (rsi >= 50) & (rsi <= 75)
    breakout_short = down & calm & (close < support) & (adx >= 20) & (vol >= 1.2) & (rsi >= 25) & (rsi <= 50)
    local_actions = _local_engine_actions(frame, t1, t4)
    return {
        "LOCAL_ENGINE_CANDIDATE": local_actions,
        "TREND_PULLBACK_1H4H": np.where(pullback_long, 1, np.where(pullback_short, -1, 0)).astype(np.int8),
        "DONCHIAN_BREAKOUT_20_1H4H": np.where(breakout_long, 1, np.where(breakout_short, -1, 0)).astype(np.int8),
    }


def _wilson(successes: int, total: int, z: float = 1.96) -> tuple[float | None, float | None]:
    if not total:
        return None, None
    p = successes / total
    den = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / den
    half = z * math.sqrt(p * (1-p)/total + z*z/(4*total*total)) / den
    return round(100*(centre-half), 2), round(100*(centre+half), 2)


def _scenario_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    targets = sum(x["outcome"] == "TARGET" for x in rows)
    stops = sum(x["outcome"] == "STOP" for x in rows)
    timeouts = sum(x["outcome"] == "TIMEOUT" for x in rows)
    win = sum(x["net_roi_pct"] > 0 for x in rows)
    gains = sum(x["net_roi_pct"] for x in rows if x["net_roi_pct"] > 0)
    losses = -sum(x["net_roi_pct"] for x in rows if x["net_roi_pct"] < 0)
    lo, hi = _wilson(targets, total)
    return {
        "n": total, "target_hits": targets, "stop_hits": stops, "timeouts": timeouts,
        "target_hit_pct": round(100*targets/total, 2) if total else None,
        "target_hit_95ci_pct": [lo, hi] if total else None,
        "positive_close_pct": round(100*win/total, 2) if total else None,
        "average_net_roi_pct": round(float(np.mean([x["net_roi_pct"] for x in rows])), 3) if total else None,
        "median_net_roi_pct": round(float(np.median([x["net_roi_pct"] for x in rows])), 3) if total else None,
        "profit_factor": round(gains/losses, 4) if losses > 0 else None,
        "mfe_reached_target_pct": round(100*sum(x["mfe_net_roi_pct"] >= (x["target_roi"] or 0) for x in rows)/total, 2) if total else None,
    }


def _three_stage_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    outcomes = {}
    for row in rows:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    values = [float(x["net_roi_pct"]) for x in rows]
    gains = sum(x for x in values if x > 0)
    losses = -sum(x for x in values if x < 0)
    hits = {str(level): sum(float(x["mfe_net_roi_pct"]) >= level for x in rows) for level in TARGETS_ROI}
    return {
        "n": total, "outcomes": outcomes,
        "realized_roi_at_least_20_count": sum(x >= 20 for x in values),
        "realized_roi_at_least_20_pct": round(100*sum(x >= 20 for x in values)/total, 2) if total else None,
        "mfe_target_hits": hits,
        "mfe_target_hit_pct": {k: round(100*v/total, 2) if total else None for k, v in hits.items()},
        "average_net_roi_pct": round(float(np.mean(values)), 3) if total else None,
        "median_net_roi_pct": round(float(np.median(values)), 3) if total else None,
        "profit_factor": round(gains/losses, 4) if losses > 0 else None,
    }


def run_study(db_path: Path = DEFAULT_DB, leverage: float = LEVERAGE,
              fee_rate: float = FEE_RATE, slippage: float = SLIPPAGE,
              max_hold_hours: int = MAX_HOLD_HOURS,
              symbol_limit: int | None = None) -> dict[str, Any]:
    db_path = Path(db_path).resolve()
    con = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        symbols = [r[0] for r in con.execute(
            "SELECT i.symbol FROM instruments i JOIN "
            "(SELECT symbol,COUNT(*) n FROM candles WHERE timeframe='15m' GROUP BY symbol) c USING(symbol) "
            "WHERE i.status='Trading' AND c.n>=2000 ORDER BY i.symbol"
        )]
        if symbol_limit:
            symbols = symbols[:max(1, int(symbol_limit))]
        horizon = max(1, int(max_hold_hours * 4))
        all_signals: dict[str, list[dict[str, Any]]] = {
            "LOCAL_ENGINE_CANDIDATE": [], "TREND_PULLBACK_1H4H": [], "DONCHIAN_BREAKOUT_20_1H4H": []
        }
        coverage = {"symbols_selected": len(symbols), "symbols_processed": 0, "symbols_skipped": 0, "forward_paths_complete": 0}
        all_times = []
        for sym_index, symbol in enumerate(symbols, 1):
            raw15 = _load_frame(con, symbol, "15m")
            raw1h = _load_frame(con, symbol, "1h")
            raw4h = _load_frame(con, symbol, "4h")
            if len(raw15) < 2000 or len(raw1h) < 100 or len(raw4h) < 60:
                coverage["symbols_skipped"] += 1
                continue
            f = indicators.compute_features(raw15)
            if f.empty:
                coverage["symbols_skipped"] += 1
                continue
            h1, h4 = _htf_features(raw1h), _htf_features(raw4h)
            idx1 = np.searchsorted(h1.close_time.to_numpy(np.int64), f.close_time.to_numpy(np.int64), side="right") - 1
            idx4 = np.searchsorted(h4.close_time.to_numpy(np.int64), f.close_time.to_numpy(np.int64), side="right") - 1
            valid = (idx1 >= 0) & (idx4 >= 0)
            f = f.loc[valid].reset_index(drop=True)
            idx1, idx4 = idx1[valid], idx4[valid]
            t1, t4 = h1.trend.to_numpy()[idx1], h4.trend.to_numpy()[idx4]
            masks = _candidate_masks(f, t1, t4)
            times = f.open_time.to_numpy(np.int64)
            opens, highs, lows, closes = (f[k].to_numpy(float) for k in ("open", "high", "low", "close"))
            all_times.extend((int(times[0]), int(times[-1])))
            for name, actions in masks.items():
                last_entry_time = -10**30
                for i in np.flatnonzero(actions):
                    # signal at close i; fill at next bar open. Keep a fixed
                    # 48h per-symbol cooldown so all 8 ladders share events.
                    entry_i = int(i) + 1
                    if entry_i + horizon > len(f) or int(times[entry_i]) - int(times[i]) != BAR_MS:
                        continue
                    if int(times[i]) - last_entry_time < horizon * BAR_MS:
                        continue
                    path = f.iloc[entry_i:entry_i+horizon]
                    path_times = path.open_time.to_numpy(np.int64)
                    if len(path) != horizon or np.any(np.diff(path_times) != BAR_MS):
                        continue
                    all_signals[name].append({
                        "symbol": symbol, "signal_time_ms": int(times[i]),
                        "entry_time_ms": int(times[entry_i]), "side": "LONG" if actions[i] > 0 else "SHORT",
                        "entry_open": float(opens[entry_i]), "path": path[["open", "high", "low", "close"]].reset_index(drop=True),
                    })
                    last_entry_time = int(times[i])
                    coverage["forward_paths_complete"] += 1
            coverage["symbols_processed"] += 1
            if sym_index % 100 == 0:
                print(f"processed {sym_index}/{len(symbols)} symbols", flush=True)

        if not all_times:
            raise RuntimeError("Archive has no eligible complete 15m/1h/4h symbols")
        all_times.sort()
        split_ms = int(all_times[0] + (all_times[-1] - all_times[0]) * 0.70)
        scenarios = []
        three_stage_results = []
        for strategy, signals in all_signals.items():
            events = sorted(signals, key=lambda x: x["signal_time_ms"])
            staged_rows, staged_oos = [], []
            for event in events:
                staged = simulate_three_stage(event["entry_open"], event["path"], event["side"],
                                              leverage, fee_rate, slippage)
                staged["signal_time_ms"] = event["signal_time_ms"]
                staged_rows.append(staged)
                if event["signal_time_ms"] >= split_ms:
                    staged_oos.append(staged)
            three_stage_results.append({"strategy": strategy, "all": _three_stage_stats(staged_rows),
                                        "out_of_sample": _three_stage_stats(staged_oos)})
            for stop_roi in STOPS_ROI:
                for target_roi in TARGETS_ROI:
                    full_rows, oos_rows = [], []
                    for event in events:
                        trade = simulate_first_hit(event["entry_open"], event["path"], event["side"],
                                                   stop_roi, target_roi, leverage, fee_rate, slippage)
                        row = {**trade, "target_roi": target_roi, "symbol": event["symbol"],
                               "signal_time_ms": event["signal_time_ms"], "side": event["side"]}
                        full_rows.append(row)
                        if event["signal_time_ms"] >= split_ms:
                            oos_rows.append(row)
                    scenarios.append({
                        "strategy": strategy, "stop_roi_pct": stop_roi, "target_roi_pct": target_roi,
                        "all": _scenario_stats(full_rows), "out_of_sample": _scenario_stats(oos_rows),
                    })
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "archive": str(db_path), "archive_size_bytes": db_path.stat().st_size,
            "data_window_ms": [min(all_times), max(all_times)],
            "data_window_utc": [datetime.fromtimestamp(x/1000, timezone.utc).isoformat() for x in (min(all_times), max(all_times))],
            "out_of_sample_start_utc": datetime.fromtimestamp(split_ms/1000, timezone.utc).isoformat(),
            "assumptions": {"timeframe": "15m", "entry": "next 15m candle open after signal close", "leverage": leverage,
                            "fee_rate_each_side": fee_rate, "slippage_each_side": slippage,
                            "max_hold_hours": max_hold_hours, "stop_target_same_bar": "stop first",
                            "per_symbol_cooldown_hours": max_hold_hours,
                            "roi_thresholds_are_net_of_fee_and_slippage": True,
                            "strategies_are_candidate_rules_not_live_approved_entries": True,
                            "current_local_candidates_exclude_final_LENS_4h_EMA200_and_portfolio_gates": True,
                            "history_limitations": ["no 5m bars", "only ~30 days of 15m/1h/4h history", "no mark-price or funding history", "archive symbols do not exactly match the live scanner's selected universe"]},
            "coverage": coverage,
            "signals_by_strategy": {k: len(v) for k, v in all_signals.items()},
            "scenarios": scenarios,
            "current_three_stage": three_stage_results,
        }
    finally:
        con.close()


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 10x ROI stop/target signal study", "",
        f"Generated: `{report['generated_at']}` UTC",
        f"Archive window: `{report['data_window_utc'][0]}` → `{report['data_window_utc'][1]}`",
        f"Out-of-sample starts: `{report['out_of_sample_start_utc']}`",
        f"Symbols processed: {report['coverage']['symbols_processed']} / {report['coverage']['symbols_selected']}; complete signal paths: {report['coverage']['forward_paths_complete']}.", "",
        "## Fixed test assumptions", "",
        f"- Entry at next 15m candle open; {report['assumptions']['leverage']:.1f}x leverage.",
        f"- Fee {report['assumptions']['fee_rate_each_side']:.5%} and slippage {report['assumptions']['slippage_each_side']:.5%} on each side.",
        f"- Stop/TP thresholds are net margin ROI after those modeled costs; maximum hold {report['assumptions']['max_hold_hours']} h.",
        "- If one 15m candle touches both stop and target, stop is counted first. Each symbol has a fixed 48 h signal cooldown so the target rows compare the same events.",
        "- This is a signal-level study, not a portfolio backtest. It does not enforce the live max-position cap.", "",
        "- Approximate Last Price movement from the entry fill for the net ROI thresholds:",
    ]
    for level in (*STOPS_ROI, *TARGETS_ROI):
        long_pct = (trigger_price_for_net_roi(100.0, "LONG", level) / 100.0 - 1.0) * 100.0
        short_pct = (1.0 - trigger_price_for_net_roi(100.0, "SHORT", level) / 100.0) * 100.0
        lines.append(f"  - `{level:+d}%` margin ROI: LONG price {long_pct:+.2f}%, SHORT price {short_pct:+.2f}%.")
    lines += [
        "", "## Signalų taisyklių apibrėžimai", "",
        "- `LOCAL_ENGINE_CANDIDATE`: dabartinio LOCAL variklio 15m score veiksmas, atkartotas su uždarytų 1h ir 4h trendų kontekstu. Neįtraukti dabartiniai LENS, EMA200, talpos ir vykdymo vartai.",
        "- `TREND_PULLBACK_1H4H`: 1h ir 4h trendai sutampa; 15m užsidaro kitoje EMA20 pusėje po to, kai ankstesnė žvakė buvo priešingoje pusėje; EMA20/50 struktūra palaiko kryptį; RSI 45–65 LONG / 35–55 SHORT, ADX ≥18, apimtis ≥0.8×, ATR/kaina <3.5%.",
        "- `DONCHIAN_BREAKOUT_20_1H4H`: 1h ir 4h trendai sutampa; 15m užsidaro virš ankstesnio 20 žvakių high arba žemiau low; ADX ≥20, apimtis ≥1.2×, RSI 50–75 LONG / 25–50 SHORT, ATR/kaina <3.5%.",
        "- Naujos kandidatų taisyklės fiksuotos prieš rezultatų peržiūrą; jos nepritaikytos pagal šį archyvą.", "",
        "## Result table", "",
        "TP hit is measured before the stop. OOS is the final 30% of the time window, with the same rules and no parameter tuning.", "",
        "| Signalų taisyklė | SL ROI | TP ROI | Imtis | TP pasiekė | SL pasiekė | Laikas baigėsi | Vid. neto ROI | PF | OOS imtis | OOS TP | OOS SL | OOS vid. ROI | OOS PF |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for x in report["scenarios"]:
        a, o = x["all"], x["out_of_sample"]
        lines.append(
            f"| {x['strategy']} | {x['stop_roi_pct']}% | +{x['target_roi_pct']}% | {a['n']} | "
            f"{a['target_hits']} ({a['target_hit_pct']}%) | {a['stop_hits']} | {a['timeouts']} | "
            f"{a['average_net_roi_pct']}% | {a['profit_factor']} | {o['n']} | "
            f"{o['target_hits']} ({o['target_hit_pct']}%) | {o['stop_hits']} | {o['average_net_roi_pct']}% | {o['profit_factor']} |"
        )
    lines += ["", "## Dabartinio 3 etapų trailing palyginimas", "",
              "Ši politika naudoja −2% kainos pradžios SL, BE ties +1% kainos judesiu (+0.15% užraktas), trailing nuo +2% su 0.8% atstumu ir 48 h tyrimo ribą. Žemiau atskirai parodyta, kiek signalų prieš uždarymą turėjo tokį MFE (maksimalų palankų judesį) ir kiek realiai užsidarė bent +20% neto ROI.",
              "", "| Signalų taisyklė | Imtis | Vid. ROI | PF | Realizuota ≥+20% | MFE ≥+80% | MFE ≥+120% | MFE ≥+150% | MFE ≥+200% | OOS vid. ROI | OOS PF | OOS realizuota ≥+20% | OOS MFE ≥+80% | OOS MFE ≥+200% |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for x in report["current_three_stage"]:
        a, o = x["all"], x["out_of_sample"]
        lines.append(
            f"| {x['strategy']} | {a['n']} | {a['average_net_roi_pct']}% | {a['profit_factor']} | {a['realized_roi_at_least_20_count']} ({a['realized_roi_at_least_20_pct']}%) | "
            f"{a['mfe_target_hits']['80']} ({a['mfe_target_hit_pct']['80']}%) | "
            f"{a['mfe_target_hits']['120']} ({a['mfe_target_hit_pct']['120']}%) | "
            f"{a['mfe_target_hits']['150']} ({a['mfe_target_hit_pct']['150']}%) | "
            f"{a['mfe_target_hits']['200']} ({a['mfe_target_hit_pct']['200']}%) | "
            f"{o['realized_roi_at_least_20_count']} ({o['realized_roi_at_least_20_pct']}%) | "
            f"{o['mfe_target_hits']['80']} ({o['mfe_target_hit_pct']['80']}%) | "
            f"{o['mfe_target_hits']['200']} ({o['mfe_target_hit_pct']['200']}%) |"
        )
    lines += ["", "## Skaitymo ribos", ""]
    lines += [f"- {item}." for item in report["assumptions"]["history_limitations"]]
    lines += [
        "- `LOCAL_ENGINE_CANDIDATE` atkartojamas iš dabartinio 15m LOCAL score ir 1h/4h krypčių, bet lentelėje dar neįskaičiuoti gyvi LENS, EMA200, limitų ir vienalaikių pozicijų vartai. Tai kandidatų statistika, ne faktinių boto sandorių rezultatas.",
        "- Stop/target lygiai yra tikrinami pagal Last Price OHLC. Bybit likvidavimą sieja su Mark Price ir pozicijos rizikos/maintenance margin parametrais; todėl −80% ROI bandymas negali garantuoti, kad stop suveiks prieš likvidavimą.",
        "- Šis trumpas langas gali parodyti, kuriuos TP lygius signalai pasiekė, bet jo neužtenka patvirtinti ilgalaikį pranašumą. Rezultatai nėra pažadas ar nurodymas keisti aktyvią strategiją.",
    ]
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jp, mp = out_dir / "latest.json", out_dir / "latest.md"
    jt, mt = out_dir / ".latest.json.tmp", out_dir / ".latest.md.tmp"
    jt.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    mt.write_text(render_markdown(report), encoding="utf-8")
    jt.replace(jp); mt.replace(mp)
    return jp, mp


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "research" / "target_ladder" / "reports")
    parser.add_argument("--leverage", type=float, default=LEVERAGE)
    parser.add_argument("--fee-rate", type=float, default=FEE_RATE)
    parser.add_argument("--slippage", type=float, default=SLIPPAGE)
    parser.add_argument("--max-hold-hours", type=int, default=MAX_HOLD_HOURS)
    parser.add_argument("--limit-symbols", type=int)
    args = parser.parse_args()
    report = run_study(args.db, args.leverage, args.fee_rate, args.slippage, args.max_hold_hours, args.limit_symbols)
    jp, mp = write_report(report, args.out_dir)
    print(f"Saved {jp} and {mp}")
    for key, n in report["signals_by_strategy"].items():
        print(f"{key}: {n} signals")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
