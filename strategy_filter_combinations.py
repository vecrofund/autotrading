#!/usr/bin/env python3
"""
Read-only LONG filter-combination exploration.
Reads strategy_filter_backtest.csv only. Does not access or modify SQLite,
.env, virtualenv, bot code, or trading services.
"""
import argparse
from pathlib import Path
import pandas as pd

def stats(frame):
    p = pd.to_numeric(frame["pnl_usdt"], errors="coerce").dropna()
    n = len(p)
    wins = int((p > 0).sum())
    gross_win = p[p > 0].sum()
    gross_loss = -p[p < 0].sum()
    pf = gross_win / gross_loss if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    return {
        "trades": n,
        "wins": wins,
        "losses": int((p < 0).sum()),
        "win_rate_pct": round(wins / n * 100, 1) if n else 0.0,
        "pnl_usdt": round(float(p.sum()), 2),
        "profit_factor": round(float(pf), 2),
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default=str(Path.home() / "autotrading" / "strategy_filter_backtest.csv"))
    args = parser.parse_args()
    path = Path(args.csv).expanduser()
    if not path.is_file():
        raise SystemExit(f"Nerastas CSV: {path}")

    df = pd.read_csv(path)
    required = {"direction", "pnl_usdt", "volume_ratio", "adx", "ema20_distance_pct", "symbol"}
    missing = required - set(df.columns)
    if missing:
        raise SystemExit("CSV trūksta stulpelių: " + ", ".join(sorted(missing)))

    for col in ["pnl_usdt", "volume_ratio", "adx", "ema20_distance_pct"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["direction"] = df["direction"].astype(str).str.upper()
    df = df.dropna(subset=["pnl_usdt"]).copy()

    longs = df[df.direction == "LONG"].copy()
    shorts = df[df.direction == "SHORT"].copy()

    rules = [
        ("A LONG baseline", lambda x: pd.Series(True, index=x.index)),
        ("B Volume >= 1.2", lambda x: x.volume_ratio >= 1.2),
        ("C ADX >= 30", lambda x: x.adx >= 30),
        ("D EMA20 distance >= 1.0%", lambda x: x.ema20_distance_pct >= 1.0),
        ("E Volume >= 1.2 AND ADX >= 30", lambda x: (x.volume_ratio >= 1.2) & (x.adx >= 30)),
        ("F Volume >= 1.2 AND EMA20 >= 1.0%", lambda x: (x.volume_ratio >= 1.2) & (x.ema20_distance_pct >= 1.0)),
        ("G ADX >= 30 AND EMA20 >= 1.0%", lambda x: (x.adx >= 30) & (x.ema20_distance_pct >= 1.0)),
        ("H ALL THREE", lambda x: (x.volume_ratio >= 1.2) & (x.adx >= 30) & (x.ema20_distance_pct >= 1.0)),
    ]

    rows = []
    print("\n=== LONG FILTRŲ KOMBINACIJOS ===")
    for name, fn in rules:
        chosen = longs[fn(longs)].copy()
        s = stats(chosen)
        rows.append({"variant": name, **s})
        print(f"\n{name}")
        print(" ", s)
        if not chosen.empty:
            print("  Sandoriai:", ", ".join(f'{r.symbol}#{r.Index}' for r in chosen.reset_index().itertuples()))

    result = pd.DataFrame(rows)
    out = path.with_name("strategy_filter_combinations.csv")
    result.to_csv(out, index=False)

    print("\n=== BENDRAS PORTFELIO PALYGINIMAS: LONG FILTRAS + VISI SHORT ===")
    combined_rows = []
    baseline_all = pd.concat([longs, shorts])
    print("Dabartinis LONG + SHORT:", stats(baseline_all))
    for name, fn in rules:
        selected_long = longs[fn(longs)]
        combined = pd.concat([selected_long, shorts])
        s = stats(combined)
        combined_rows.append({"variant": name + " + SHORT unchanged", **s})
        print(f"{name} + SHORT unchanged: {s}")

    combined_out = path.with_name("strategy_filter_portfolio_combinations.csv")
    pd.DataFrame(combined_rows).to_csv(combined_out, index=False)

    print("\n=== DIDŽIAUSIO LONG LAIMĖTOJO JAUTRUMO TESTAS ===")
    if not longs.empty:
        biggest_idx = longs.pnl_usdt.idxmax()
        biggest = longs.loc[biggest_idx]
        print(f"Didžiausias LONG laimėtojas: {biggest.symbol}, P/L={biggest.pnl_usdt:.2f} USDT")
        without_biggest = longs.drop(index=biggest_idx)
        print("LONG be šio vieno sandorio:", stats(without_biggest))
        print("Visi sandoriai be šio vieno LONG:", stats(pd.concat([without_biggest, shorts])))
    print("\nCSV ataskaitos:")
    print(out)
    print(combined_out)
    print("\nPASTABA: retrospektyvus esamų sandorių atrinkimas, ne pilna strategijos simuliacija.")
    print("Neįtraukiami neegzistavę įėjimai; SL/TP/trailing, dydis, slippage ir mokesčiai nepermodeliuojami.")
    print("8 LONG kombinacijų palyginimas su 17 LONG ir 5 SHORT yra maža imtis; rezultatai nėra įrodymas.")

if __name__ == "__main__":
    main()
