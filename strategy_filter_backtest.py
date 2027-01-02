#!/usr/bin/env python3
# Read-only historical entry-filter backtest for the autotrading PAPER database.
import argparse
import csv
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path.home() / "autotrading" / "current" / "paper_trading.sqlite3"

def parse_ts(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None

def num(row, key):
    try:
        value = row[key]
        return float(value) if value is not None else None
    except (KeyError, TypeError, ValueError):
        return None

def main():
    ap = argparse.ArgumentParser(description="Read-only historical entry filter test")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="SQLite DB path")
    ap.add_argument("--out", default="strategy_filter_backtest.csv", help="CSV report path")
    ap.add_argument("--max-snapshot-age", type=int, default=10, help="Maximum snapshot age in minutes")
    args = ap.parse_args()

    db_path = Path(args.db).expanduser()
    if not db_path.is_file():
        raise SystemExit(f"DB nerasta: {db_path}")

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"trades", "market_snapshots"}.issubset(tables):
        raise SystemExit("DB trūksta trades arba market_snapshots lentelės.")

    trades = con.execute("""
        SELECT id,symbol,entry_ts,exit_ts,entry,exit,qty,pnl,reason,direction,
               margin,leverage,entry_fee,exit_fee,tp_activated
        FROM trades
        WHERE entry_ts IS NOT NULL AND entry_ts<>''
        ORDER BY entry_ts
    """).fetchall()
    snapshots = con.execute("""
        SELECT ts,symbol,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,
               volume_ratio,action,confidence,gate_passed,gate_reason
        FROM market_snapshots
        WHERE ts IS NOT NULL
        ORDER BY ts
    """).fetchall()

    by_symbol = {}
    for snap in snapshots:
        by_symbol.setdefault(snap["symbol"], []).append(snap)

    records = []
    matched = 0
    for t in trades:
        entry_dt = parse_ts(t["entry_ts"])
        if not entry_dt:
            continue
        candidates = by_symbol.get(t["symbol"], [])
        best = None
        best_dt = None
        for snap in candidates:
            snap_dt = parse_ts(snap["ts"])
            if not snap_dt or snap_dt > entry_dt:
                continue
            if best_dt is None or snap_dt > best_dt:
                best, best_dt = snap, snap_dt
        age_min = (entry_dt - best_dt).total_seconds() / 60 if best_dt else None
        if best is not None and age_min is not None and age_min <= args.max_snapshot_age:
            matched += 1
        else:
            best = None

        direction = (t["direction"] or "LONG").upper()
        pnl = num(t, "pnl")
        margin = num(t, "margin")
        if not margin or margin <= 0:
            qty, entry, lev = num(t, "qty"), num(t, "entry"), num(t, "leverage")
            margin = (qty * entry / lev) if qty and entry and lev and lev > 0 else None
        roi = (pnl / margin * 100) if pnl is not None and margin and margin > 0 else None

        rsi = num(best, "rsi") if best else None
        adx = num(best, "adx") if best else None
        macd = num(best, "macd_hist") if best else None
        vol = num(best, "volume_ratio") if best else None
        price = num(best, "price") if best else None
        ema20 = num(best, "ema20") if best else None
        ema_dist = abs(price / ema20 - 1) * 100 if price and ema20 and ema20 != 0 else None

        # Scenario B: avoid stretched entries and late RSI entries.
        b_pass = None
        if best is not None:
            b_pass = (
                rsi is not None and ema_dist is not None
                and (rsi <= 65 if direction == "LONG" else rsi >= 35)
                and ema_dist <= 1.2
            )

        # Scenario C: B plus directional MACD and minimum trend/volume confirmation.
        c_pass = None
        if best is not None:
            macd_ok = (macd is not None and (macd >= 0 if direction == "LONG" else macd <= 0))
            c_pass = bool(b_pass and adx is not None and adx >= 18
                          and vol is not None and vol >= 0.65 and macd_ok)

        records.append({
            "trade_id": t["id"], "symbol": t["symbol"], "direction": direction,
            "entry_ts": t["entry_ts"], "exit_ts": t["exit_ts"] or "",
            "entry": t["entry"], "exit": t["exit"], "pnl_usdt": pnl,
            "margin_usdt": margin, "roi_pct": roi, "reason": t["reason"] or "",
            "snapshot_age_min": round(age_min, 2) if age_min is not None else "",
            "rsi": rsi, "adx": adx, "macd_hist": macd, "volume_ratio": vol,
            "ema20_distance_pct": round(ema_dist, 4) if ema_dist is not None else "",
            "scenario_B_pass": b_pass if b_pass is not None else "NO_DATA",
            "scenario_C_pass": c_pass if c_pass is not None else "NO_DATA",
            "snapshot_found": bool(best),
        })

    def summary(label, predicate):
        eligible = [r for r in records if r["pnl_usdt"] is not None and predicate(r)]
        closed = [r for r in eligible if r["exit_ts"]]
        pnls = [r["pnl_usdt"] for r in closed]
        wins = sum(x > 0 for x in pnls)
        gross_win = sum(x for x in pnls if x > 0)
        gross_loss = abs(sum(x for x in pnls if x < 0))
        roi_sum = sum(r["roi_pct"] for r in closed if r["roi_pct"] is not None)
        print(f"\n{label}")
        print(f"  Sandorių su rezultatu: {len(closed)}")
        print(f"  Laimėti / pralaimėti: {wins} / {len(closed)-wins}")
        print(f"  Win rate: {wins/len(closed)*100:.1f}%" if closed else "  Win rate: n/a")
        print(f"  P/L suma: {sum(pnls):+.2f} USDT")
        print(f"  Profit factor: {gross_win/gross_loss:.2f}" if gross_loss else "  Profit factor: n/a")
        print(f"  ROI procentų suma (ne sudėtinė grąža): {roi_sum:+.2f}%")

    closed_records = [r for r in records if r["exit_ts"] and r["pnl_usdt"] is not None]
    summary("A – dabartiniai faktiniai sandoriai", lambda r: True)
    summary("B – filtras: RSI + EMA20 atstumas", lambda r: r["scenario_B_pass"] is True)
    summary("C – B + ADX + volume + kryptinis MACD", lambda r: r["scenario_C_pass"] is True)

    no_data = sum(not r["snapshot_found"] for r in records)
    print("\nDuomenų kokybė")
    print(f"  Sandorių įrašų: {len(records)}; uždarytų su P/L: {len(closed_records)}")
    print(f"  Įėjimo snapshot rasta (iki {args.max_snapshot_age} min.): {matched}")
    print(f"  Be tinkamo snapshot: {no_data}")
    print("\nSVARBU: B/C yra tik retrospektyvus įėjimo filtrų patikrinimas.")
    print("Tai nėra pilna prekybos simuliacija: nepermodeliuojami SL/TP/trailing,")
    print("neįtraukiami praleistų įėjimų alternatyvūs sandoriai ir nevertinamas slippage.")
    print("Filtrų rezultatai galioja tik sandoriams, kurių įėjimo snapshot duomenys išlikę.")

    out = Path(args.out).expanduser()
    if not out.is_absolute():
        out = Path.cwd() / out
    fields = list(records[0].keys()) if records else ["trade_id"]
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    print(f"\nCSV ataskaita: {out}")
    con.close()

if __name__ == "__main__":
    main()
