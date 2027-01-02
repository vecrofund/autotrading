#!/usr/bin/env python3
"""
LENS 2.0 portfolio replay: TP +80% ROI / SL -90% ROI, max 20 open trades.

Input:
  lens_replay_signals.csv (export containing lens2_buy, symbol, signal_ts,
  direction and entry_price columns).

The CSV already contains LENS 2.0 decisions. This script does NOT regenerate
or alter LENS signals. It downloads completed 15m Bybit linear-perpetual candles
and simulates accepted entries chronologically with a 20-position cap.

No orders are placed. This is a historical research simulation only.
"""
from __future__ import annotations

import argparse
import csv
import heapq
import json
import math
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: requests is required. Install with: python3 -m pip install requests")
    raise SystemExit(2)

API_URL = "https://api.bybit.com/v5/market/kline"
INTERVAL = "15"
BAR_MS = 15 * 60 * 1000

START_BALANCE = 300.0
MARGIN_PER_TRADE = 9.0
LEVERAGE = 10.0
NOTIONAL = MARGIN_PER_TRADE * LEVERAGE
TP_MOVE = 0.08
SL_MOVE = 0.09
TP_ROI = 80.0
SL_ROI = -90.0
FEE_PER_SIDE = 0.00055
SLIPPAGE_PER_SIDE = 0.00020
MAX_OPEN = 50
REQUEST_SLEEP = 0.12
RETRIES = 6


def parse_time(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def iso_ms(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc).isoformat()


def first_post_entry_bar(signal_ms: int) -> int:
    # First 15m candle whose OPEN is at or after the signal timestamp.
    return ((signal_ms // BAR_MS) + 1) * BAR_MS


def truthy(value) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def load_signals(path: Path):
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    required = {"symbol", "signal_ts", "direction", "entry_price", "lens2_buy"}
    missing = required - set(rows[0].keys() if rows else [])
    if missing:
        raise ValueError(f"Signal CSV missing required columns: {sorted(missing)}")

    signals = []
    rejected = []
    for line_no, row in enumerate(rows, start=2):
        if not truthy(row.get("lens2_buy", "0")):
            continue
        try:
            symbol = str(row["symbol"]).strip().upper()
            direction = str(row["direction"]).strip().upper()
            entry = float(row["entry_price"])
            signal_dt = parse_time(row["signal_ts"])
            if not symbol or direction not in {"LONG", "SHORT"} or not math.isfinite(entry) or entry <= 0:
                raise ValueError("invalid symbol/direction/entry price")
            row["_signal_ms"] = to_ms(signal_dt)
            row["_entry"] = entry
            row["_symbol"] = symbol
            row["_direction"] = direction
            row["_line"] = line_no
            signals.append(row)
        except Exception as exc:
            rejected.append({"csv_line": line_no, "reason": str(exc), **row})
    signals.sort(key=lambda x: (x["_signal_ms"], x["_symbol"], x["_line"]))
    if not signals:
        raise ValueError("No valid rows with lens2_buy=1 were found.")
    return signals, rejected


def request_chunk(session, symbol, start_ms, end_ms):
    params = {
        "category": "linear",
        "symbol": symbol,
        "interval": INTERVAL,
        "start": int(start_ms),
        "end": int(end_ms),
        "limit": 1000,
    }
    last_error = None
    for attempt in range(RETRIES):
        try:
            response = session.get(API_URL, params=params, timeout=30)
            response.raise_for_status()
            payload = response.json()
            if payload.get("retCode") == 0:
                result = payload.get("result") or {}
                return result.get("list") or []
            code = payload.get("retCode")
            message = payload.get("retMsg", "")
            if code in (10006, 10016):
                time.sleep(1.0 + attempt)
                continue
            raise RuntimeError(f"Bybit retCode={code}: {message}")
        except Exception as exc:
            last_error = exc
            if attempt < RETRIES - 1:
                time.sleep(0.8 * (attempt + 1))
    raise RuntimeError(f"request failed after {RETRIES} attempts: {last_error}")


def fetch_symbol(session, symbol, start_ms, end_ms):
    bars = {}
    chunk_span = 900 * BAR_MS
    cursor = (start_ms // BAR_MS) * BAR_MS
    while cursor <= end_ms:
        stop = min(end_ms, cursor + chunk_span - 1)
        raw = request_chunk(session, symbol, cursor, stop)
        for item in raw:
            try:
                ts = int(item[0])
                op, hi, lo, cl = map(float, item[1:5])
                if all(math.isfinite(x) and x > 0 for x in (op, hi, lo, cl)):
                    bars[ts] = (op, hi, lo, cl)
            except (ValueError, TypeError, IndexError):
                continue
        cursor = stop + 1
        time.sleep(REQUEST_SLEEP)
    return bars


def trade_exit(signal, bars, data_end_ms):
    """Precompute the first TP/SL event; no 12h timeout."""
    direction = signal["_direction"]
    sign = 1.0 if direction == "LONG" else -1.0
    signal_ms = signal["_signal_ms"]
    signal_entry = signal["_entry"]

    # Adverse entry slippage is included in the effective entry fill.
    entry_fill = signal_entry * (1.0 + SLIPPAGE_PER_SIDE if direction == "LONG"
                                 else 1.0 - SLIPPAGE_PER_SIDE)
    tp = entry_fill * (1.0 + TP_MOVE if direction == "LONG" else 1.0 - TP_MOVE)
    sl = entry_fill * (1.0 - SL_MOVE if direction == "LONG" else 1.0 + SL_MOVE)

    first_bar = first_post_entry_bar(signal_ms)
    expected = first_bar
    relevant = sorted((ts, values) for ts, values in bars.items() if ts >= first_bar and ts <= data_end_ms)

    if not relevant or relevant[0][0] != first_bar:
        return {
            "status": "NO_DATA", "entry_fill": entry_fill, "tp": tp, "sl": sl,
            "exit_ms": None, "exit_trigger": None, "last_close": None,
            "last_bar_ms": None, "gap": True,
        }

    last_close = None
    last_bar_ms = None
    for ts, (op, hi, lo, cl) in relevant:
        if ts != expected:
            return {
                "status": "OPEN_DATA_GAP", "entry_fill": entry_fill, "tp": tp, "sl": sl,
                "exit_ms": None, "exit_trigger": None, "last_close": last_close,
                "last_bar_ms": last_bar_ms, "gap": True,
            }
        if direction == "LONG":
            hit_sl = lo <= sl
            hit_tp = hi >= tp
        else:
            hit_sl = hi >= sl
            hit_tp = lo <= tp

        # Conservative intrabar assumption: SL first if both levels touched.
        if hit_sl:
            return {
                "status": "SL", "entry_fill": entry_fill, "tp": tp, "sl": sl,
                "exit_ms": ts + BAR_MS, "exit_trigger": sl, "last_close": cl,
                "last_bar_ms": ts, "gap": False,
            }
        if hit_tp:
            return {
                "status": "TP", "entry_fill": entry_fill, "tp": tp, "sl": sl,
                "exit_ms": ts + BAR_MS, "exit_trigger": tp, "last_close": cl,
                "last_bar_ms": ts, "gap": False,
            }
        last_close, last_bar_ms = cl, ts
        expected += BAR_MS

    return {
        "status": "OPEN_AT_END", "entry_fill": entry_fill, "tp": tp, "sl": sl,
        "exit_ms": None, "exit_trigger": None, "last_close": last_close,
        "last_bar_ms": last_bar_ms, "gap": False,
    }


def pnl_for_exit(direction, entry_fill, trigger_price):
    sign = 1.0 if direction == "LONG" else -1.0
    qty = NOTIONAL / entry_fill
    exit_fill = trigger_price * (1.0 - SLIPPAGE_PER_SIDE if direction == "LONG"
                                 else 1.0 + SLIPPAGE_PER_SIDE)
    gross = qty * (exit_fill - entry_fill) * sign
    entry_fee = qty * entry_fill * FEE_PER_SIDE
    exit_fee = qty * exit_fill * FEE_PER_SIDE
    return gross, entry_fee, exit_fee, gross - entry_fee - exit_fee, exit_fill


def mark_open_position(signal, result):
    direction = signal["_direction"]
    entry_fill = result["entry_fill"]
    last_close = result["last_close"]
    if last_close is None:
        return None
    sign = 1.0 if direction == "LONG" else -1.0
    qty = NOTIONAL / entry_fill
    # Liquidation estimate at last close includes adverse exit slippage and fee.
    exit_fill = last_close * (1.0 - SLIPPAGE_PER_SIDE if direction == "LONG"
                              else 1.0 + SLIPPAGE_PER_SIDE)
    gross = qty * (exit_fill - entry_fill) * sign
    exit_fee = qty * exit_fill * FEE_PER_SIDE
    return gross - exit_fee


def main():
    parser = argparse.ArgumentParser(description="LENS 2.0 TP80/SL90 portfolio replay")
    parser.add_argument("--signals", default="lens_replay_signals.csv",
                        help="LENS 2.0 signal CSV (default: lens_replay_signals.csv)")
    parser.add_argument("--out-dir", default="lens2_portfolio_replay",
                        help="Output directory")
    parser.add_argument("--end-time", default=None,
                        help="Optional UTC end time, e.g. 2026-12-30T12:00:00Z; default latest completed Bybit candle")
    parser.add_argument("--allow-same-symbol", action="store_true",
                        help="Allow multiple simultaneous positions in the same symbol (default: one open position per symbol)")
    args = parser.parse_args()

    signals_path = Path(args.signals).expanduser().resolve()
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    signals, rejected = load_signals(signals_path)
    if args.end_time:
        data_end_ms = (to_ms(parse_time(args.end_time)) // BAR_MS) * BAR_MS - 1
    else:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        data_end_ms = (now_ms // BAR_MS) * BAR_MS - 1

    print("=" * 72)
    print("LENS 2.0 PORTFOLIO REPLAY — TP +80% ROI / SL -90% ROI")
    print("=" * 72)
    print(f"Signal file: {signals_path}")
    print(f"LENS2 signals: {len(signals)}")
    print(f"Symbols: {len(set(s['_symbol'] for s in signals))}")
    print(f"Signal period: {iso_ms(signals[0]['_signal_ms'])} -> {iso_ms(signals[-1]['_signal_ms'])}")
    print(f"Market data through: {iso_ms(data_end_ms)}")
    print(f"Portfolio: start={START_BALANCE:.2f} USDT, margin={MARGIN_PER_TRADE:.2f}, "
          f"notional={NOTIONAL:.2f}, max_open={MAX_OPEN}")
    print("Downloading 15m Bybit candles...")

    by_symbol = defaultdict(list)
    for signal in signals:
        by_symbol[signal["_symbol"]].append(signal)

    session = requests.Session()
    session.headers.update({"User-Agent": "LENS2-portfolio-replay/1.0"})
    bars_by_symbol = {}
    download_errors = []
    for index, (symbol, symbol_signals) in enumerate(sorted(by_symbol.items()), 1):
        start_ms = min(first_post_entry_bar(s["_signal_ms"]) for s in symbol_signals)
        try:
            bars_by_symbol[symbol] = fetch_symbol(session, symbol, start_ms, data_end_ms)
        except Exception as exc:
            bars_by_symbol[symbol] = {}
            download_errors.append({"symbol": symbol, "error": str(exc)})
        if index % 20 == 0 or index == len(by_symbol):
            print(f"  downloaded {index}/{len(by_symbol)} symbols; errors={len(download_errors)}")

    # Precompute each signal's exit path from its first fully post-entry candle.
    prepared = []
    for signal in signals:
        outcome = trade_exit(signal, bars_by_symbol.get(signal["_symbol"], {}), data_end_ms)
        prepared.append((signal, outcome))

    # Portfolio replay. Exits free slots only once their candle has closed.
    cash = START_BALANCE
    reserved_margin = 0.0
    active_heap = []  # (exit_ms, serial, trade record)
    active_symbols = set()
    accepted = []
    skipped = []
    closed = []
    open_at_end = []
    serial = 0
    peak_open_positions = 0

    def close_record(record):
        nonlocal cash, reserved_margin
        reserved_margin -= MARGIN_PER_TRADE
        cash += MARGIN_PER_TRADE + record["gross_pnl_usdt"] - record["exit_fee_usdt"]
        record["cash_after_close_usdt"] = cash
        closed.append(record)
        active_symbols.discard(record["symbol"])

    for signal, outcome in prepared:
        signal_ms = signal["_signal_ms"]

        # Process all known exits that occurred before this new signal.
        while active_heap and active_heap[0][0] <= signal_ms:
            _, _, record = heapq.heappop(active_heap)
            close_record(record)

        symbol = signal["_symbol"]
        if outcome["status"] == "NO_DATA":
            skipped.append({"symbol": symbol, "signal_ts": signal["signal_ts"],
                            "direction": signal["_direction"], "reason": "NO_DATA_FOR_FIRST_POST_ENTRY_CANDLE"})
            continue
        if outcome["status"] == "OPEN_DATA_GAP":
            skipped.append({"symbol": symbol, "signal_ts": signal["signal_ts"],
                            "direction": signal["_direction"], "reason": "DATA_GAP_AFTER_ENTRY"})
            continue
        if len(active_heap) >= MAX_OPEN:
            skipped.append({"symbol": symbol, "signal_ts": signal["signal_ts"],
                            "direction": signal["_direction"], "reason": "MAX_OPEN_POSITIONS"})
            continue
        if not args.allow_same_symbol and symbol in active_symbols:
            skipped.append({"symbol": symbol, "signal_ts": signal["signal_ts"],
                            "direction": signal["_direction"], "reason": "SYMBOL_ALREADY_OPEN"})
            continue

        entry_fee = NOTIONAL * FEE_PER_SIDE
        required_cash = MARGIN_PER_TRADE + entry_fee
        if cash < required_cash:
            skipped.append({"symbol": symbol, "signal_ts": signal["signal_ts"],
                            "direction": signal["_direction"], "reason": "INSUFFICIENT_FREE_CASH"})
            continue

        cash -= required_cash
        reserved_margin += MARGIN_PER_TRADE
        record = {
            "symbol": symbol,
            "signal_ts": signal["signal_ts"],
            "direction": signal["_direction"],
            "entry_price_signal": signal["_entry"],
            "entry_price_fill": outcome["entry_fill"],
            "tp_price": outcome["tp"],
            "sl_price": outcome["sl"],
            "lens2_passes": signal.get("lens2_passes", ""),
            "lens2_groups": signal.get("lens2_groups", ""),
            "outcome": outcome["status"],
            "entry_fee_usdt": entry_fee,
            "margin_usdt": MARGIN_PER_TRADE,
            "notional_usdt": NOTIONAL,
            "exit_ts": iso_ms(outcome["exit_ms"]) if outcome["exit_ms"] else "",
            "exit_trigger_price": outcome["exit_trigger"] if outcome["exit_trigger"] else "",
            "exit_price_fill": "",
            "gross_pnl_usdt": 0.0,
            "exit_fee_usdt": 0.0,
            "net_pnl_usdt": 0.0,
            "data_gap": outcome["gap"],
        }
        accepted.append(record)
        active_symbols.add(symbol)
        peak_open_positions = max(peak_open_positions, len(active_heap) + 1)

        if outcome["status"] in {"TP", "SL"}:
            gross, _, exit_fee, net, exit_fill = pnl_for_exit(
                signal["_direction"], outcome["entry_fill"], outcome["exit_trigger"]
            )
            record["gross_pnl_usdt"] = gross
            record["exit_fee_usdt"] = exit_fee
            record["net_pnl_usdt"] = net
            record["exit_price_fill"] = exit_fill
            serial += 1
            heapq.heappush(active_heap, (outcome["exit_ms"], serial, record))
        else:
            record["unrealized_net_if_closed_at_end_usdt"] = mark_open_position(signal, outcome)
            open_at_end.append(record)
            # An unresolved position occupies a slot until the end of the dataset.
            serial += 1
            heapq.heappush(active_heap, (10**30, serial, record))

    # Finalize any TP/SL trades whose exits occur by the end of the data period.
    while active_heap and active_heap[0][0] <= data_end_ms + 1:
        _, _, record = heapq.heappop(active_heap)
        close_record(record)

    # Remaining heap entries are unresolved positions at the end of history.
    still_open = [item[2] for item in active_heap]
    # Remove any positions already closed from active-symbol accounting; unresolved remain.
    for record in still_open:
        if record not in open_at_end:
            open_at_end.append(record)

    realized_balance = cash + reserved_margin
    unrealized = sum(float(r.get("unrealized_net_if_closed_at_end_usdt") or 0.0)
                     for r in open_at_end)
    ending_equity = realized_balance + unrealized

    # Fill net PnL for closed trades; entry fee was charged on entry.
    for record in closed:
        record["net_pnl_usdt"] = record["gross_pnl_usdt"] - record["entry_fee_usdt"] - record["exit_fee_usdt"]
    # Rebuild closed PnL totals from records.
    total_closed_net = sum(r["net_pnl_usdt"] for r in closed)
    wins = sum(r["net_pnl_usdt"] > 0 for r in closed)
    losses = sum(r["net_pnl_usdt"] < 0 for r in closed)
    gross_profit = sum(r["net_pnl_usdt"] for r in closed if r["net_pnl_usdt"] > 0)
    gross_loss = -sum(r["net_pnl_usdt"] for r in closed if r["net_pnl_usdt"] < 0)
    tp_count = sum(r["outcome"] == "TP" for r in closed)
    sl_count = sum(r["outcome"] == "SL" for r in closed)

    summary = {
        "strategy": "LENS 2.0 signals from supplied CSV; fixed TP/SL portfolio replay",
        "signal_file": str(signals_path),
        "signal_count_lens2_buy": len(signals),
        "signals_accepted": len(accepted),
        "signals_skipped": len(skipped),
        "closed_trades": len(closed),
        "open_at_end": len(open_at_end),
        "tp": tp_count,
        "sl": sl_count,
        "wins_closed_net": wins,
        "losses_closed_net": losses,
        "win_rate_closed_pct": 100.0 * wins / len(closed) if closed else 0.0,
        "closed_net_pnl_usdt": total_closed_net,
        "profit_factor_closed_net": gross_profit / gross_loss if gross_loss else None,
        "cash_balance_end_usdt": cash,
        "reserved_margin_end_usdt": reserved_margin,
        "unrealized_net_if_closed_at_end_usdt": unrealized,
        "ending_equity_mark_to_market_usdt": ending_equity,
        "max_open_positions": MAX_OPEN,
        "peak_open_positions": peak_open_positions,
        "data_period": {
            "first_signal_utc": iso_ms(signals[0]["_signal_ms"]),
            "last_signal_utc": iso_ms(signals[-1]["_signal_ms"]),
            "market_data_end_utc": iso_ms(data_end_ms),
        },
        "assumptions": {
            "starting_balance_usdt": START_BALANCE,
            "margin_per_trade_usdt": MARGIN_PER_TRADE,
            "leverage": LEVERAGE,
            "notional_per_trade_usdt": NOTIONAL,
            "tp_roi_on_margin_pct": TP_ROI,
            "sl_roi_on_margin_pct": SL_ROI,
            "tp_price_move_pct": TP_MOVE * 100,
            "sl_price_move_pct": SL_MOVE * 100,
            "max_simultaneous_positions": MAX_OPEN,
            "fee_per_side_pct": FEE_PER_SIDE * 100,
            "slippage_per_side_pct": SLIPPAGE_PER_SIDE * 100,
            "same_candle_tp_and_sl": "SL first",
            "entry_bar_rule": "first 15m candle opening strictly after signal timestamp",
            "same_symbol_rule": "one simultaneous position per symbol unless --allow-same-symbol",
            "no_time_based_exit": True,
            "open_positions_at_end": "left open and marked to market; not force-closed",
            "liquidation_model": "not modeled separately; fixed SL at -90% margin ROI is used",
            "signal_generation": "not regenerated; uses rows where supplied CSV lens2_buy is true",
        },
        "skip_reasons": {},
        "download_errors": download_errors,
        "invalid_signal_rows": len(rejected),
    }
    for item in skipped:
        summary["skip_reasons"][item["reason"]] = summary["skip_reasons"].get(item["reason"], 0) + 1

    def write_csv(path, rows):
        if not rows:
            path.write_text("", encoding="utf-8")
            return
        fields = []
        for row in rows:
            for key in row:
                if key not in fields:
                    fields.append(key)
        with path.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    write_csv(out_dir / "portfolio_trades.csv", accepted)
    write_csv(out_dir / "skipped_signals.csv", skipped)
    write_csv(out_dir / "invalid_signal_rows.csv", rejected)
    (out_dir / "portfolio_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print("\n" + "=" * 72)
    print("FINAL PORTFOLIO RESULTS")
    print("=" * 72)
    print(f"LENS2 signals:       {len(signals)}")
    print(f"Accepted entries:    {len(accepted)}")
    print(f"Skipped signals:     {len(skipped)}")
    print(f"Closed trades:       {len(closed)} (TP={tp_count}, SL={sl_count})")
    print(f"Open at end:         {len(open_at_end)}")
    print(f"Closed win rate:     {summary['win_rate_closed_pct']:.2f}%")
    print(f"Closed net PnL:      {total_closed_net:+.2f} USDT")
    print(f"Profit factor:       {summary['profit_factor_closed_net']}")
    print(f"Cash balance:        {cash:.2f} USDT")
    print(f"Reserved margin:     {reserved_margin:.2f} USDT")
    print(f"Unrealized net:      {unrealized:+.2f} USDT")
    print(f"Ending equity:       {ending_equity:.2f} USDT")
    print(f"Skip reasons:        {summary['skip_reasons']}")
    print("-" * 72)
    print(f"Trades CSV: {out_dir / 'portfolio_trades.csv'}")
    print(f"Summary:    {out_dir / 'portfolio_summary.json'}")
    print(f"Skipped:    {out_dir / 'skipped_signals.csv'}")
    print("NOTE: historical research only; no orders placed.")


if __name__ == "__main__":
    main()
