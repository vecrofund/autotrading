#!/usr/bin/env python3
"""
LENS2 TP/SL replay using public Bybit linear-perpetual 15m candles.
Read-only with respect to the bot and its database. No orders are placed.

Assumptions:
- 300 USDT starting balance; 9 USDT margin per signal; 10x => 90 USDT notional.
- TP +80% ROI on margin => +8% underlying price move.
- SL -50% ROI on margin => -5% underlying price move.
- 12h maximum holding period.
- Entry is the signal's recorded entry_price.
- To avoid using the part of a 15m candle that may have occurred before the
  signal, replay starts with the next 15m candle.
- If TP and SL are both inside the same candle, SL is assumed first.
- Costs: 0.055% fee + 0.020% slippage per side (0.15% round trip).
- Signals are simulated independently; overlapping capital is not constrained.
"""
import csv, json, math, os, sys, time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    print("ERROR: requests missing. Install with: python3 -m pip install requests")
    sys.exit(2)

BASE = "https://api.bybit.com/v5/market/kline"
INTERVAL_MS = 15 * 60 * 1000
HORIZON_MS = 12 * 60 * 60 * 1000
NOTIONAL = 90.0
MARGIN = 9.0
TP_MOVE = 0.08
SL_MOVE = 0.09
FEE_PER_SIDE = 0.00055
SLIP_PER_SIDE = 0.00020
ROUND_TRIP_COST_RATE = 2 * (FEE_PER_SIDE + SLIP_PER_SIDE)
COST_USDT = NOTIONAL * ROUND_TRIP_COST_RATE
SLEEP_SEC = 0.12

def find_input():
    candidates = [
        Path(__file__).with_name("lens_replay_signals.csv"),
        Path.home() / "autotrading/research/lens_replay/lens_replay_signals.csv",
        Path.home() / "Downloads/lens_replay_signals.csv",
    ]
    for x in candidates:
        if x.exists():
            return x
    print("ERROR: nerastas lens_replay_signals.csv. Padėk jį šalia šio skripto.")
    sys.exit(2)

def ms(ts):
    return int(datetime.fromisoformat(ts.replace("Z","+00:00")).timestamp() * 1000)

def iso(msv):
    return datetime.fromtimestamp(msv/1000, tz=timezone.utc).isoformat()

def fetch_symbol(session, symbol, start_ms, end_ms):
    # Request chunks of <=800 15m candles to stay below Bybit's 1000 limit.
    bars = {}
    chunk_ms = 800 * INTERVAL_MS
    cur = start_ms
    while cur <= end_ms:
        stop = min(end_ms, cur + chunk_ms - 1)
        params = {"category":"linear","symbol":symbol,"interval":"15",
                  "start":cur,"end":stop,"limit":1000}
        data = None
        for attempt in range(6):
            try:
                resp = session.get(BASE, params=params, timeout=25)
                resp.raise_for_status()
                data = resp.json()
                if data.get("retCode") == 0:
                    break
                msg = data.get("retMsg","unknown Bybit error")
                if data.get("retCode") in (10006, 10016):
                    time.sleep(1.0 + attempt)
                    continue
                raise RuntimeError(f"Bybit retCode={data.get('retCode')}: {msg}")
            except Exception:
                if attempt == 5:
                    raise
                time.sleep(0.7 * (attempt + 1))
        for row in data.get("result",{}).get("list",[]):
            t = int(row[0])
            bars[t] = (float(row[1]),float(row[2]),float(row[3]),float(row[4]))
        cur = stop + 1
        time.sleep(SLEEP_SEC)
    return [(t,*bars[t]) for t in sorted(bars)]

def simulate(row, bars):
    symbol, ts, direction, entry = row["symbol"], row["signal_ts"], row["direction"], float(row["entry_price"])
    t0 = ms(ts)
    first_bar = ((t0 // INTERVAL_MS) + 1) * INTERVAL_MS
    deadline = t0 + HORIZON_MS
    if entry <= 0 or direction not in ("LONG","SHORT"):
        return None
    if direction == "LONG":
        tp, sl = entry*(1+TP_MOVE), entry*(1-SL_MOVE)
    else:
        tp, sl = entry*(1-TP_MOVE), entry*(1+SL_MOVE)

    used = [b for b in bars if first_bar <= b[0] <= deadline]
    outcome, exit_price, exit_ts = "TIMEOUT", None, None
    for bt, op, hi, lo, cl in used:
        if direction == "LONG":
            hit_sl, hit_tp = lo <= sl, hi >= tp
        else:
            hit_sl, hit_tp = hi >= sl, lo <= tp
        if hit_sl:  # conservative when both touched in one candle
            outcome, exit_price, exit_ts = "SL", sl, bt
            break
        if hit_tp:
            outcome, exit_price, exit_ts = "TP", tp, bt
            break
    if exit_price is None:
        if not used:
            return None
        bt, op, hi, lo, cl = used[-1]
        exit_price, exit_ts = cl, bt
    signed_return = (exit_price/entry - 1) * (1 if direction=="LONG" else -1)
    gross = NOTIONAL * signed_return
    net = gross - COST_USDT
    return {
        "symbol":symbol,"signal_ts":ts,"direction":direction,"entry_price":entry,
        "tp_price":tp,"sl_price":sl,"outcome":outcome,"exit_ts":iso(exit_ts),
        "exit_price":exit_price,"gross_pnl_usdt":gross,"cost_usdt":COST_USDT,
        "net_pnl_usdt":net,"net_roi_on_margin_pct":net/MARGIN*100,
        "bars_checked":len(used)
    }

def main():
    inp = find_input()
    with inp.open(newline="",encoding="utf-8-sig") as f:
        all_rows = list(csv.DictReader(f))
    rows = [r for r in all_rows if r.get("lens2_buy","0").strip() in ("1","true","True")]
    if not rows:
        print("ERROR: CSV has no lens2_buy=1 signals.")
        sys.exit(2)

    by_symbol = defaultdict(list)
    for r in rows:
        by_symbol[r["symbol"]].append(r)
    print(f"Input: {inp}")
    print(f"LENS2 signals: {len(rows)} | symbols: {len(by_symbol)}")
    print("Downloading public Bybit linear 15m candles; this may take a few minutes...")
    session = requests.Session()
    session.headers.update({"User-Agent":"LENS2-paper-research/1.0"})
    all_results, errors = [], []
    for idx, (symbol, sr) in enumerate(sorted(by_symbol.items()),1):
        start = min(ms(r["signal_ts"]) for r in sr)
        end = max(ms(r["signal_ts"]) for r in sr) + HORIZON_MS
        try:
            bars = fetch_symbol(session, symbol, start, end)
            for r in sr:
                result = simulate(r,bars)
                if result:
                    all_results.append(result)
        except Exception as e:
            errors.append((symbol,str(e)))
        if idx % 20 == 0 or idx == len(by_symbol):
            print(f"Fetched {idx}/{len(by_symbol)} symbols | simulated {len(all_results)} | errors {len(errors)}")

    outdir = inp.parent / "lens2_tp_sl_replay"
    outdir.mkdir(parents=True,exist_ok=True)
    detail = outdir / "lens2_tp_sl_trades.csv"
    if all_results:
        with detail.open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=list(all_results[0].keys()))
            w.writeheader(); w.writerows(all_results)

    def stats(items):
        n=len(items); wins=sum(x["net_pnl_usdt"]>0 for x in items)
        pnl=sum(x["net_pnl_usdt"] for x in items)
        gp=sum(x["net_pnl_usdt"] for x in items if x["net_pnl_usdt"]>0)
        gl=-sum(x["net_pnl_usdt"] for x in items if x["net_pnl_usdt"]<0)
        return {"trades":n,"wins":wins,"losses":n-wins,
                "win_rate_pct":100*wins/n if n else 0,
                "net_pnl_usdt":pnl,"avg_net_pnl_usdt":pnl/n if n else 0,
                "profit_factor":gp/gl if gl else None,
                "ending_balance_if_independent_300_start":300+pnl}
    groups={"ALL":all_results,
            "LONG":[x for x in all_results if x["direction"]=="LONG"],
            "SHORT":[x for x in all_results if x["direction"]=="SHORT"]}
    for o in ("TP","SL","TIMEOUT"):
        groups[o]=[x for x in all_results if x["outcome"]==o]
    summary={k:stats(v) for k,v in groups.items()}
    summary["assumptions"]={"margin_usdt":MARGIN,"notional_usdt":NOTIONAL,
        "leverage":10,"tp_roi_margin_pct":80,"sl_roi_margin_pct":-90,
        "tp_price_move_pct":8,"sl_price_move_pct":-9,"horizon_hours":12,
        "round_trip_cost_pct_notional":ROUND_TRIP_COST_RATE*100,
        "cost_per_trade_usdt":COST_USDT,
        "same_candle_both_hit":"SL first",
        "overlapping_positions_capital_constrained":False,
        "signals_missing_candle_data":len(rows)-len(all_results)}
    (outdir/"lens2_tp_sl_summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    if errors:
        (outdir/"download_errors.txt").write_text("\n".join(f"{s}: {e}" for s,e in errors),encoding="utf-8")
    print("\nRESULTS (independent 9 USDT margin / 90 USDT notional per signal)")
    for k in ("ALL","LONG","SHORT","TP","SL","TIMEOUT"):
        s=summary[k]
        print(f'{k:7s} N={s["trades"]:4d} win={s["win_rate_pct"]:6.2f}% net={s["net_pnl_usdt"]:9.2f} USDT PF={s["profit_factor"]}')
    print(f"Signals without sufficient candles: {summary['assumptions']['signals_missing_candle_data']}")
    print(f"Download errors: {len(errors)}")
    print(f"Files: {outdir}")
    print("NOTE: independent signals, no overlapping-position/capital cap; 12h timeout close; not live execution.")

if __name__=="__main__":
    main()
