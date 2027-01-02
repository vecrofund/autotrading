#!/usr/bin/env python3
"""Read-only TP sensitivity replay for AutoTrading PAPER trades.

Reads closed trades from SQLite in read-only mode, downloads public Bybit
Linear 1m OHLC and 15m OHLC data, and replays TP-milestone + BE + ATR-trailing
variants. It does NOT modify the trading DB, bot code, .env, or services.

Scenarios: 2R, 2.5R, 3R, 4R, and net ROI targets of 30%, 40%, 50% of margin.
Within a 1m candle where both the active stop and target are touched, stop-first
is used (conservative). After the common historical exit time, any still-open
counterfactual is marked to market, not counted as a closed trade.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

API_BASE = "https://api.bybit.com"
FEE_DEFAULT = 0.00055
SLIPPAGE_DEFAULT = 0.0002
TRAIL_ATR_DEFAULT = 1.5
PAGE_LIMIT = 1000


@dataclass
class Candle:
    start_ms: int
    open: float
    high: float
    low: float
    close: float
    close_ms: int
    atr: float | None = None


def to_ms(value: str) -> int:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def get_db_trades(db_path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    if not db_path.is_file():
        raise FileNotFoundError(f"DB failas nerastas: {db_path}")
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "trades" not in tables:
            raise RuntimeError("DB nėra trades lentelės")
        cols = {r[1] for r in con.execute("PRAGMA table_info(trades)")}
        required = {"id", "symbol", "entry_ts", "exit_ts", "entry", "exit", "qty", "pnl", "reason", "direction", "initial_stop", "margin"}
        missing = required - cols
        if missing:
            raise RuntimeError("trades lentelėje trūksta stulpelių: " + ", ".join(sorted(missing)))
        rows = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY id")]
        warnings = []
        good = []
        for r in rows:
            try:
                if not r.get("entry_ts") or not r.get("exit_ts"):
                    raise ValueError("nėra entry_ts / exit_ts")
                for k in ("entry", "exit", "qty", "pnl", "initial_stop", "margin"):
                    if r.get(k) is None or not math.isfinite(float(r[k])):
                        raise ValueError(f"nėra tinkamos {k} reikšmės")
                if float(r["qty"]) <= 0 or float(r["entry"]) <= 0 or float(r["margin"]) <= 0:
                    raise ValueError("qty, entry arba margin <= 0")
                if abs(float(r["entry"]) - float(r["initial_stop"])) <= 0:
                    raise ValueError("initial_stop sutampa su entry")
                r["direction"] = str(r.get("direction") or "LONG").upper()
                if r["direction"] not in ("LONG", "SHORT"):
                    raise ValueError("nežinoma kryptis")
                r["entry_ms"] = to_ms(r["entry_ts"])
                r["exit_ms"] = to_ms(r["exit_ts"])
                if r["exit_ms"] <= r["entry_ms"]:
                    raise ValueError("exit_ts ne vėlesnis už entry_ts")
                r["entry"] = float(r["entry"])
                r["exit"] = float(r["exit"])
                r["qty"] = float(r["qty"])
                r["pnl"] = float(r["pnl"])
                r["initial_stop"] = float(r["initial_stop"])
                r["margin"] = float(r["margin"])
                r["entry_fee"] = float(r.get("entry_fee") or 0.0)
                good.append(r)
            except Exception as exc:
                warnings.append(f"Trade ID {r.get('id', '?')} praleistas: {exc}")
        return good, warnings
    finally:
        con.close()


def fetch_klines(session: requests.Session, symbol: str, interval: str,
                 start_ms: int, end_ms: int, interval_ms: int) -> list[Candle]:
    """Fetch all Bybit V5 linear klines for a time window with 1000-row paging."""
    cursor = max(0, start_ms)
    all_rows: dict[int, Candle] = {}
    while cursor <= end_ms:
        page_end = min(end_ms, cursor + interval_ms * (PAGE_LIMIT - 1))
        params = {
            "category": "linear", "symbol": symbol, "interval": interval,
            "start": cursor, "end": page_end, "limit": PAGE_LIMIT,
        }
        last_error = None
        payload = None
        for attempt in range(4):
            try:
                response = session.get(API_BASE + "/v5/market/kline", params=params, timeout=20)
                response.raise_for_status()
                payload = response.json()
                if int(payload.get("retCode", -1)) != 0:
                    raise RuntimeError(f"Bybit retCode={payload.get('retCode')}: {payload.get('retMsg')}")
                break
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    time.sleep(0.5 * (attempt + 1))
        if payload is None:
            raise RuntimeError(f"Bybit API klaida {symbol} interval={interval}: {last_error}")
        raw = payload.get("result", {}).get("list", []) or []
        if not raw:
            cursor = page_end + 1
            continue
        max_seen = cursor - interval_ms
        for item in raw:
            try:
                ts = int(item[0])
                o, h, l, close = map(float, item[1:5])
                if ts < start_ms or ts > end_ms:
                    continue
                all_rows[ts] = Candle(ts, o, h, l, close, ts + interval_ms - 1)
                max_seen = max(max_seen, ts)
            except Exception:
                continue
        if max_seen < cursor:
            cursor = page_end + 1
        else:
            cursor = max_seen + interval_ms
        time.sleep(0.12)
    return [all_rows[k] for k in sorted(all_rows)]


def add_atr(candles: list[Candle], period: int = 14) -> None:
    prev_close = None
    atr = None
    alpha = 1.0 / period
    for c in candles:
        tr = c.high - c.low
        if prev_close is not None:
            tr = max(tr, abs(c.high - prev_close), abs(c.low - prev_close))
        atr = tr if atr is None else (1 - alpha) * atr + alpha * tr
        c.atr = atr
        prev_close = c.close


def fee_adjusted_be(direction: str, entry: float, qty: float, entry_fee: float,
                    fee_rate: float, slippage: float) -> float:
    if direction == "LONG":
        return (entry + entry_fee / qty) / ((1 - slippage) * (1 - fee_rate))
    return (entry - entry_fee / qty) / ((1 + slippage) * (1 + fee_rate))


def target_from_r(entry: float, stop: float, direction: str, r_multiple: float) -> float:
    sign = 1.0 if direction == "LONG" else -1.0
    return entry + sign * abs(entry - stop) * r_multiple


def target_from_net_margin_roi(trade: dict[str, Any], roi_pct: float,
                                fee_rate: float, slippage: float) -> tuple[float, float]:
    """Find target price for requested net P/L as % of margin, including taker fees/slippage."""
    q, entry, margin = trade["qty"], trade["entry"], trade["margin"]
    entry_fee = trade["entry_fee"]
    goal = margin * roi_pct / 100.0
    if trade["direction"] == "LONG":
        # net = q*fill*(1-fee) - q*entry - entry_fee; fill = target*(1-slip)
        fill = (goal + entry_fee + q * entry) / (q * (1 - fee_rate))
        target = fill / (1 - slippage)
    else:
        # net = q*entry - q*fill*(1+fee) - entry_fee; fill = target*(1+slip)
        fill = (q * entry - entry_fee - goal) / (q * (1 + fee_rate))
        target = fill / (1 + slippage)
    risk_px = abs(entry - trade["initial_stop"])
    r_eq = ((target - entry) if trade["direction"] == "LONG" else (entry - target)) / risk_px
    if r_eq <= 0:
        raise ValueError(f"ROI {roi_pct}% net target does not lie in profitable direction")
    return target, r_eq


def exit_pnl(trade: dict[str, Any], reference_price: float,
             fee_rate: float, slippage: float) -> tuple[float, float]:
    sign = 1.0 if trade["direction"] == "LONG" else -1.0
    fill = reference_price * (1 - slippage if sign > 0 else 1 + slippage)
    gross = sign * trade["qty"] * (fill - trade["entry"])
    exit_fee = trade["qty"] * fill * fee_rate
    return gross - trade["entry_fee"] - exit_fee, fill


def mark_to_market_pnl(trade: dict[str, Any], mark: float, fee_rate: float) -> float:
    sign = 1.0 if trade["direction"] == "LONG" else -1.0
    gross = sign * trade["qty"] * (mark - trade["entry"])
    estimated_exit_fee = trade["qty"] * mark * fee_rate
    return gross - trade["entry_fee"] - estimated_exit_fee


def simulate_trade(trade: dict[str, Any], one_min: list[Candle], fifteen: list[Candle],
                   target_price: float, fee_rate: float, slippage: float,
                   trail_atr_mult: float) -> dict[str, Any]:
    sign = 1 if trade["direction"] == "LONG" else -1
    stop = trade["initial_stop"]
    tp_active = False
    ambiguous_bars = 0
    tp_time = ""
    exit_time = ""
    exit_reason = "MTM_END"
    exit_reference = trade["exit"]
    last_trail_close = -1
    # Only use 1m candles that start on/after the first complete minute after entry,
    # so the entry-containing candle cannot leak pre-entry highs/lows into the replay.
    entry_ms = trade["entry_ms"]
    first_bar_ms = ((entry_ms + 59999) // 60000) * 60000
    end_ms = trade["exit_ms"]
    # Skip ATR candles whose close occurred before the trade entry. Their ATR
    # values are retained as warm-up context, but their prices must never move
    # this trade's trailing stop (look-ahead / pre-entry contamination).
    fifteen_idx = 0
    while fifteen_idx < len(fifteen) and fifteen[fifteen_idx].close_ms <= entry_ms:
        fifteen_idx += 1
    last_trail_close = entry_ms
    processed = 0
    for bar in one_min:
        if bar.start_ms < first_bar_ms or bar.close_ms > end_ms:
            continue
        processed += 1
        stop_hit = (bar.low <= stop) if sign > 0 else (bar.high >= stop)
        target_hit = (bar.high >= target_price) if sign > 0 else (bar.low <= target_price)
        if not tp_active:
            if stop_hit and target_hit:
                ambiguous_bars += 1
                # Conservative path: assume adverse stop happened before target activation.
                if sign > 0:
                    exit_reference = bar.open if bar.open < stop else stop
                else:
                    exit_reference = bar.open if bar.open > stop else stop
                exit_reason = "SL_AMBIGUOUS_STOP_FIRST"
                exit_time = datetime.fromtimestamp(bar.start_ms / 1000, timezone.utc).isoformat()
                break
            if stop_hit:
                if sign > 0:
                    exit_reference = bar.open if bar.open < stop else stop
                else:
                    exit_reference = bar.open if bar.open > stop else stop
                exit_reason = "INITIAL_SL"
                exit_time = datetime.fromtimestamp(bar.start_ms / 1000, timezone.utc).isoformat()
                break
            if target_hit:
                tp_active = True
                tp_time = datetime.fromtimestamp(bar.start_ms / 1000, timezone.utc).isoformat()
                be = fee_adjusted_be(trade["direction"], trade["entry"], trade["qty"],
                                     trade["entry_fee"], fee_rate, slippage)
                stop = max(stop, be) if sign > 0 else min(stop, be)
                # If both the target and the newly activated BE stop lie inside this
                # same candle, intraminute order is unknown. Use conservative BE exit.
                be_hit_same_bar = (bar.low <= stop) if sign > 0 else (bar.high >= stop)
                if be_hit_same_bar:
                    ambiguous_bars += 1
                    exit_reference = stop
                    exit_reason = "BE_SAME_BAR_AMBIGUOUS"
                    exit_time = datetime.fromtimestamp(bar.start_ms / 1000, timezone.utc).isoformat()
                    break
        else:
            if stop_hit:
                if sign > 0:
                    exit_reference = bar.open if bar.open < stop else stop
                else:
                    exit_reference = bar.open if bar.open > stop else stop
                exit_reason = "ATR_TRAILING_STOP"
                exit_time = datetime.fromtimestamp(bar.start_ms / 1000, timezone.utc).isoformat()
                break

        # At each completed 15m boundary, tighten the post-TP ATR trail using
        # the same ATR(14) formula / 1.5 ATR multiplier as the PAPER engine.
        bar_end = bar.start_ms + 60000
        while fifteen_idx < len(fifteen) and fifteen[fifteen_idx].close_ms <= bar_end:
            f = fifteen[fifteen_idx]
            fifteen_idx += 1
            if f.close_ms <= last_trail_close:
                continue
            last_trail_close = f.close_ms
            if tp_active and f.atr is not None and f.atr > 0:
                candidate = f.close - trail_atr_mult * f.atr if sign > 0 else f.close + trail_atr_mult * f.atr
                min_step = max(f.atr * 0.05, abs(stop) * 1e-8)
                if sign > 0 and candidate > stop + min_step:
                    stop = candidate
                elif sign < 0 and candidate < stop - min_step:
                    stop = candidate
    else:
        exit_time = trade["exit_ts"]

    if exit_reason == "MTM_END":
        pnl = mark_to_market_pnl(trade, exit_reference, fee_rate)
        fill = exit_reference
    else:
        pnl, fill = exit_pnl(trade, exit_reference, fee_rate, slippage)
    risk_usdt = trade["qty"] * abs(trade["entry"] - trade["initial_stop"])
    return {
        "sim_exit_type": exit_reason,
        "sim_exit_time": exit_time,
        "sim_exit_price": fill,
        "sim_net_pnl": pnl,
        "sim_R": pnl / risk_usdt if risk_usdt else None,
        "tp_activated": int(tp_active),
        "tp_time": tp_time,
        "ambiguous_1m_bars": ambiguous_bars,
        "processed_1m_bars": processed,
    }


def scenario_metrics(rows: list[dict[str, Any]], scenario: str, target_desc: str) -> dict[str, Any]:
    pnls = [float(r["sim_net_pnl"]) for r in rows]
    wins = [p for p in pnls if p > 0]
    losses = [-p for p in pnls if p < 0]
    closed = [r for r in rows if r["sim_exit_type"] != "MTM_END"]
    closed_wins = sum(float(r["sim_net_pnl"]) > 0 for r in closed)
    closed_losses = sum(float(r["sim_net_pnl"]) < 0 for r in closed)
    pf = sum(wins) / sum(losses) if sum(losses) > 0 else (float("inf") if sum(wins) else 0.0)
    return {
        "scenario": scenario,
        "target_rule": target_desc,
        "trades": len(rows),
        "tp_activated": sum(int(r["tp_activated"]) for r in rows),
        "initial_sl_exits": sum(r["sim_exit_type"] in ("INITIAL_SL", "SL_AMBIGUOUS_STOP_FIRST") for r in rows),
        "trailing_be_exits": sum(r["sim_exit_type"] in ("ATR_TRAILING_STOP", "BE_SAME_BAR_AMBIGUOUS") for r in rows),
        "marked_open_at_horizon": sum(r["sim_exit_type"] == "MTM_END" for r in rows),
        "closed_trades": len(closed),
        "closed_win_rate_pct": round(closed_wins / len(closed) * 100, 1) if closed else 0.0,
        "closed_wins": closed_wins,
        "closed_losses": closed_losses,
        "net_pnl_including_mtm_usdt": round(sum(pnls), 4),
        "gross_profit_usdt": round(sum(wins), 4),
        "gross_loss_usdt": round(sum(losses), 4),
        "profit_factor_including_mtm": round(pf, 3),
        "ambiguous_1m_bars": sum(int(r["ambiguous_1m_bars"]) for r in rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only TP sensitivity replay using Bybit 1m/15m OHLC.")
    ap.add_argument("--db", default=str(Path.home() / "autotrading" / "current" / "paper_trading.sqlite3"))
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--fee-rate", type=float, default=FEE_DEFAULT,
                    help="Taker fee as fraction; default 0.00055 (0.055%%).")
    ap.add_argument("--slippage", type=float, default=SLIPPAGE_DEFAULT,
                    help="Slippage as fraction; default 0.0002 (0.02%%).")
    ap.add_argument("--trail-atr", type=float, default=TRAIL_ATR_DEFAULT)
    ap.add_argument("--min-bars", type=int, default=5,
                    help="Minimum 1m candles per trade; lower coverage is flagged.")
    args = ap.parse_args()

    if not (0 <= args.fee_rate < 0.02 and 0 <= args.slippage < 0.02 and 0.1 <= args.trail_atr <= 5):
        raise SystemExit("Neteisingi fee/slippage/trail-ATR parametrai")
    db_path = Path(args.db).expanduser()
    out_dir = Path(args.out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    trades, warnings = get_db_trades(db_path)
    if not trades:
        raise SystemExit("Nėra uždarytų sandorių su entry_ts, initial_stop, qty ir margin. Įkelk naujesnę DB arba patikrink DB kelią.")

    print(f"DB: {db_path}")
    print(f"Tinkami sandoriai: {len(trades)}; praleista įrašų: {len(warnings)}")
    print("Atsisiunčiami vieši Bybit Linear 1m ir 15m OHLC duomenys. DB ir boto failai nekeičiami.")

    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for t in trades:
        by_symbol.setdefault(str(t["symbol"]).upper(), []).append(t)

    session = requests.Session()
    session.headers.update({"User-Agent": "AutoTrading-PAPER-TP-Sensitivity/1.0"})
    all_summaries: list[dict[str, Any]] = []
    all_detail: list[dict[str, Any]] = []
    data_warnings: list[str] = list(warnings)

    r_scenarios = [(f"{r:g}R", target_from_r) for r in (2.0, 2.5, 3.0, 4.0)]
    roi_scenarios = [30.0, 40.0, 50.0]

    for symbol, symbol_trades in sorted(by_symbol.items()):
        start_entry = min(t["entry_ms"] for t in symbol_trades)
        end_exit = max(t["exit_ms"] for t in symbol_trades)
        start_1m = (start_entry // 60000) * 60000
        start_15m = max(0, start_entry - 120 * 15 * 60000)
        end_15m = end_exit + 15 * 60000
        print(f"  {symbol}: 1m/15m istorija...", flush=True)
        try:
            one_min = fetch_klines(session, symbol, "1", start_1m, end_exit, 60000)
            fifteen = fetch_klines(session, symbol, "15", start_15m, end_15m, 900000)
            if not one_min or not fifteen:
                raise RuntimeError("Bybit negrąžino pakankamai žvakių")
            add_atr(fifteen)
        except Exception as exc:
            data_warnings.append(f"{symbol}: nepavyko gauti OHLC duomenų: {exc}")
            continue

        for t in symbol_trades:
            trade_bars = [b for b in one_min if b.start_ms >= ((t["entry_ms"] + 59999) // 60000) * 60000 and b.close_ms <= t["exit_ms"]]
            atr_bars = [b for b in fifteen if b.close_ms <= t["exit_ms"]]
            if len(trade_bars) < args.min_bars:
                data_warnings.append(f"Trade ID {t['id']} {symbol}: tik {len(trade_bars)} pilnų 1m žvakių; mažas padengimas")
            if not trade_bars:
                continue
            # ATR is precomputed with warm-up bars; replay only ATR bars closing after entry.
            trade_detail = {
                "trade_id": t["id"], "symbol": symbol, "direction": t["direction"],
                "actual_reason": t.get("reason", ""), "actual_net_pnl_usdt": t["pnl"],
                "entry_ts": t["entry_ts"], "exit_ts": t["exit_ts"],
                "entry": t["entry"], "actual_exit": t["exit"], "initial_stop": t["initial_stop"],
                "qty": t["qty"], "margin_usdt": t["margin"], "leverage": t.get("leverage", ""),
                "risk_usdt": t["qty"] * abs(t["entry"] - t["initial_stop"]),
                "1m_bars": len(trade_bars),
            }
            scenarios: list[tuple[str, str, float, float]] = []
            for label, fn in r_scenarios:
                r_mult = float(label[:-1])
                scenarios.append((label, label, target_from_r(t["entry"], t["initial_stop"], t["direction"], r_mult), r_mult))
            for roi in roi_scenarios:
                try:
                    target, req_r = target_from_net_margin_roi(t, roi, args.fee_rate, args.slippage)
                    scenarios.append((f"ROI {roi:.0f}%", f"{roi:.0f}% net ROI nuo maržos; {req_r:.2f}R šiam sandoriui", target, req_r))
                except Exception as exc:
                    data_warnings.append(f"Trade ID {t['id']} {symbol}: ROI {roi:.0f}% target invalid: {exc}")
            for scenario, desc, target, req_r in scenarios:
                sim = simulate_trade(t, trade_bars, atr_bars, target, args.fee_rate, args.slippage, args.trail_atr)
                row = {
                    "trade_id": t["id"], "symbol": symbol, "direction": t["direction"],
                    "scenario": scenario, "target_price": target, "required_R": round(req_r, 4),
                    "target_rule": desc, "actual_reason": t.get("reason", ""),
                    "actual_net_pnl_usdt": round(t["pnl"], 4),
                    **sim,
                }
                all_detail.append(row)
                trade_detail[f"{scenario}_pnl"] = round(sim["sim_net_pnl"], 4)
                trade_detail[f"{scenario}_exit"] = sim["sim_exit_type"]
        print(f"    gauta {len(one_min)} x 1m ir {len(fifteen)} x 15m žvakių", flush=True)

    for scenario in ["2R", "2.5R", "3R", "4R", "ROI 30%", "ROI 40%", "ROI 50%"]:
        rows = [r for r in all_detail if r["scenario"] == scenario]
        if rows:
            desc = rows[0]["target_rule"]
            all_summaries.append(scenario_metrics(rows, scenario, desc))

    summary_path = out_dir / "tp_sensitivity_summary.csv"
    detail_path = out_dir / "tp_sensitivity_trades.csv"
    warning_path = out_dir / "tp_sensitivity_warnings.txt"
    if all_summaries:
        with summary_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_summaries[0].keys()))
            writer.writeheader(); writer.writerows(all_summaries)
    if all_detail:
        with detail_path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(all_detail[0].keys()))
            writer.writeheader(); writer.writerows(all_detail)
    with warning_path.open("w", encoding="utf-8") as f:
        f.write("TP SENSITIVITY DATA WARNINGS\n")
        f.write("===========================\n")
        f.write(f"DB: {db_path}\nValid trades loaded: {len(trades)}\nScenario rows: {len(all_detail)}\n")
        f.write(f"Fee rate: {args.fee_rate}; slippage: {args.slippage}; trail ATR: {args.trail_atr}\n\n")
        f.write("\n".join(data_warnings) if data_warnings else "No data warnings.")

    print("\n=== TP SENSITIVITY SUMMARY ===")
    for s in all_summaries:
        print(f"{s['scenario']:8s} | trades={s['trades']:>3} | TP active={s['tp_activated']:>3} | SL={s['initial_sl_exits']:>3} | trailing/BE exits={s['trailing_be_exits']:>3} | MTM={s['marked_open_at_horizon']:>3} | net P/L incl. MTM={s['net_pnl_including_mtm_usdt']:+.2f} USDT | PF={s['profit_factor_including_mtm']}")
    print("\nCSV ataskaitos:")
    print(summary_path)
    print(detail_path)
    print(warning_path)
    print("\nSVARBIOS RIBOS:")
    print("- Read-only DB: sandoriai ir nustatymai nekeičiami.")
    print("- Naudojamos Bybit Linear 1m OHLC žvakės ir 15m ATR(14); 1m žvakėje SL ir TP abu paliesti = konservatyviai SL pirmiau.")
    print("- Modeliuojamas TP kaip BE + ATR trailing aktyvavimo etapas; visa pozicija TP pasiekus neuždaroma, kaip dabartiniame robote.")
    print("- AI pozicijų EXIT/ADJUST_SL rekomendacijos ir dinaminė istorinė Mark Price likvidacija pilnai neatkuriamos.")
    print("- Neuždaryta alternatyvi pozicija vertinama MTM ties originalaus sandorio pabaigos laiku, neapsimetant, kad ji užsidarė.")
    print("- Fee/slippage prielaidas palygink su savo PAPER nustatymais; analizė nėra live prekybos prognozė.")
    if data_warnings:
        print(f"- Įspėjimų: {len(data_warnings)}; peržiūrėk tp_sensitivity_warnings.txt")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nNutraukta vartotojo.", file=sys.stderr)
        raise SystemExit(130)
