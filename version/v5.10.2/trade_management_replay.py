#!/usr/bin/env python3
"""Replay PAPER trade management using stored market snapshots.

This is an approximate diagnostic, not an OHLC backtest: snapshots are sparse
and do not reveal intrabar stop ordering or executable fills.
"""
import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def replay_trade(trade, snapshots, arm_r=1.0, trail_arm_r=1.5,
                 lock_r=0.2, trail_atr=1.2):
    if not trade.get("entry_ts"):
        return None, "missing_entry_timestamp"
    entry_ts = pd.to_datetime(trade["entry_ts"], utc=True, errors="coerce")
    exit_ts = pd.to_datetime(trade["exit_ts"], utc=True, errors="coerce")
    stop = trade.get("initial_stop")
    if stop is None:
        stop = trade.get("entry_stop")
    if stop is None or pd.isna(stop):
        return None, "missing_initial_stop"
    if pd.isna(entry_ts) or pd.isna(exit_ts):
        return None, "invalid_timestamp"

    s = snapshots[
        (snapshots["symbol"] == trade["symbol"]) &
        (snapshots["dt"] >= entry_ts) &
        (snapshots["dt"] <= exit_ts)
    ].sort_values("dt")
    if s.empty:
        return None, "no_snapshots_during_trade"

    entry = float(trade["entry"])
    initial_stop = float(stop)
    risk = abs(entry - initial_stop)
    if risk <= 0:
        return None, "invalid_initial_risk"

    direction = str(trade.get("direction") or "LONG").upper()
    sign = 1 if direction == "LONG" else -1
    qty = float(trade["qty"])
    actual_exit = float(trade["exit"])
    active_stop = initial_stop
    armed = False
    simulated_exit = actual_exit
    exit_type = "ACTUAL_EXIT"
    peak_r = -1e9

    for _, snap in s.iterrows():
        px = float(snap["price"])
        atr = float(snap["atr"] or 0)
        current_r = (px - entry) * sign / risk
        peak_r = max(peak_r, current_r)

        # A stop installed on a previous snapshot is checked first.
        if armed and ((sign == 1 and px <= active_stop) or
                      (sign == -1 and px >= active_stop)):
            simulated_exit = px
            exit_type = "PROTECTIVE_STOP_ESTIMATED"
            break

        rationale = str(snap.get("rationale") or "")
        match = re.search(r"(\d+)/6 indicators oppose (LONG|SHORT)", rationale)
        opposite_votes = int(match.group(1)) if match and match.group(2) == direction else 0
        rsi = float(snap["rsi"] or 0)
        macd = float(snap["macd_hist"] or 0)
        adx = float(snap["adx"] or 0)
        reversal_momentum = (
            (direction == "SHORT" and macd > 0 and rsi >= 50) or
            (direction == "LONG" and macd < 0 and rsi <= 50)
        )
        favorable = (px - entry) * sign
        if favorable < 0 and adx >= 18 and opposite_votes >= 4 and reversal_momentum:
            simulated_exit = px
            exit_type = "REVERSAL_EXIT_ESTIMATED"
            break

        if current_r >= arm_r:
            armed = True
            if current_r >= trail_arm_r and atr > 0:
                candidate = px - sign * trail_atr * atr
            else:
                candidate = entry + sign * lock_r * risk
            active_stop = (max(active_stop, candidate) if sign == 1
                           else min(active_stop, candidate))

    gross = sign * qty * (simulated_exit - entry)
    entry_fee = float(trade.get("entry_fee") or 0)
    actual_exit_fee = float(trade.get("exit_fee") or 0)
    fee_rate = actual_exit_fee / (qty * actual_exit) if qty * actual_exit else 0
    exit_fee = qty * simulated_exit * fee_rate
    simulated_pnl = gross - entry_fee - exit_fee

    return {
        "trade_id": trade["id"], "symbol": trade["symbol"], "direction": direction,
        "actual_pnl_usdt": float(trade["pnl"]),
        "simulated_pnl_usdt": simulated_pnl,
        "delta_usdt": simulated_pnl - float(trade["pnl"]),
        "peak_r_observed": peak_r, "protection_armed": armed,
        "exit_type": exit_type, "actual_exit": actual_exit,
        "simulated_exit": simulated_exit, "snapshot_count": len(s),
    }, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, help="SQLite PAPER database")
    parser.add_argument("--out-dir", default="trade_management_replay")
    parser.add_argument("--arm-r", type=float, default=1.0)
    parser.add_argument("--trail-arm-r", type=float, default=1.5)
    parser.add_argument("--lock-r", type=float, default=0.2)
    parser.add_argument("--trail-atr", type=float, default=1.2)
    args = parser.parse_args()

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    trades = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY id")]
    snaps = pd.read_sql_query(
        "SELECT ts,symbol,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,"
        "volume_ratio,support_20,resistance_20,position_direction,rationale "
        "FROM market_snapshots ORDER BY ts", con)
    con.close()
    snaps["dt"] = pd.to_datetime(snaps["ts"], utc=True, errors="coerce")

    results, excluded = [], Counter()
    for trade in trades:
        result, reason = replay_trade(
            trade, snaps, args.arm_r, args.trail_arm_r, args.lock_r, args.trail_atr)
        if result:
            results.append(result)
        else:
            excluded[reason] += 1

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "trade_management_replay.csv"
    pd.DataFrame(results).to_csv(csv_path, index=False)

    actual = sum(x["actual_pnl_usdt"] for x in results)
    simulated = sum(x["simulated_pnl_usdt"] for x in results)
    counts = Counter(x["exit_type"] for x in results)
    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "database_trades": len(trades),
        "all_trades_actual_pnl_usdt": sum(float(t.get("pnl") or 0) for t in trades),
        "analyzable_trades": len(results),
        "excluded_trades": dict(excluded),
        "settings": {"arm_r": args.arm_r, "trail_arm_r": args.trail_arm_r,
                     "lock_r": args.lock_r, "trail_atr": args.trail_atr},
        "analyzable_actual_pnl_usdt": actual,
        "analyzable_simulated_pnl_usdt": simulated,
        "estimated_delta_usdt": simulated - actual,
        "exit_types": dict(counts),
        "warning": "Snapshot-based estimate only; not an OHLC/intrabar backtest and not a profitability guarantee."
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
