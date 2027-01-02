#!/usr/bin/env python3
"""
Read-only exploratory analysis of strategy_filter_backtest.csv.
Does not connect to SQLite and does not modify the trading bot, DB, .env or venv.
"""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

def profit_factor(values):
    gains = values[values > 0].sum()
    losses = -values[values < 0].sum()
    if losses == 0:
        return float("inf") if gains > 0 else 0.0
    return gains / losses

def metrics(frame):
    p = pd.to_numeric(frame["pnl_usdt"], errors="coerce").dropna()
    n = len(p)
    wins = int((p > 0).sum())
    return {
        "trades": n,
        "wins": wins,
        "losses": int((p < 0).sum()),
        "win_rate_pct": round(wins / n * 100, 1) if n else 0,
        "pnl_usdt": round(p.sum(), 2),
        "profit_factor": round(profit_factor(p), 2),
    }

def main():
    ap = argparse.ArgumentParser(description="Exploratory LONG/SHORT ADX and EMA20 filter analysis")
    ap.add_argument("--csv", default=str(Path.home() / "autotrading" / "strategy_filter_backtest.csv"))
    ap.add_argument("--min-trades", type=int, default=4,
                    help="Minimum retained trades to flag a filter result (default: 4)")
    args = ap.parse_args()

    path = Path(args.csv).expanduser()
    if not path.is_file():
        raise SystemExit(f"Nerastas CSV failas: {path}")

    df = pd.read_csv(path)
    required = {"direction", "pnl_usdt", "adx", "ema20_distance_pct", "rsi", "volume_ratio", "macd_hist"}
    missing = required - set(df.columns)
    if missing:
        raise SystemExit("CSV trūksta stulpelių: " + ", ".join(sorted(missing)))

    for col in ["pnl_usdt", "adx", "ema20_distance_pct", "rsi", "volume_ratio", "macd_hist"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["direction"] = df["direction"].astype(str).str.upper()
    df = df.dropna(subset=["pnl_usdt"]).copy()

    print("\n=== BAZINIAI REZULTATAI ===")
    for direction in ["ALL", "LONG", "SHORT"]:
        part = df if direction == "ALL" else df[df.direction == direction]
        print(f"{direction:5s}: {metrics(part)}")

    print("\n=== INDIKATORIŲ MEDIANOS: LAIMĖJĘ VS PRALAIMĖJĘ ===")
    for direction in ["ALL", "LONG", "SHORT"]:
        part = df if direction == "ALL" else df[df.direction == direction]
        print(f"\n{direction} (n={len(part)})")
        for col in ["rsi", "adx", "volume_ratio", "ema20_distance_pct"]:
            win = part.loc[part.pnl_usdt > 0, col].median()
            loss = part.loc[part.pnl_usdt < 0, col].median()
            print(f"  {col:20s} laimėjusių mediana={win:.3f} | pralaimėjusių mediana={loss:.3f}")

    # Test each one-dimensional rule independently, separately by direction.
    # This is exploratory, not a strategy optimizer.
    rows = []
    tests = []
    for threshold in [15, 20, 25, 30, 35, 40]:
        tests.append((f"ADX >= {threshold}", lambda x, t=threshold: x.adx >= t))
    for threshold in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0]:
        tests.append((f"EMA20 distance <= {threshold}%", lambda x, t=threshold: x.ema20_distance_pct <= t))
        tests.append((f"EMA20 distance >= {threshold}%", lambda x, t=threshold: x.ema20_distance_pct >= t))
    for threshold in [0.8, 1.0, 1.2, 1.5, 2.0]:
        tests.append((f"Volume ratio >= {threshold}", lambda x, t=threshold: x.volume_ratio >= t))

    for direction in ["ALL", "LONG", "SHORT"]:
        base = df if direction == "ALL" else df[df.direction == direction]
        rows.append({"direction": direction, "rule": "NO FILTER (baseline)", **metrics(base)})
        for label, fn in tests:
            selected = base[fn(base)].copy()
            rows.append({"direction": direction, "rule": label, **metrics(selected)})

    result = pd.DataFrame(rows)
    out = path.with_name("strategy_filter_exploration.csv")
    result.to_csv(out, index=False)

    print("\n=== VIENMAČIAI FILTRŲ TESTAI ===")
    print(f"Rezultatai įrašyti: {out}")
    print("Rodomi tik variantai, palikę bent", args.min_trades, "sandorius.")
    for direction in ["ALL", "LONG", "SHORT"]:
        print(f"\n{direction}:")
        part = result[(result.direction == direction) & (result.trades >= args.min_trades)].copy()
        part = part.sort_values(["pnl_usdt", "profit_factor"], ascending=False)
        print(part[["rule", "trades", "win_rate_pct", "pnl_usdt", "profit_factor"]].to_string(index=False))

    print("\n=== SVARBIOS RIBOS ===")
    print("- Tai tik esamų sandorių retrospektyvi analizė; neįtraukiami neegzistavę/praleisti įėjimai.")
    print("- SL, TP, trailing, pozicijos dydis, komisiniai ir slippage nepermodeliuojami.")
    print("- Maža imtis (ypač SHORT); geriausias istorinis filtras nebūtinai veiks ateityje.")
    print("- Ribos yra diagnostiniai pjūviai, ne rekomendacija automatiškai keisti botą.")
    print("- CSV eksportas apima visus testuotus slenksčius, įskaitant mažas imtis.")

if __name__ == "__main__":
    main()
