#!/usr/bin/env python3
"""OHLC-based PAPER trade-management replay for AutoTrading.

Uses full-universe 15m market_candles plus position-captured OHLC fallback.
Trades without adequate 15m data are explicitly excluded (never synthesized
from sparse snapshots). Any candle that opened before entry is excluded.
Intrabar ambiguities are handled conservatively: an already active stop is
evaluated before a target on the same candle.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import ai_paper_trader as live_bot
except Exception:
    live_bot = None

DEFAULT_FEE_RATE = 0.00055
DEFAULT_SLIPPAGE = 0.0002


def num(value, default=None):
    try:
        x = float(value)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def parse_dt(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def true_range(bar, previous_close=None):
    high, low = num(bar.get("high")), num(bar.get("low"))
    close = num(bar.get("close"))
    if None in (high, low, close):
        return None
    tr = high - low
    if previous_close is not None:
        tr = max(tr, abs(high - previous_close), abs(low - previous_close))
    return tr


def rolling_atr(bars, index, period=14):
    start = max(0, index - period + 1)
    values = []
    for i in range(start, index + 1):
        prev = num(bars[i - 1].get("close")) if i > 0 else None
        tr = true_range(bars[i], prev)
        if tr is not None:
            values.append(tr)
    return sum(values) / len(values) if values else None


def _bar_excursions(direction, entry, high, low):
    """Return this bar's favorable and adverse excursion in price units."""
    if direction == "LONG":
        return max(0.0, high - entry), max(0.0, entry - low)
    return max(0.0, entry - low), max(0.0, high - entry)


def _adverse_fill(price, direction, slippage):
    return float(price) * (1.0 - slippage if direction == "LONG" else 1.0 + slippage)


def _net_result(trade, exit_price, fee_rate, slippage, already_filled=False):
    direction = str(trade.get("direction") or "").strip().upper()
    sign = 1.0 if direction == "LONG" else -1.0
    qty = num(trade.get("qty"), 0.0) or 0.0
    entry = num(trade.get("entry"), 0.0) or 0.0
    if qty <= 0 or entry <= 0 or exit_price is None:
        return None
    fill = float(exit_price) if already_filled else _adverse_fill(exit_price, direction, slippage)
    entry_fee = num(trade.get("entry_fee"), 0.0) or 0.0
    exit_fee = qty * fill * fee_rate
    gross = sign * qty * (fill - entry)
    return {
        "exit_price": fill,
        "gross_pnl_usdt": gross,
        "entry_fee_usdt": entry_fee,
        "exit_fee_usdt": exit_fee,
        "net_pnl_usdt": gross - entry_fee - exit_fee,
        "roi_on_margin_pct": ((gross - entry_fee - exit_fee) / num(trade.get("margin"), 0.0) * 100.0)
        if num(trade.get("margin"), 0.0) and num(trade.get("margin"), 0.0) > 0 else None,
    }


def select_fully_post_entry_bars(bars, entry_dt, exit_dt, timeframe_minutes=15):
    """Select complete bars whose open is at/after entry and close is at/before exit.

    Stored candle_ts is an inclusive close timestamp (open + interval - 1 ms).
    The +1 ms is required to reconstruct the exact candle open boundary.
    """
    if not isinstance(entry_dt, datetime) or not isinstance(exit_dt, datetime):
        return []
    if entry_dt.tzinfo is None:
        entry_dt = entry_dt.replace(tzinfo=timezone.utc)
    if exit_dt.tzinfo is None:
        exit_dt = exit_dt.replace(tzinfo=timezone.utc)
    entry_dt = entry_dt.astimezone(timezone.utc)
    exit_dt = exit_dt.astimezone(timezone.utc)
    duration = timedelta(minutes=int(timeframe_minutes))
    selected = []
    for bar in bars:
        ts = parse_dt(bar.get("candle_ts"))
        if ts is None:
            continue
        bar_open = ts + timedelta(milliseconds=1) - duration
        if bar_open < entry_dt or ts > exit_dt:
            continue
        b = dict(bar)
        b["_dt"] = ts
        if None not in (num(b.get("open")), num(b.get("high")),
                        num(b.get("low")), num(b.get("close"))):
            selected.append(b)
    selected.sort(key=lambda x: x["_dt"])
    return selected


def replay_policy(trade, bars, policy, fee_rate=DEFAULT_FEE_RATE, slippage=DEFAULT_SLIPPAGE,
                  atr_period=14, trail_atr=1.5):
    direction = str(trade.get("direction") or "").strip().upper()
    if direction not in ("LONG", "SHORT"):
        return None, "invalid_direction"
    entry = num(trade.get("entry")); stop = num(trade.get("initial_stop"))
    if stop is None:
        stop = num(trade.get("entry_stop"))
    qty = num(trade.get("qty"))
    if entry is None or entry <= 0 or stop is None or qty is None or qty <= 0:
        return None, "missing_entry_stop_or_qty"
    risk = abs(entry - stop)
    if risk <= 0:
        return None, "invalid_initial_risk"
    entry_dt = parse_dt(trade.get("entry_ts")); exit_dt = parse_dt(trade.get("exit_ts"))
    if entry_dt is None or exit_dt is None:
        return None, "missing_or_invalid_trade_timestamp"
    selected = select_fully_post_entry_bars(bars, entry_dt, exit_dt, timeframe_minutes=15)
    if not selected:
        return None, "insufficient_post_entry_ohlc_bars"

    sign = 1.0 if direction == "LONG" else -1.0
    active_stop = float(stop)
    target_r = None
    mode = str(policy).upper()
    if mode.startswith("FIXED_"):
        try:
            target_r = float(mode.split("_", 1)[1].replace("R", ""))
        except Exception:
            return None, "invalid_fixed_target_policy"
    elif mode == "BE_AT_1R_ATR1P5":
        target_r = 1.0
    elif mode == "CURRENT_2R_BE_ATR1P5":
        target_r = 2.0
        try:
            audit = json.loads(trade.get("entry_analysis_json") or "{}")
            target_r = num(audit.get("target_r"), 2.0) or 2.0
        except Exception:
            target_r = 2.0
    elif mode == "BE_TRAIL_3STAGE_V1":
        if live_bot is None:
            return None, "live_exit_engine_unavailable"
        target_r = None
    else:
        return None, "unknown_policy"

    target_price = entry + sign * risk * target_r if target_r is not None else None
    # Fee-aware breakeven: use actual entry fee, plus estimated round-trip friction.
    entry_fee = num(trade.get("entry_fee"), 0.0) or 0.0
    actual_exit_fee = num(trade.get("exit_fee"))
    actual_exit = num(trade.get("exit"))
    trade_fee_rate = (actual_exit_fee / (qty * actual_exit)
                      if actual_exit_fee is not None and actual_exit_fee > 0 and actual_exit and qty > 0
                      else fee_rate)
    entry_fee_per_unit = entry_fee / max(qty, 1e-12)
    round_trip_price_cost = entry * (trade_fee_rate + slippage) * 2.0
    be_stop = entry + sign * (entry_fee_per_unit + round_trip_price_cost)
    activated = False
    trailing_active = False
    best_price = entry
    peak_price = entry
    trough_price = entry
    exit_price = None
    exit_ts = None
    exit_reason = "AT_ACTUAL_EXIT_BOUNDARY"
    max_fav = 0.0
    max_adv = 0.0
    for i, bar in enumerate(selected):
        o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
        favorable, adverse = _bar_excursions(direction, entry, h, l)
        max_fav = max(max_fav, favorable)
        max_adv = max(max_adv, adverse)
        if mode == "BE_TRAIL_3STAGE_V1":
            step = live_bot.three_stage_exit_step(
                direction, entry, active_stop, peak_price, trough_price,
                activated, trailing_active, {"open": o, "high": h, "low": l, "close": c}
            )
            active_stop = float(step["stop"])
            peak_price = float(step["peak_price"])
            trough_price = float(step["trough_price"])
            activated = bool(step["be_triggered"])
            trailing_active = bool(step["trailing_active"])
            best_price = peak_price if direction == "LONG" else trough_price
            if step["exit"]:
                exit_price = float(step["fill_reference"])
                exit_ts = bar["_dt"].isoformat()
                exit_reason = str(step["reason"])
                break
            continue

        # Trail is calculated from data completed before this candle; never use
        # this candle's extreme to tighten a stop and test it retroactively.
        if activated and mode in ("BE_AT_1R_ATR1P5", "CURRENT_2R_BE_ATR1P5"):
            atr_prev = rolling_atr(selected, i - 1, atr_period) if i > 0 else None
            if atr_prev and atr_prev > 0:
                trail_candidate = best_price - sign * trail_atr * atr_prev
                active_stop = max(active_stop, be_stop, trail_candidate) if direction == "LONG" else min(active_stop, be_stop, trail_candidate)
        # A gap beyond an already-active stop fills at the adverse open, not at
        # a better theoretical stop price.
        stop_touched = (l <= active_stop) if direction == "LONG" else (h >= active_stop)
        if stop_touched:
            gap = (o <= active_stop) if direction == "LONG" else (o >= active_stop)
            exit_price = o if gap else active_stop
            exit_ts = bar["_dt"].isoformat()
            exit_reason = "PROTECTIVE_STOP" if activated else "INITIAL_STOP"
            break

        target_touched = (h >= target_price) if direction == "LONG" else (l <= target_price)
        if mode.startswith("FIXED_"):
            if target_touched:
                gap = (o >= target_price) if direction == "LONG" else (o <= target_price)
                exit_price = o if gap else target_price
                exit_ts = bar["_dt"].isoformat()
                exit_reason = f"FIXED_{target_r:g}R_TARGET"
                break
        else:
            # Current policy / BE alternative: target arms BE; position remains open.
            if not activated and target_touched:
                activated = True
                active_stop = max(active_stop, be_stop) if direction == "LONG" else min(active_stop, be_stop)
                exit_reason = "BE_ARMED_AT_TARGET"
            if direction == "LONG":
                best_price = max(best_price, h)
            else:
                best_price = min(best_price, l)

    if exit_price is None:
        # If no simulated trigger fired before the recorded close, align the
        # scenario with the actual PAPER exit timestamp/price.
        exit_price = num(trade.get("exit"))
        exit_ts = trade.get("exit_ts")
        reason = "ACTUAL_EXIT_FALLBACK"
        result = _net_result(trade, exit_price, trade_fee_rate, slippage, already_filled=True)
    else:
        reason = exit_reason
        result = _net_result(trade, exit_price, trade_fee_rate, slippage, already_filled=False)
    if result is None:
        return None, "could_not_calculate_net_result"
    result.update({
        "policy": mode, "target_r_used": target_r, "exit_reason": reason, "exit_ts": exit_ts,
        "bars_used": len(selected), "max_favorable_r": max_fav / risk,
        "max_adverse_r": max_adv / risk, "max_favorable_pct": max_fav / entry * 100.0,
        "max_adverse_pct": max_adv / entry * 100.0, "be_activated": bool(activated),
        "trailing_active": bool(trailing_active),
        "data_basis": "captured_15m_OHLC_stop_first_live_3stage" if mode == "BE_TRAIL_3STAGE_V1" else "captured_15m_OHLC_stop_first",
    })
    return result, None


def summarize(rows):
    vals = [float(r["net_pnl_usdt"]) for r in rows]
    gains = sum(x for x in vals if x > 0)
    losses = -sum(x for x in vals if x < 0)
    ordered = sorted(rows, key=lambda x: (str(x.get("entry_ts") or ""), int(x.get("trade_id") or 0)))
    equity = peak = max_dd = 0.0
    for r in ordered:
        equity += float(r["net_pnl_usdt"])
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "trades": len(vals), "wins": sum(1 for x in vals if x > 0),
        "win_rate_pct": sum(1 for x in vals if x > 0) / len(vals) * 100.0 if vals else None,
        "net_pnl_usdt": sum(vals), "avg_pnl_usdt": sum(vals) / len(vals) if vals else None,
        "profit_factor": gains / losses if losses > 0 else (None if gains <= 0 else "INF"),
        "max_drawdown_usdt_from_replay_sequence": max_dd,
    }


def replay_database(db_path, out_dir, fee_rate=DEFAULT_FEE_RATE, slippage=DEFAULT_SLIPPAGE):
    con = sqlite3.connect(str(db_path)); con.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "trades" not in tables or not ({"market_candles", "trade_ohlc_bars"} & tables):
            raise RuntimeError("DB neturi trades arba 15m OHLC lentelės (market_candles / trade_ohlc_bars).")
        trades = [dict(r) for r in con.execute("SELECT * FROM trades WHERE exit_ts IS NOT NULL AND exit_ts<>'' ORDER BY entry_ts,id")]
        all_symbols = sorted({str(t.get("symbol") or "").upper() for t in trades})
        bars_by_symbol = {}
        for symbol in all_symbols:
            merged = {}
            # Use full-universe 15m market history where available, while retaining
            # position-captured bars outside the market_candles retention window.
            if "trade_ohlc_bars" in tables:
                for r in con.execute(
                    "SELECT candle_ts,open,high,low,close FROM trade_ohlc_bars WHERE symbol=? ORDER BY candle_ts", (symbol,)
                ):
                    merged[str(r["candle_ts"])] = dict(r)
            if "market_candles" in tables:
                for r in con.execute(
                    "SELECT candle_ts,open,high,low,close FROM market_candles WHERE symbol=? ORDER BY candle_ts", (symbol,)
                ):
                    merged[str(r["candle_ts"])] = dict(r)
            bars_by_symbol[symbol] = [merged[k] for k in sorted(merged)]
    finally:
        con.close()

    policies = ["FIXED_1R", "FIXED_1.5R", "FIXED_2R", "FIXED_2.5R",
                "BE_AT_1R_ATR1P5", "CURRENT_2R_BE_ATR1P5", "BE_TRAIL_3STAGE_V1"]
    detail_rows=[]; skipped=defaultdict(int); policy_rows=defaultdict(list)
    for trade in trades:
        symbol = str(trade.get("symbol") or "").upper()
        bars = bars_by_symbol.get(symbol, [])
        for policy in policies:
            result, reason = replay_policy(trade, bars, policy, fee_rate, slippage)
            if reason:
                skipped[f"{policy}:{reason}"] += 1
                continue
            row = {"trade_id":trade.get("id"),"symbol":symbol,"direction":trade.get("direction"),
                   "entry_ts":trade.get("entry_ts"),"exit_ts_actual":trade.get("exit_ts"),
                   "actual_pnl_usdt":trade.get("pnl"),"actual_exit_reason":trade.get("reason"),**result}
            detail_rows.append(row); policy_rows[policy].append(row)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database": str(db_path), "closed_trades": len(trades),
        "policies": {policy: summarize(rows) for policy, rows in policy_rows.items()},
        "evaluated_rows": len(detail_rows), "skipped_reasons": dict(skipped),
        "ohlc_bars": sum(len(v) for v in bars_by_symbol.values()),
         "method": "15m OHLC from full-universe market_candles plus position-captured trade_ohlc_bars fallback; first fully post-entry candle only; stop-first on intrabar ambiguity; fees/slippage applied; BE_TRAIL_3STAGE_V1 delegates to the live bot transition function",
        "limitations": [
            "Trades without sufficient stored 15m OHLC are excluded; their MAE/MFE and alternate TP/SL paths are not guessed.",
            "The first fully post-entry candle is used; any candle whose open precedes entry is excluded.",
            "This is a PAPER research replay, not an exchange execution guarantee and not proof of future profitability."
        ]
    }
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    detail_path = out / "trade_management_replay_ohlc.csv"
    summary_path = out / "trade_management_replay_summary.json"
    fields = sorted({k for r in detail_rows for k in r.keys()})
    with detail_path.open("w", newline="", encoding="utf-8-sig") as f:
        if fields:
            w=csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(detail_rows)
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary, detail_path, summary_path


def main():
    p=argparse.ArgumentParser(description="Conservative 15m OHLC PAPER TP/SL replay")
    p.add_argument("--db", required=True, help="PAPER SQLite DB")
    p.add_argument("--out-dir", default="trade_management_replay_ohlc")
    p.add_argument("--fee-rate", type=float, default=DEFAULT_FEE_RATE, help="Per-side fee, default Bybit VIP0 taker rate 0.055 percent")
    p.add_argument("--slippage", type=float, default=DEFAULT_SLIPPAGE, help="Adverse fill slippage per side")
    a=p.parse_args()
    if a.fee_rate < 0 or a.slippage < 0 or a.fee_rate > 0.01 or a.slippage > 0.02:
        p.error("fee-rate/slippage outside sensible range")
    summary, detail, summary_path = replay_database(Path(a.db), Path(a.out_dir), a.fee_rate, a.slippage)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"\nCSV: {detail}\nJSON: {summary_path}")


if __name__ == "__main__":
    main()
