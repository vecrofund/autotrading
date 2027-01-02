#!/usr/bin/env python3
"""
LENS 1.0 vs LENS 2.0 historical shadow replay.
READ-ONLY: never modifies the trading database and never places orders.

Candidate universe:
  market_mtf_decision_snapshots rows with timeframe=15m and candidate_action BUY/SELL.
LENS 1.0:
  uses signal_lens_reviews when present; otherwise the recorded gate_passed/gate_reason
  in the 15m decision snapshot.
LENS 2.0:
  provisional, deterministic 15-module shadow rules. Modules without source data
  (CVD, OI, liquidation data) are UNKNOWN, never PASS.
Outcome:
  common forward mark-to-market after 1h/4h/12h from signal close, with configurable
  round-trip fee+slippage deduction. This is NOT a reconstruction of the bot's
  three-stage stop/target execution. It makes the candidate sets comparable.
"""
from __future__ import annotations
import argparse, csv, json, math, os, re, sqlite3, sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

LENS_KEYS = (
    "LENS_TREND_ALIGNMENT", "LENS_MOMENTUM_VOLUME", "LENS_PULLBACK_ENTRY",
    "LENS_BREAKOUT_CONFIRMATION", "LENS_EXHAUSTION_GUARD",
)
MODULES = (
    "liquidity_sweep", "failed_breakout", "breakout_retest", "fvg_order_block",
    "vwap", "relative_strength", "btc_correlation", "cvd_divergence",
    "open_interest", "volatility_squeeze", "mean_reversion", "trend_pullback",
    "market_structure_shift", "liquidation_cascade", "statistical_momentum",
)

def parse_env_db():
    env = Path.home() / "autotrading" / ".env"
    if env.exists():
        for line in env.read_text(errors="ignore").splitlines():
            if line.strip().startswith("DB_PATH="):
                value = line.split("=", 1)[1].strip().strip('"').strip("'")
                if value:
                    p = Path(value).expanduser()
                    return p if p.is_absolute() else Path.home() / "autotrading" / p
    return Path.home() / "autotrading" / "version" / "v5.10.7.3" / "paper_trading.sqlite3"

def fnum(x, default=None):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default

def jload(s):
    try:
        return json.loads(s) if s else {}
    except Exception:
        return {}

def iso_ms(ms):
    return datetime.fromtimestamp(float(ms) / 1000, tz=timezone.utc).isoformat()

def table_exists(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

def columns(con, table):
    return {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}

def pct(a, b, direction):
    if not a or not b:
        return None
    raw = (b / a - 1.0) * 100.0
    return raw if direction == "LONG" else -raw

def group_for(name):
    if name in ("liquidity_sweep", "failed_breakout", "breakout_retest",
                "fvg_order_block", "market_structure_shift"):
        return "STRUCTURE_LIQUIDITY"
    if name in ("vwap", "relative_strength", "btc_correlation",
                "cvd_divergence", "open_interest", "liquidation_cascade"):
        return "MARKET_FLOW"
    if name in ("volatility_squeeze", "mean_reversion", "statistical_momentum"):
        return "QUANT"
    return "TREND"

def evaluate_lens2(snap, feat, candles, btc_bars):
    """Causal rules: only candles at or before the snapshot are used."""
    direction = "LONG" if str(snap.get("candidate_action", "")).upper() == "BUY" else "SHORT"
    close = fnum(snap.get("close")) or fnum(snap.get("decision_price"))
    high, low = fnum(snap.get("high")), fnum(snap.get("low"))
    op = fnum(snap.get("open"))
    atr = fnum(snap.get("atr"))
    e20, e50 = fnum(snap.get("ema20")), fnum(snap.get("ema50"))
    rsi, adx = fnum(snap.get("rsi")), fnum(snap.get("adx"))
    vol = fnum(snap.get("volume_ratio"))
    support, resistance = fnum(snap.get("support_20")), fnum(snap.get("resistance_20"))
    bars = candles
    result = {}
    def put(k, val, reason):
        result[k] = {"status": "UNKNOWN" if val is None else ("PASS" if val else "FAIL"), "reason": reason}
    # 1. Liquidity sweep: wick crosses prior 20-bar extreme and closes back inside.
    if len(bars) >= 21 and high is not None and low is not None and close is not None:
        prior = bars[-21:-1]
        p_hi, p_lo = max(x["high"] for x in prior), min(x["low"] for x in prior)
        ok = (low < p_lo and close > p_lo) if direction == "LONG" else (high > p_hi and close < p_hi)
        put("liquidity_sweep", ok, f"prior20 high={p_hi:.8g} low={p_lo:.8g}")
    else: put("liquidity_sweep", None, "reikia >=21 uždarytų 15m žvakių")
    # 2. Failed breakout: sweep beyond support/resistance, then close back.
    if None not in (high, low, close, support, resistance):
        ok = (low < support and close > support) if direction == "LONG" else (high > resistance and close < resistance)
        put("failed_breakout", ok, "reikalauja lygio pramušimo ir užsidarymo atgal")
    else: put("failed_breakout", None, "trūksta OHLC arba support/resistance")
    # 3. Breakout + retest: prior 8-bar break and latest candle touches level and closes in direction.
    if len(bars) >= 10 and None not in (close, atr, support, resistance):
        prior = bars[-10:-1]
        if direction == "LONG":
            level = resistance
            broke = any(x["close"] > level for x in prior[:-1])
            retest = low is not None and low <= level + .25*atr and close > level
        else:
            level = support
            broke = any(x["close"] < level for x in prior[:-1])
            retest = high is not None and high >= level - .25*atr and close < level
        put("breakout_retest", bool(broke and retest), "ankstesnis prasiveržimas + dabartinis retestas")
    else: put("breakout_retest", None, "trūksta istorinių žvakių arba ATR/lygių")
    # 4. FVG / order block proxy: 3-candle gap + opposite candle block proxy.
    if len(bars) >= 3:
        a, b, c = bars[-3], bars[-2], bars[-1]
        bull_gap = c["low"] > a["high"]
        bear_gap = c["high"] < a["low"]
        ok = bull_gap if direction == "LONG" else bear_gap
        put("fvg_order_block", ok, "3 žvakių FVG proxy; tai nėra pilnas ICT order-block modelis")
    else: put("fvg_order_block", None, "trūksta 3 žvakių")
    # 5. VWAP: prefer stored feature vwap; otherwise calculate rolling 96-bar VWAP.
    vwap = fnum(feat.get("vwap"))
    if vwap is None and len(bars) >= 4:
        tail = bars[-96:]
        den = sum(max(0.0, x["volume"]) for x in tail)
        if den > 0:
            vwap = sum(((x["high"]+x["low"]+x["close"])/3)*x["volume"] for x in tail)/den
    put("vwap", None if vwap is None or close is None else (close > vwap if direction=="LONG" else close < vwap),
        f"close={close}; vwap={vwap}")
    # 6. Relative strength: symbol 4h return vs BTC 4h return (needs enough BTC and symbol candles).
    if len(bars) >= 17 and len(btc_bars) >= 17:
        symret = (bars[-1]["close"]/bars[-17]["close"]-1)*100
        btcret = (btc_bars[-1]["close"]/btc_bars[-17]["close"]-1)*100
        ok = symret > btcret if direction == "LONG" else symret < btcret
        put("relative_strength", ok, f"symbol 4h={symret:.3f}% BTC 4h={btcret:.3f}%")
    else: put("relative_strength", None, "trūksta 4h simbolio/BTC istorijos")
    # 7. BTC correlation + direction: correlation over 32 x 15m returns, and BTC direction.
    if len(bars) >= 33 and len(btc_bars) >= 33:
        # Match by candle timestamp, then compute Pearson correlation on 32 returns.
        bmap={x["dt"]:x["close"] for x in btc_bars}
        aligned=[]
        for i in range(1,len(bars)):
            prev,cur=bars[i-1],bars[i]
            bp=bmap.get(prev["dt"]); bc=bmap.get(cur["dt"])
            if bp and bc and prev["close"]>0 and bp>0:
                aligned.append(((cur["close"]/prev["close"])-1, (bc/bp)-1))
        aligned=aligned[-32:]
        if len(aligned)>=20:
            xs=[x[0] for x in aligned]; ys=[x[1] for x in aligned]
            mx=sum(xs)/len(xs); my=sum(ys)/len(ys)
            vx=sum((x-mx)**2 for x in xs); vy=sum((y-my)**2 for y in ys)
            corr=sum((x-mx)*(y-my) for x,y in aligned)/math.sqrt(vx*vy) if vx>0 and vy>0 else 0.0
            btc_move=sum(ys)
            same_dir=(btc_move>=0 if direction=="LONG" else btc_move<=0)
            put("btc_correlation", bool(corr>=0.35 and same_dir),
                f"corr32={corr:.3f}; BTC 8h cumulative={btc_move*100:.3f}%")
        else: put("btc_correlation", None, "mažiau nei 20 suderintų grąžų")
    else: put("btc_correlation", None, "trūksta suderintų BTC/simbolio žvakių")
    # 8-9-14 need trade tape / OI / liquidation stream not stored in ordinary OHLC.
    put("cvd_divergence", None, "DB nėra patikimų trade-tape CVD duomenų")
    put("open_interest", None, "DB nėra istorinių Open Interest duomenų")
    # 10. Volatility squeeze: BB width currently expanding after recent compression.
    if len(bars) >= 40:
        closes=[x["close"] for x in bars]
        def bb_width(seq):
            m=sum(seq)/len(seq)
            sd=(sum((x-m)**2 for x in seq)/len(seq))**.5
            return 4*sd/m*100 if m else None
        width=bb_width(closes[-20:])
        prev_width=bb_width(closes[-40:-20])
        compressed=(width is not None and prev_width is not None and width < prev_width*0.85)
        directional=None if e20 is None or close is None else ((close>e20) if direction=="LONG" else (close<e20))
        put("volatility_squeeze", bool(compressed and directional) if directional is not None else None,
            f"BB width current={width}; previous={prev_width}")
    else: put("volatility_squeeze", None, "reikia >=40 žvakių")
    # 11. Mean reversion: z-score to 20-bar mean, directional extreme.
    if len(bars) >= 20:
        cs=[x["close"] for x in bars[-20:]]
        m=sum(cs)/20; sd=(sum((x-m)**2 for x in cs)/20)**.5
        z=(close-m)/sd if sd else 0
        ok=(z <= -1.5) if direction=="LONG" else (z >= 1.5)
        put("mean_reversion", ok, f"20-bar z-score={z:.2f}")
    else: put("mean_reversion", None, "reikia >=20 žvakių")
    # 12. Trend pullback: aligned EMA and price within 0.8 ATR of EMA20.
    if None not in (close,e20,e50,atr) and atr>0:
        aligned=(close>e20>e50) if direction=="LONG" else (close<e20<e50)
        dist=(close-e20)/atr if direction=="LONG" else (e20-close)/atr
        put("trend_pullback", bool(aligned and 0 <= dist <= .8), f"EMA20 distance={dist:.2f} ATR; aligned={aligned}")
    else: put("trend_pullback", None, "trūksta EMA/ATR")
    # 13. Market structure shift: close breaks prior 10-bar swing extreme.
    if len(bars)>=12:
        prev=bars[-12:-1]
        ok=(close>max(x["high"] for x in prev)) if direction=="LONG" else (close<min(x["low"] for x in prev))
        put("market_structure_shift", ok, "close breaks prior 11-bar swing")
    else: put("market_structure_shift", None, "reikia >=12 žvakių")
    put("liquidation_cascade", None, "DB nėra istorinių likvidacijų srauto")
    # 15. Statistical momentum: 4h directional return and positive/negative 1h return.
    if len(bars)>=17:
        ret=(close/bars[-17]["close"]-1)*100
        ok=ret>0 if direction=="LONG" else ret<0
        put("statistical_momentum", ok, f"4h return={ret:.3f}%")
    else: put("statistical_momentum", None, "reikia >=17 žvakių")
    passed=[k for k,v in result.items() if v["status"]=="PASS"]
    groups={group_for(k) for k in passed}
    # Provisional LENS2 admission rule: >=3 PASS across >=2 independent groups.
    # This is intentionally a testable baseline, not a validated optimum.
    accepted=len(passed)>=3 and len(groups)>=2
    return direction, accepted, result, len(passed), len(groups)

def summarize(name, rows, horizon):
    vals=[r[f"net_{horizon}h_pct"] for r in rows if r.get(f"net_{horizon}h_pct") is not None]
    if not vals:
        return {"set":name,"signals":len(rows),"scored":0,"wins":0,"win_rate_pct":None,"avg_net_pct":None,"sum_net_pct":None}
    return {"set":name,"signals":len(rows),"scored":len(vals),"wins":sum(x>0 for x in vals),
            "win_rate_pct":100*sum(x>0 for x in vals)/len(vals),
            "avg_net_pct":sum(vals)/len(vals),"sum_net_pct":sum(vals)}

def main():
    ap=argparse.ArgumentParser(description="Read-only LENS 1.0 vs provisional LENS 2.0 shadow replay")
    ap.add_argument("--db", default=str(parse_env_db()), help="SQLite DB path (read-only)")
    ap.add_argument("--out-dir", default=str(Path.home()/"autotrading"/"research"/"lens_replay"), help="output directory")
    ap.add_argument("--fee-rate", type=float, default=0.00055, help="fee per side, e.g. 0.00055")
    ap.add_argument("--slippage", type=float, default=0.00020, help="slippage per side")
    ap.add_argument("--min-lens1-passes", type=int, default=2)
    args=ap.parse_args()
    db=Path(args.db).expanduser()
    if not db.is_file():
        print(f"ERROR: DB nerasta: {db}",file=sys.stderr); return 2
    out=Path(args.out_dir).expanduser(); out.mkdir(parents=True,exist_ok=True)
    con=sqlite3.connect(f"file:{db}?mode=ro",uri=True); con.row_factory=sqlite3.Row
    try:
        if not table_exists(con,"market_candles"):
            print("ERROR: DB trūksta market_candles lentelės.",file=sys.stderr); return 3
        # Prefer market_snapshots: it records every 15m candidate BUY/SELL,
        # including candidates rejected by the entry gate. This is the key
        # requirement for measuring LENS2-only opportunities.
        if table_exists(con,"market_snapshots"):
            mcols=columns(con,"market_snapshots")
            needed={"ts","symbol","action","gate_passed","gate_reason"}
            if not needed.issubset(mcols):
                print("ERROR: market_snapshots schema neatpažintas",file=sys.stderr); return 4
            snaps=[dict(r) for r in con.execute("""SELECT * FROM market_snapshots
                WHERE upper(coalesce(action,'')) IN ('BUY','SELL')
                ORDER BY ts,symbol,id""")]
            source_table="market_snapshots"
        elif table_exists(con,"market_mtf_decision_snapshots"):
            snapcols=columns(con,"market_mtf_decision_snapshots")
            if not {"timeframe","candidate_action","symbol","decision_candle_close_ms"}.issubset(snapcols):
                print("ERROR: market_mtf_decision_snapshots schema neatpažintas",file=sys.stderr); return 4
            snaps=[dict(r) for r in con.execute("""SELECT * FROM market_mtf_decision_snapshots
                WHERE lower(timeframe) IN ('15m','15') AND upper(coalesce(candidate_action,'')) IN ('BUY','SELL')
                ORDER BY decision_candle_close_ms,symbol,id""")]
            source_table="market_mtf_decision_snapshots"
        else:
            print("ERROR: DB nerasta market_snapshots arba market_mtf_decision_snapshots.",file=sys.stderr); return 3
        if not snaps:
            print("ERROR: DB nerasta BUY/SELL kandidatų signalų istorijoje.",file=sys.stderr)
            return 5
        # Optional exact LENS1 reviews.
        lens_reviews={}
        if table_exists(con,"signal_lens_reviews"):
            lc=columns(con,"signal_lens_reviews")
            if {"symbol","candle_ts","direction","lens_key","passed"}.issubset(lc):
                for rr in con.execute("SELECT symbol,candle_ts,direction,lens_key,passed FROM signal_lens_reviews"):
                    x=dict(rr); key=(x["symbol"],x["candle_ts"],x["direction"])
                    lens_reviews.setdefault(key,{})[x["lens_key"]]=bool(x["passed"])
        # Preload candle history by symbol.
        allsyms=sorted({x["symbol"] for x in snaps}|{"BTCUSDT"})
        candle_map={}
        for sym in allsyms:
            rows=con.execute("""SELECT candle_ts,open,high,low,close,volume FROM market_candles
                WHERE symbol=? ORDER BY candle_ts""",(sym,)).fetchall()
            parsed=[]
            for rr in rows:
                d=dict(rr)
                try:
                    ts=datetime.fromisoformat(str(d["candle_ts"]).replace("Z","+00:00"))
                    if ts.tzinfo is None: ts=ts.replace(tzinfo=timezone.utc)
                    d["dt"]=ts.astimezone(timezone.utc)
                    for k in ("open","high","low","close","volume"): d[k]=fnum(d[k],0.0)
                    if d["close"]>0: parsed.append(d)
                except Exception: pass
            candle_map[sym]=parsed
        fee_cost=(args.fee_rate+args.slippage)*2*100.0
        results=[]
        for s in snaps:
            sym=s["symbol"]
            action=str(s.get("candidate_action") or s.get("action") or "").upper()
            direction="LONG" if action=="BUY" else "SHORT"
            if source_table=="market_snapshots":
                try:
                    dt=datetime.fromisoformat(str(s["ts"]).replace("Z","+00:00"))
                    if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
                    dt=dt.astimezone(timezone.utc)
                except Exception:
                    continue
            else:
                close_ms=fnum(s.get("decision_candle_close_ms"))
                if close_ms is None: continue
                dt=datetime.fromtimestamp(close_ms/1000,tz=timezone.utc)
            bars_all=candle_map.get(sym,[])
            past=[b for b in bars_all if b["dt"]<=dt]
            future=[b for b in bars_all if b["dt"]>dt]
            feat=jload(s.get("features_json")); ctx=jload(s.get("context_json"))
            # Normalize both snapshot schemas into the same LENS2 feature packet.
            snap=dict(s)
            if source_table=="market_snapshots":
                snap["close"]=fnum(s.get("price"))
                snap["open"]=past[-1]["open"] if past else None
                snap["high"]=past[-1]["high"] if past else None
                snap["low"]=past[-1]["low"] if past else None
                snap["volume_ratio"]=fnum(s.get("volume_ratio"))
            else:
                for k in ("open","high","low","close","ema20","ema50","ema200","rsi","adx","macd_hist","atr","volume_ratio","support_20","resistance_20"):
                    if snap.get(k) is None and k in ctx: snap[k]=ctx[k]
                if snap.get("close") is None: snap["close"]=fnum(snap.get("decision_price"))
            for k in ("ema20","ema50","ema200","rsi","adx","macd_hist","atr","volume_ratio","support_20","resistance_20"):
                if snap.get(k) is None and k in s: snap[k]=s.get(k)
            # Exact LENS1 review if present; otherwise use recorded final entry gate.
            key=(sym,dt.isoformat(),direction)
            rev=lens_reviews.get(key)
            if rev is None:
                # Match timestamp variants by normalizing UTC strings.
                rev=next((v for (ss,tt,dd),v in lens_reviews.items()
                          if ss==sym and dd==direction and _same_ts(tt,dt)),None)
            if rev is not None:
                l1_pass=sum(1 for k in LENS_KEYS if rev.get(k,False))
                l1_ok=(l1_pass>=args.min_lens1_passes and all(k in rev for k in LENS_KEYS))
                l1_source="signal_lens_reviews"
            else:
                reason=str(s.get("gate_reason") or "")
                m=re.search(r"LENS\s+.*?:\s*(\d+)\s*/\s*5\s*PASS",reason,re.I)
                l1_pass=int(m.group(1)) if m else None
                l1_ok=bool(s.get("gate_passed")) and (l1_pass is None or l1_pass>=args.min_lens1_passes)
                l1_source="snapshot_gate_passed"
            btc_bars=[b for b in candle_map.get("BTCUSDT",[]) if b["dt"]<=dt]
            l2_dir,l2_ok,l2mods,l2_pass,l2_groups=evaluate_lens2(snap,feat,past,btc_bars)
            row={"symbol":sym,"signal_ts":dt.isoformat(),"direction":direction,
                 "entry_price":fnum(snap.get("close")),"lens1_buy":int(l1_ok),
                 "lens1_passes":l1_pass,"lens1_source":l1_source,
                 "lens2_buy":int(l2_ok),"lens2_passes":l2_pass,"lens2_groups":l2_groups,
                 "lens2_modules_json":json.dumps(l2mods,ensure_ascii=False,separators=(",",":"))}
            entry=row["entry_price"]
            for h in (1,4,12):
                target=dt.timestamp()+h*3600
                nxt=next((b for b in future if b["dt"].timestamp()>=target),None)
                gross=pct(entry,nxt["close"],direction) if entry and nxt else None
                row[f"gross_{h}h_pct"]=gross
                row[f"net_{h}h_pct"]=gross-fee_cost if gross is not None else None
            # 4h forward max favorable/adverse excursion, close-based high/low.
            window=[b for b in future if b["dt"].timestamp()<=dt.timestamp()+4*3600]
            if entry and window:
                if direction=="LONG":
                    row["mfe_4h_pct"]=(max(b["high"] for b in window)/entry-1)*100
                    row["mae_4h_pct"]=(min(b["low"] for b in window)/entry-1)*100
                else:
                    row["mfe_4h_pct"]=(entry/min(b["low"] for b in window)-1)*100
                    row["mae_4h_pct"]=(entry/max(b["high"] for b in window)-1)*100
            else:
                row["mfe_4h_pct"]=row["mae_4h_pct"]=None
            results.append(row)
        sets={
            "LENS1": [r for r in results if r["lens1_buy"]],
            "LENS2": [r for r in results if r["lens2_buy"]],
            "BOTH_AGREE": [r for r in results if r["lens1_buy"] and r["lens2_buy"]],
            "EITHER_UNION": [r for r in results if r["lens1_buy"] or r["lens2_buy"]],
            "LENS2_ONLY": [r for r in results if r["lens2_buy"] and not r["lens1_buy"]],
            "LENS1_ONLY": [r for r in results if r["lens1_buy"] and not r["lens2_buy"]],
        }
        raw=out/"lens_replay_signals.csv"
        if results:
            with raw.open("w",newline="",encoding="utf-8") as f:
                w=csv.DictWriter(f,fieldnames=list(results[0])); w.writeheader(); w.writerows(results)
        summary=[]
        for name,subset in sets.items():
            for h in (1,4,12):
                summary.append(summarize(name,subset,h))
        summary_path=out/"lens_replay_summary.csv"
        with summary_path.open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=list(summary[0])); w.writeheader(); w.writerows(summary)
        # Module pass/unknown counts, useful to see data coverage.
        modstats=[]
        for mod in MODULES:
            statuses=[]
            for r in results:
                d=json.loads(r["lens2_modules_json"]); statuses.append(d[mod]["status"])
            modstats.append({"module":mod,"PASS":statuses.count("PASS"),"FAIL":statuses.count("FAIL"),"UNKNOWN":statuses.count("UNKNOWN")})
        with (out/"lens2_module_coverage.csv").open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=["module","PASS","FAIL","UNKNOWN"]); w.writeheader(); w.writerows(modstats)
        print(f"DB (read-only): {db}")
        print(f"Candidate signals: {len(results)} (source: {source_table})")
        print(f"Outcome cost deducted: {fee_cost:.4f}% round trip (fee={args.fee_rate}, slippage={args.slippage} per side)")
        print("LENS2 admission: >=3 PASS across >=2 groups (provisional; not optimized)")
        print("\nSET | N | scored 4h | win% 4h | avg net 4h% | sum net 4h%")
        for name,subset in sets.items():
            st=summarize(name,subset,4)
            print(f"{name:12} | {st['signals']:4} | {st['scored']:4} | "
                  f"{st['win_rate_pct'] if st['win_rate_pct'] is not None else 'n/a':>7} | "
                  f"{st['avg_net_pct'] if st['avg_net_pct'] is not None else 'n/a':>10} | "
                  f"{st['sum_net_pct'] if st['sum_net_pct'] is not None else 'n/a':>10}")
        print("\nFiles:")
        print(raw); print(summary_path); print(out/"lens2_module_coverage.csv")
        print("\nWARNING: common 1h/4h/12h markout, not actual bot stop/target fills. No overlapping-position or capital constraints.")
        print("LENS2 is a provisional historical rule baseline, not yet validated production logic.")
    finally:
        con.close()

def _same_ts(value, dt):
    try:
        x=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if x.tzinfo is None: x=x.replace(tzinfo=timezone.utc)
        return abs((x.astimezone(timezone.utc)-dt).total_seconds())<2
    except Exception: return False

if __name__=="__main__":
    raise SystemExit(main())
