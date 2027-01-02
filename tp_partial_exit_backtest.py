#!/usr/bin/env python3
"""Read-only comparison of partial take-profit variants on saved PAPER observations.

Scenarios:
  A: 2R milestone, no partial close, remaining 100% moves to fee-adjusted BE + ATR trail
  B: close 25% at 2R, remaining 75% moves to fee-adjusted BE + ATR trail
  C: close 50% at 2R, remaining 50% moves to fee-adjusted BE + ATR trail
  D: close 25% at 2.5R, remaining 75% moves to fee-adjusted BE + ATR trail

Uses only timestamped prices persisted in decisions and market_snapshots.
SQLite is opened read-only. No bot files, .env, service, settings or DB records are changed.
"""
from __future__ import annotations

import argparse
import csv
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FEE_DEFAULT = 0.00055
SLIPPAGE_DEFAULT = 0.0002
TRAIL_ATR_DEFAULT = 1.5


def parse_ts(value: Any) -> float:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def load_trades(con: sqlite3.Connection) -> tuple[list[dict[str, Any]], list[str]]:
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "trades" not in tables or "decisions" not in tables or "market_snapshots" not in tables:
        raise RuntimeError("DB turi turėti trades, decisions ir market_snapshots lenteles.")
    cols = {r[1] for r in con.execute("PRAGMA table_info(trades)")}
    required = {"id", "symbol", "entry_ts", "exit_ts", "entry", "exit", "qty", "pnl",
                "reason", "direction", "initial_stop", "margin"}
    missing = required - cols
    if missing:
        raise RuntimeError("trades lentelėje trūksta stulpelių: " + ", ".join(sorted(missing)))

    trades: list[dict[str, Any]] = []
    warnings: list[str] = []
    for raw in con.execute("SELECT * FROM trades ORDER BY id"):
        t = dict(raw)
        fields = ("entry_ts", "exit_ts", "entry", "exit", "qty", "pnl", "initial_stop", "margin")
        if any(t.get(k) in (None, "") for k in fields):
            warnings.append(f"Trade {t.get('id')}: trūksta timestamp / entry / exit / qty / pnl / initial_stop / margin; praleistas.")
            continue
        try:
            t["direction"] = str(t.get("direction") or "LONG").upper()
            if t["direction"] not in ("LONG", "SHORT"):
                raise ValueError("nežinoma kryptis")
            for k in ("entry", "exit", "qty", "pnl", "initial_stop", "margin"):
                t[k] = float(t[k])
                if not math.isfinite(t[k]):
                    raise ValueError(f"{k} nėra baigtinis skaičius")
            t["entry_fee"] = float(t.get("entry_fee") or 0.0)
            if t["qty"] <= 0 or t["entry"] <= 0 or t["margin"] <= 0:
                raise ValueError("qty, entry ir margin turi būti teigiami")
            if abs(t["entry"] - t["initial_stop"]) <= 0:
                raise ValueError("initial_stop sutampa su entry")
            t["entry_epoch"] = parse_ts(t["entry_ts"])
            t["exit_epoch"] = parse_ts(t["exit_ts"])
            if t["exit_epoch"] <= t["entry_epoch"]:
                raise ValueError("exit_ts turi būti vėlesnis už entry_ts")
            trades.append(t)
        except Exception as exc:
            warnings.append(f"Trade {t.get('id')}: {exc}; praleistas.")
    return trades, warnings


def observations_for(con: sqlite3.Connection, trade: dict[str, Any]) -> list[dict[str, Any]]:
    symbol = str(trade["symbol"]).upper()
    start, end = trade["entry_ts"], trade["exit_ts"]
    rows: list[dict[str, Any]] = []
    for r in con.execute(
        "SELECT ts, price FROM decisions WHERE symbol=? AND ts>=? AND ts<=? AND price IS NOT NULL ORDER BY ts",
        (symbol, start, end),
    ):
        try:
            rows.append({"ts": r["ts"], "epoch": parse_ts(r["ts"]), "price": float(r["price"]),
                         "atr": None, "source": "decision"})
        except Exception:
            continue
    for r in con.execute(
        "SELECT ts, price, atr FROM market_snapshots WHERE symbol=? AND ts>=? AND ts<=? AND price IS NOT NULL ORDER BY ts",
        (symbol, start, end),
    ):
        try:
            rows.append({"ts": r["ts"], "epoch": parse_ts(r["ts"]), "price": float(r["price"]),
                         "atr": float(r["atr"]) if r["atr"] is not None else None, "source": "snapshot"})
        except Exception:
            continue
    rows.append({"ts": trade["exit_ts"], "epoch": trade["exit_epoch"], "price": trade["exit"],
                 "atr": None, "source": "actual_exit"})
    priority = {"decision": 0, "snapshot": 1, "actual_exit": 2}
    rows.sort(key=lambda x: (x["epoch"], priority[x["source"]]))
    # Collapse exact duplicate observations by timestamp/source/price to avoid double-processing noise.
    dedup: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for row in rows:
        key = (row["ts"], row["source"], row["price"], row["atr"])
        if key not in seen:
            seen.add(key)
            dedup.append(row)
    return dedup


def adjusted_be(direction: str, entry: float, qty: float, entry_fee: float,
                fee_rate: float, slippage: float) -> float:
    if direction == "LONG":
        return (entry + entry_fee / qty) / ((1.0 - slippage) * (1.0 - fee_rate))
    return (entry - entry_fee / qty) / ((1.0 + slippage) * (1.0 + fee_rate))


def exit_pnl(direction: str, entry: float, qty: float, entry_fee: float,
             reference_price: float, fee_rate: float, slippage: float) -> tuple[float, float]:
    sign = 1.0 if direction == "LONG" else -1.0
    fill = reference_price * (1.0 - slippage if sign > 0 else 1.0 + slippage)
    gross = sign * qty * (fill - entry)
    exit_fee = qty * fill * fee_rate
    return gross - entry_fee - exit_fee, fill


def simulate(trade: dict[str, Any], observations: list[dict[str, Any]], target_r: float,
             partial_fraction: float, fee_rate: float, slippage: float,
             trail_atr: float) -> dict[str, Any]:
    direction = trade["direction"]
    sign = 1 if direction == "LONG" else -1
    entry, initial_stop, total_qty = trade["entry"], trade["initial_stop"], trade["qty"]
    target = entry + sign * abs(entry - initial_stop) * target_r
    remaining_qty = total_qty
    remaining_entry_fee = trade["entry_fee"]
    stop = initial_stop
    tp_active = False
    partial_realized = 0.0
    partial_fill = None
    partial_time = ""
    exit_type = "MTM_END"
    exit_time = trade["exit_ts"]
    exit_reference = trade["exit"]
    trail_updates = 0

    for obs in observations:
        price = obs["price"]
        stop_hit = price <= stop if sign > 0 else price >= stop
        if stop_hit:
            exit_type = "TRAILING_STOP" if tp_active else "INITIAL_SL"
            exit_time = obs["ts"]
            exit_reference = stop
            break

        target_hit = price >= target if sign > 0 else price <= target
        if not tp_active and target_hit:
            tp_active = True
            partial_time = obs["ts"]
            close_qty = total_qty * partial_fraction
            if close_qty > 0:
                allocated_entry_fee = trade["entry_fee"] * partial_fraction
                partial_pnl, partial_fill = exit_pnl(
                    direction, entry, close_qty, allocated_entry_fee,
                    target, fee_rate, slippage,
                )
                partial_realized += partial_pnl
                remaining_qty = total_qty - close_qty
                remaining_entry_fee = trade["entry_fee"] - allocated_entry_fee
            # Remaining runner gets its own fee-adjusted break-even stop.
            if remaining_qty > 0:
                be = adjusted_be(direction, entry, remaining_qty, remaining_entry_fee, fee_rate, slippage)
                stop = max(stop, be) if sign > 0 else min(stop, be)

        if tp_active and remaining_qty > 0 and obs["source"] == "snapshot":
            atr = obs.get("atr")
            if atr is not None and atr > 0:
                candidate = price - trail_atr * atr if sign > 0 else price + trail_atr * atr
                min_step = max(atr * 0.05, abs(stop) * 1e-8)
                if sign > 0 and candidate > stop + min_step:
                    stop = candidate
                    trail_updates += 1
                elif sign < 0 and candidate < stop - min_step:
                    stop = candidate
                    trail_updates += 1

    runner_pnl, runner_fill = exit_pnl(
        direction, entry, remaining_qty, remaining_entry_fee,
        exit_reference, fee_rate, slippage,
    )
    total_pnl = partial_realized + runner_pnl
    initial_risk_usdt = total_qty * abs(entry - initial_stop)
    return {
        "trade_id": trade["id"],
        "symbol": trade["symbol"],
        "direction": direction,
        "scenario": "",
        "target_R": target_r,
        "target_price": target,
        "partial_close_pct": round(partial_fraction * 100, 1),
        "actual_reason": trade.get("reason", ""),
        "actual_net_pnl_usdt": trade["pnl"],
        "sim_exit_type": exit_type,
        "sim_exit_time": exit_time,
        "partial_take_time": partial_time,
        "partial_take_fill": partial_fill,
        "partial_realized_pnl_usdt": round(partial_realized, 6),
        "runner_exit_reference": exit_reference,
        "runner_exit_fill": round(runner_fill, 10),
        "runner_net_pnl_usdt": round(runner_pnl, 6),
        "sim_net_pnl_usdt": round(total_pnl, 6),
        "sim_R": round(total_pnl / initial_risk_usdt, 4) if initial_risk_usdt else None,
        "tp_activated": int(tp_active),
        "trail_updates": trail_updates,
        "observation_points": len(observations),
        "remaining_qty_at_horizon": round(remaining_qty, 10) if exit_type == "MTM_END" else 0.0,
    }


def summarize(rows: list[dict[str, Any]], scenario: str, direction: str) -> dict[str, Any]:
    subset = [r for r in rows if r["scenario"] == scenario and (direction == "ALL" or r["direction"] == direction)]
    pnls = [float(r["sim_net_pnl_usdt"]) for r in subset]
    gains = sum(p for p in pnls if p > 0)
    losses = -sum(p for p in pnls if p < 0)
    return {
        "scenario": scenario,
        "direction": direction,
        "trades": len(subset),
        "tp_activated": sum(r["tp_activated"] for r in subset),
        "initial_sl_exits": sum(r["sim_exit_type"] == "INITIAL_SL" for r in subset),
        "trailing_exits": sum(r["sim_exit_type"] == "TRAILING_STOP" for r in subset),
        "marked_at_actual_exit_horizon": sum(r["sim_exit_type"] == "MTM_END" for r in subset),
        "partial_closes": sum(bool(r["partial_take_time"]) and r["partial_close_pct"] > 0 for r in subset),
        "win_rate_pct": round(sum(p > 0 for p in pnls) / len(pnls) * 100, 1) if pnls else 0.0,
        "net_pnl_usdt": round(sum(pnls), 2),
        "gross_profit_usdt": round(gains, 2),
        "gross_loss_usdt": round(losses, 2),
        "profit_factor": round(gains / losses, 3) if losses else ("INF" if gains else 0.0),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only partial take-profit scenario test")
    parser.add_argument("--db", default=str(Path.home() / "autotrading" / "current" / "paper_trading.sqlite3"))
    parser.add_argument("--out-dir", default=str(Path.home() / "autotrading"))
    parser.add_argument("--fee-rate", type=float, default=FEE_DEFAULT, help="Taker fee fraction; default 0.00055")
    parser.add_argument("--slippage", type=float, default=SLIPPAGE_DEFAULT, help="Slippage fraction; default 0.0002")
    parser.add_argument("--trail-atr", type=float, default=TRAIL_ATR_DEFAULT)
    args = parser.parse_args()
    if not (0 <= args.fee_rate < 0.02 and 0 <= args.slippage < 0.02 and 0.1 <= args.trail_atr <= 5):
        raise SystemExit("Neteisingi fee/slippage/trail-ATR parametrai")

    db = Path(args.db).expanduser()
    if not db.is_file():
        raise SystemExit(f"DB failas nerastas: {db}")
    uri = f"file:{db.resolve().as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        trades, warnings = load_trades(con)
        if not trades:
            raise SystemExit("Nerasta tinkamų sandorių su initial_stop ir laiko žymomis.")
        print(f"DB: {db}")
        print(f"Tinkami sandoriai: {len(trades)}; praleista: {len(warnings)}")
        print("DB atidaryta tik skaitymui. Botas, .env ir nustatymai nekeičiami.")
        print(f"Fee={args.fee_rate:.5%}; slippage={args.slippage:.4%}; ATR trail={args.trail_atr}x")

        scenarios = [
            ("A_BASE_2R", 2.0, 0.00),
            ("B_25PCT_AT_2R", 2.0, 0.25),
            ("C_50PCT_AT_2R", 2.0, 0.50),
            ("D_25PCT_AT_2_5R", 2.5, 0.25),
        ]
        details: list[dict[str, Any]] = []
        for t in trades:
            obs = observations_for(con, t)
            if len(obs) < 3:
                warnings.append(f"Trade {t['id']} {t['symbol']}: tik {len(obs)} stebėjimo taškai; rezultatas labai ribotas.")
            if not obs:
                warnings.append(f"Trade {t['id']} {t['symbol']}: nėra stebėjimo taškų; praleistas scenarijų skaičiavimas.")
                continue
            for name, r_mult, fraction in scenarios:
                result = simulate(t, obs, r_mult, fraction, args.fee_rate, args.slippage, args.trail_atr)
                result["scenario"] = name
                details.append(result)

        summary: list[dict[str, Any]] = []
        for name, _, _ in scenarios:
            for direction in ("ALL", "LONG", "SHORT"):
                summary.append(summarize(details, name, direction))

        out = Path(args.out_dir).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        summary_path = out / "tp_partial_summary.csv"
        detail_path = out / "tp_partial_trades.csv"
        warning_path = out / "tp_partial_warnings.txt"
        with summary_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
            w.writeheader(); w.writerows(summary)
        with detail_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(details[0].keys()))
            w.writeheader(); w.writerows(details)
        with warning_path.open("w", encoding="utf-8") as f:
            f.write("PARTIAL TP OBSERVED-PRICE TEST LIMITATIONS\n")
            f.write("=========================================\n")
            f.write(f"DB: {db}\nTrades tested: {len(trades)}\nScenario rows: {len(details)}\n")
            f.write(f"Fee={args.fee_rate}; slippage={args.slippage}; ATR trail={args.trail_atr}\n\n")
            f.write("\n".join(warnings) if warnings else "No missing-field warnings.")
            f.write("\n\nLimitations: sparse decisions/market_snapshots can miss price touches between observations; "
                    "the counterfactual is stopped at each trade's actual exit timestamp; historical AI exits "
                    "and Mark Price liquidation are not fully reconstructed. Partial entry fee is allocated "
                    "pro-rata; residual runner is marked/exited at the same horizon.")

        print("\n=== PARTIAL TP RESULTS ===")
        for row in summary:
            if row["direction"] == "ALL":
                print(f"{row['scenario']:18s} trades={row['trades']:2} TP={row['tp_activated']:2} "
                      f"partial={row['partial_closes']:2} SL={row['initial_sl_exits']:2} "
                      f"trail={row['trailing_exits']:2} MTM={row['marked_at_actual_exit_horizon']:2} "
                      f"P/L={row['net_pnl_usdt']:+.2f} USDT PF={row['profit_factor']}")
        print("\nAtaskaitos:")
        print(summary_path); print(detail_path); print(warning_path)
        print("\nSvarbu: tik stebėtų DB kainų taškų retrospektyvus PAPER tyrimas, ne tick-level simuliacija.")
        return 0
    finally:
        con.close()

if __name__ == "__main__":
    raise SystemExit(main())
