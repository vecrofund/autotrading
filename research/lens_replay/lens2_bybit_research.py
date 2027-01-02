#!/usr/bin/env python3
"""
LENS2 TP/SL replay using public Bybit linear-perpetual 15m candles.

Read-only. No orders are placed.

Configuration:
- Starting balance: 300 USDT
- Margin: 9 USDT per signal
- Leverage: 10x
- Notional: 90 USDT
- TP: +80% ROI on margin = +8% price movement
- SL: -90% ROI on margin = -9% price movement
- Maximum holding period: 48 complete 15m candles
- Entry: recorded signal entry_price
- Replay starts with first fully post-entry candle
- If TP and SL hit in same candle: SL first
- Round-trip fee + slippage: 0.15% notional
- Missing candles are retried
- Incomplete trades are never classified as TIMEOUT
- Signals simulated independently; overlapping capital is not constrained
"""

import csv
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: requests missing.")
    print("Install: python3 -m pip install requests")
    sys.exit(2)


# ============================================================
# CONFIGURATION
# ============================================================

BASE = "https://api.bybit.com/v5/market/kline"

INTERVAL_MS = 15 * 60 * 1000
REQUIRED_CANDLES = 48

NOTIONAL = 90.0
MARGIN = 9.0
START_BALANCE = 300.0

LEVERAGE = 10

TP_MOVE = 0.08
SL_MOVE = 0.09

TP_ROI_MARGIN_PCT = 80
SL_ROI_MARGIN_PCT = -90

FEE_PER_SIDE = 0.00055
SLIP_PER_SIDE = 0.00020

ROUND_TRIP_COST_RATE = (
    2 * (FEE_PER_SIDE + SLIP_PER_SIDE)
)

COST_USDT = NOTIONAL * ROUND_TRIP_COST_RATE

SLEEP_SEC = 0.15
MAX_RETRIES = 6


# ============================================================
# TIME HELPERS
# ============================================================

def ms(ts):
    dt = datetime.fromisoformat(
        ts.replace("Z", "+00:00")
    )

    return int(dt.timestamp() * 1000)


def iso(msv):
    return datetime.fromtimestamp(
        msv / 1000,
        tz=timezone.utc
    ).isoformat()


# ============================================================
# INPUT
# ============================================================

def find_input():

    candidates = [
        Path(__file__).with_name(
            "lens_replay_signals.csv"
        ),

        Path.home()
        / "autotrading/research/lens_replay/"
        / "lens_replay_signals.csv",

        Path.home()
        / "Downloads/lens_replay_signals.csv",
    ]

    for path in candidates:

        if path.exists():
            return path

    print(
        "ERROR: lens_replay_signals.csv not found."
    )

    sys.exit(2)


# ============================================================
# BYBIT DOWNLOAD
# ============================================================

def fetch_chunk(session, symbol, start_ms, end_ms):

    params = {
        "category": "linear",
        "symbol": symbol,
        "interval": "15",
        "start": start_ms,
        "end": end_ms,
        "limit": 1000,
    }

    for attempt in range(MAX_RETRIES):

        try:

            response = session.get(
                BASE,
                params=params,
                timeout=30
            )

            response.raise_for_status()

            data = response.json()

            if data.get("retCode") == 0:

                result = data.get(
                    "result", {}
                )

                return result.get("list", [])

            code = data.get("retCode")
            message = data.get("retMsg", "")

            if code in (10006, 10016):

                time.sleep(1 + attempt)

                continue

            raise RuntimeError(
                f"Bybit error {code}: {message}"
            )

        except Exception:

            if attempt == MAX_RETRIES - 1:
                raise

            time.sleep(
                0.8 * (attempt + 1)
            )

    return []


def fetch_symbol(session, symbol, start_ms, end_ms):

    bars = {}

    chunk_ms = 800 * INTERVAL_MS

    current = start_ms

    while current <= end_ms:

        stop = min(
            end_ms,
            current + chunk_ms - 1
        )

        rows = fetch_chunk(
            session,
            symbol,
            current,
            stop
        )

        for row in rows:

            timestamp = int(row[0])

            bars[timestamp] = (
                float(row[1]),
                float(row[2]),
                float(row[3]),
                float(row[4])
            )

        current = stop + 1

        time.sleep(SLEEP_SEC)

    return bars


# ============================================================
# CANDLE VALIDATION
# ============================================================

def expected_timestamps(signal_ts):

    t0 = ms(signal_ts)

    first_bar = (
        (t0 // INTERVAL_MS) + 1
    ) * INTERVAL_MS

    return [
        first_bar + i * INTERVAL_MS
        for i in range(REQUIRED_CANDLES)
    ]


def get_missing(expected, bars):

    return [
        timestamp
        for timestamp in expected
        if timestamp not in bars
    ]


def fetch_missing(
    session,
    symbol,
    bars,
    expected
):

    missing = get_missing(
        expected,
        bars
    )

    if not missing:
        return bars

    print(
        f"  {symbol}: missing {len(missing)} candles. "
        "Retrying download..."
    )

    # Retry each missing region.
    for timestamp in missing:

        try:

            rows = fetch_chunk(
                session,
                symbol,
                timestamp,
                timestamp
            )

            for row in rows:

                t = int(row[0])

                bars[t] = (
                    float(row[1]),
                    float(row[2]),
                    float(row[3]),
                    float(row[4])
                )

        except Exception as exc:

            print(
                f"  Retry failed for {symbol}: {exc}"
            )

        time.sleep(SLEEP_SEC)

    return bars


# ============================================================
# SIMULATION
# ============================================================

def simulate(row, bars):

    symbol = row["symbol"]
    signal_ts = row["signal_ts"]

    direction = row["direction"].upper()

    entry = float(row["entry_price"])

    expected = expected_timestamps(
        signal_ts
    )

    if entry <= 0:

        return {
            "symbol": symbol,
            "signal_ts": signal_ts,
            "direction": direction,
            "entry_price": entry,
            "tp_price": "",
            "sl_price": "",
            "outcome": "INVALID",
            "exit_ts": "",
            "exit_price": "",
            "gross_pnl_usdt": 0,
            "cost_usdt": 0,
            "net_pnl_usdt": 0,
            "net_roi_on_margin_pct": 0,
            "bars_checked": 0,
            "missing_candles": REQUIRED_CANDLES,
        }

    if direction not in ("LONG", "SHORT"):

        return None

    if direction == "LONG":

        tp = entry * (1 + TP_MOVE)
        sl = entry * (1 - SL_MOVE)

    else:

        tp = entry * (1 - TP_MOVE)
        sl = entry * (1 + SL_MOVE)

    missing = get_missing(
        expected,
        bars
    )

    if missing:

        return {
            "symbol": symbol,
            "signal_ts": signal_ts,
            "direction": direction,
            "entry_price": entry,
            "tp_price": tp,
            "sl_price": sl,
            "outcome": "INCOMPLETE",
            "exit_ts": "",
            "exit_price": "",
            "gross_pnl_usdt": 0,
            "cost_usdt": 0,
            "net_pnl_usdt": 0,
            "net_roi_on_margin_pct": 0,
            "bars_checked": REQUIRED_CANDLES - len(missing),
            "missing_candles": len(missing),
        }

    used = [
        (timestamp, *bars[timestamp])
        for timestamp in expected
    ]

    outcome = "TIMEOUT"

    exit_price = None
    exit_ts = None

    for bt, op, hi, lo, cl in used:

        if direction == "LONG":

            hit_sl = lo <= sl
            hit_tp = hi >= tp

        else:

            hit_sl = hi >= sl
            hit_tp = lo <= tp

        # Conservative rule:
        # SL first if both levels are reached.
        if hit_sl:

            outcome = "SL"

            exit_price = sl
            exit_ts = bt

            break

        if hit_tp:

            outcome = "TP"

            exit_price = tp
            exit_ts = bt

            break

    # No TP/SL: close at final candle close.
    if exit_price is None:

        bt, op, hi, lo, cl = used[-1]

        outcome = "TIMEOUT"

        exit_price = cl

        exit_ts = bt + INTERVAL_MS

    signed_return = (
        (exit_price / entry - 1)
        *
        (1 if direction == "LONG" else -1)
    )

    gross = NOTIONAL * signed_return

    net = gross - COST_USDT

    return {
        "symbol": symbol,
        "signal_ts": signal_ts,
        "direction": direction,
        "entry_price": entry,
        "tp_price": tp,
        "sl_price": sl,
        "outcome": outcome,
        "exit_ts": iso(exit_ts),
        "exit_price": exit_price,
        "gross_pnl_usdt": gross,
        "cost_usdt": COST_USDT,
        "net_pnl_usdt": net,
        "net_roi_on_margin_pct": (
            net / MARGIN * 100
        ),
        "bars_checked": len(used),
        "missing_candles": 0,
    }


# ============================================================
# STATISTICS
# ============================================================

def stats(items):

    items = [
        x for x in items
        if x["outcome"] not in (
            "INCOMPLETE",
            "INVALID"
        )
    ]

    n = len(items)

    wins = sum(
        x["net_pnl_usdt"] > 0
        for x in items
    )

    losses = n - wins

    pnl = sum(
        x["net_pnl_usdt"]
        for x in items
    )

    gross_profit = sum(
        x["net_pnl_usdt"]
        for x in items
        if x["net_pnl_usdt"] > 0
    )

    gross_loss = -sum(
        x["net_pnl_usdt"]
        for x in items
        if x["net_pnl_usdt"] < 0
    )

    return {
        "trades": n,
        "wins": wins,
        "losses": losses,

        "win_rate_pct": (
            100 * wins / n if n else 0
        ),

        "net_pnl_usdt": pnl,

        "avg_net_pnl_usdt": (
            pnl / n if n else 0
        ),

        "profit_factor": (
            gross_profit / gross_loss
            if gross_loss else None
        ),

        "ending_balance_if_independent_300_start": (
            START_BALANCE + pnl
        ),
    }


# ============================================================
# MAIN
# ============================================================

def main():

    inp = find_input()

    with inp.open(
        newline="",
        encoding="utf-8-sig"
    ) as f:

        all_rows = list(
            csv.DictReader(f)
        )

    rows = [
        r for r in all_rows
        if r.get(
            "lens2_buy", "0"
        ).strip() in (
            "1",
            "true",
            "True"
        )
    ]

    if not rows:

        print(
            "ERROR: no lens2_buy=1 signals."
        )

        sys.exit(2)

    by_symbol = defaultdict(list)

    for row in rows:

        by_symbol[row["symbol"]].append(row)

    print("=" * 65)

    print("LENS2 BYBIT TP/SL REPLAY")

    print("=" * 65)

    print(f"Input: {inp}")

    print(f"Signals: {len(rows)}")

    print(f"Symbols: {len(by_symbol)}")

    print(f"TP: +{TP_ROI_MARGIN_PCT}% ROI")

    print(f"SL: {SL_ROI_MARGIN_PCT}% ROI")

    print(f"Required candles: {REQUIRED_CANDLES}")

    print("=" * 65)

    session = requests.Session()

    session.headers.update({
        "User-Agent": "LENS2-paper-research/2.0"
    })

    all_results = []
    errors = []

    for idx, (symbol, symbol_rows) in enumerate(
        sorted(by_symbol.items()),
        1
    ):

        timestamps = []

        for row in symbol_rows:

            timestamps.extend(
                expected_timestamps(
                    row["signal_ts"]
                )
            )

        start = min(timestamps)

        end = max(timestamps)

        try:

            bars = fetch_symbol(
                session,
                symbol,
                start,
                end
            )

            # Retry missing candles for each signal.
            for row in symbol_rows:

                expected = expected_timestamps(
                    row["signal_ts"]
                )

                missing = get_missing(
                    expected,
                    bars
                )

                if missing:

                    bars = fetch_missing(
                        session,
                        symbol,
                        bars,
                        expected
                    )

            for row in symbol_rows:

                result = simulate(
                    row,
                    bars
                )

                if result is not None:

                    all_results.append(result)

        except Exception as exc:

            errors.append(
                (symbol, str(exc))
            )

            print(
                f"ERROR {symbol}: {exc}"
            )

        if idx % 10 == 0 or idx == len(by_symbol):

            complete = sum(
                x["outcome"] != "INCOMPLETE"
                for x in all_results
            )

            print(
                f"Progress {idx}/{len(by_symbol)} "
                f"| results {len(all_results)} "
                f"| complete {complete} "
                f"| errors {len(errors)}"
            )

    # ========================================================
    # OUTPUT
    # ========================================================

    outdir = (
        inp.parent / "lens2_tp_sl_replay"
    )

    outdir.mkdir(
        parents=True,
        exist_ok=True
    )

    detail = (
        outdir / "lens2_tp_sl_trades.csv"
    )

    if all_results:

        fieldnames = list(
            all_results[0].keys()
        )

        with detail.open(
            "w",
            newline="",
            encoding="utf-8"
        ) as f:

            writer = csv.DictWriter(
                f,
                fieldnames=fieldnames
            )

            writer.writeheader()

            writer.writerows(
                all_results
            )

    # ========================================================
    # GROUPS
    # ========================================================

    groups = {
        "ALL": all_results,

        "LONG": [
            x for x in all_results
            if x["direction"] == "LONG"
        ],

        "SHORT": [
            x for x in all_results
            if x["direction"] == "SHORT"
        ],

        "TP": [
            x for x in all_results
            if x["outcome"] == "TP"
        ],

        "SL": [
            x for x in all_results
            if x["outcome"] == "SL"
        ],

        "TIMEOUT": [
            x for x in all_results
            if x["outcome"] == "TIMEOUT"
        ],
    }

    summary = {
        key: stats(value)
        for key, value in groups.items()
    }

    incomplete = [
        x for x in all_results
        if x["outcome"] == "INCOMPLETE"
    ]

    invalid = [
        x for x in all_results
        if x["outcome"] == "INVALID"
    ]

    summary["INCOMPLETE"] = {
        "trades": len(incomplete),

        "missing_candles_total": sum(
            int(x["missing_candles"])
            for x in incomplete
        ),
    }

    summary["INVALID"] = {
        "trades": len(invalid)
    }

    summary["assumptions"] = {
        "starting_balance_usdt": START_BALANCE,

        "margin_usdt": MARGIN,

        "notional_usdt": NOTIONAL,

        "leverage": LEVERAGE,

        "tp_roi_margin_pct": TP_ROI_MARGIN_PCT,

        "sl_roi_margin_pct": SL_ROI_MARGIN_PCT,

        "tp_price_move_pct": 8,

        "sl_price_move_pct": -9,

        "horizon_hours": 12,

        "required_complete_candles": REQUIRED_CANDLES,

        "round_trip_cost_pct_notional": (
            ROUND_TRIP_COST_RATE * 100
        ),

        "cost_per_trade_usdt": COST_USDT,

        "same_candle_both_hit": "SL first",

        "overlapping_positions_capital_constrained": False,

        "signals_missing_candle_data": len(rows) - len(all_results),

        "incomplete_signals": len(incomplete),
    }

    summary_path = (
        outdir / "lens2_tp_sl_summary.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2
        ),
        encoding="utf-8"
    )

    if errors:

        error_path = (
            outdir / "download_errors.txt"
        )

        error_path.write_text(
            "\n".join(
                f"{symbol}: {error}"
                for symbol, error in errors
            ),
            encoding="utf-8"
        )

    # ========================================================
    # FINAL REPORT
    # ========================================================

    print("\n")
    print("=" * 65)

    print("FINAL RESULTS")

    print("=" * 65)

    for key in (
        "ALL",
        "LONG",
        "SHORT",
        "TP",
        "SL",
        "TIMEOUT"
    ):

        s = summary[key]

        print(
            f'{key:10s} '
            f'N={s["trades"]:5d} '
            f'WIN={s["win_rate_pct"]:7.2f}% '
            f'NET={s["net_pnl_usdt"]:10.2f} '
            f'PF={s["profit_factor"]}'
        )

    print("-" * 65)

    print(
        f"INCOMPLETE: {len(incomplete)}"
    )

    print(
        f"INVALID: {len(invalid)}"
    )

    print(
        f"Signals without result: "
        f"{len(rows) - len(all_results)}"
    )

    print(
        f"Download errors: {len(errors)}"
    )

    print("-" * 65)

    print(
        f"TP ROI: +{TP_ROI_MARGIN_PCT}%"
    )

    print(
        f"SL ROI: {SL_ROI_MARGIN_PCT}%"
    )

    print(
        f"Required candles: {REQUIRED_CANDLES}"
    )

    print("=" * 65)

    print(f"CSV: {detail}")

    print(f"JSON: {summary_path}")

    print("=" * 65)

    print(
        "NOTE: independent trades; "
        "no overlapping-position/capital constraint."
    )


if __name__ == "__main__":

    main()
