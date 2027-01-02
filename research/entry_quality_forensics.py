#!/usr/bin/env python3
"""
ENTRY QUALITY FORENSICS — read-only PAPER trading audit.
- Does NOT import or execute bot code.
- Opens SQLite in read-only mode.
- Does NOT modify database, bot, .env, service, or strategy.
- Links closed trades to entry-time snapshots and agent reviews.
- Produces CSV/JSON evidence plus a text report.
"""
import os, sys, json, csv, sqlite3, re, statistics
from pathlib import Path
from datetime import datetime, timezone
from collections import Counter, defaultdict

ROOT = Path.home() / "autotrading"
ENV = ROOT / ".env"

def env_db():
    value = None
    if ENV.exists():
        for line in ENV.read_text(errors="ignore").splitlines():
            m = re.match(r'^\s*DB_PATH\s*=\s*["\']?(.*?)["\']?\s*$', line)
            if m:
                value = m.group(1).strip().strip('"').strip("'")
                break
    if value:
        p = Path(value).expanduser()
        return p if p.is_absolute() else ROOT / p
    cur = ROOT / "current"
    candidates = sorted((ROOT / "version").glob("*/paper_trading.sqlite3"))
    return candidates[-1] if candidates else cur / "paper_trading.sqlite3"

def qi(s):
    return '"' + str(s).replace('"','""') + '"'

def tables(con):
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}

def cols(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({qi(table)})")]

def rows(con, table):
    return [dict(r) for r in con.execute(f"SELECT * FROM {qi(table)}")]

def fnum(x):
    try:
        if x is None or x == "": return None
        v = float(x)
        return v if v == v and abs(v) != float("inf") else None
    except Exception:
        return None

def parse_json(x):
    if isinstance(x, dict): return x
    if not x: return {}
    try:
        v = json.loads(x)
        return v if isinstance(v, dict) else {"_value":v}
    except Exception:
        return {"_raw":str(x)[:2000]}

def parse_ts(x):
    if not x: return None
    try:
        return datetime.fromisoformat(str(x).replace("Z","+00:00")).timestamp()
    except Exception:
        return None

def direction_from_action(x):
    x = str(x or "").upper()
    if x in ("BUY","LONG"): return "LONG"
    if x in ("SELL","SHORT"): return "SHORT"
    return ""

def nearest_snapshot(trade, snapshots):
    sym = str(trade.get("symbol") or "").upper()
    d = str(trade.get("direction") or "").upper()
    t = parse_ts(trade.get("entry_ts"))
    if t is None: return None, None
    candidates = []
    for s in snapshots:
        if str(s.get("symbol") or "").upper() != sym: continue
        st = parse_ts(s.get("ts") or s.get("timestamp") or s.get("candle_ts"))
        if st is None or st > t + 2: continue
        sd = direction_from_action(s.get("action") or s.get("direction"))
        if sd and d and sd != d: continue
        delta = t-st
        if delta <= 15*60+5: candidates.append((delta,s))
    if not candidates: return None, None
    delta, s = min(candidates, key=lambda x:x[0])
    return s, delta

def safe_text(x, limit=1200):
    if x is None: return ""
    if isinstance(x,(dict,list)): x=json.dumps(x,ensure_ascii=False)
    return str(x)[:limit]

def summarize_group(items, key):
    groups=defaultdict(list)
    for x in items:
        v=x.get(key)
        if v is not None and str(v)!="": groups[str(v)].append(x)
    out=[]
    for name, arr in sorted(groups.items(), key=lambda z:(-len(z[1]),z[0])):
        pnls=[fnum(x.get("pnl")) for x in arr]
        pnls=[v for v in pnls if v is not None]
        wins=sum(v>0 for v in pnls)
        out.append({"group":name,"trades":len(arr),"scored":len(pnls),
                    "wins":wins,"win_rate_pct":round(100*wins/len(pnls),2) if pnls else None,
                    "net_pnl":round(sum(pnls),6) if pnls else None,
                    "avg_pnl":round(statistics.mean(pnls),6) if pnls else None})
    return out

def write_csv(path, data):
    if not data: 
        path.write_text("no_rows\n",encoding="utf-8")
        return
    fields=[]
    for r in data:
        for k in r:
            if k not in fields: fields.append(k)
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore")
        w.writeheader(); w.writerows(data)

def main():
    db=Path(sys.argv[1]).expanduser() if len(sys.argv)>1 else env_db()
    if not db.exists():
        raise SystemExit(f"DB_NOT_FOUND: {db}")
    uri="file:"+str(db.resolve())+"?mode=ro"
    con=sqlite3.connect(uri,uri=True,timeout=30)
    con.row_factory=sqlite3.Row
    try:
        integrity=con.execute("PRAGMA quick_check").fetchone()[0]
        ts=tables(con)
        if "trades" not in ts: raise RuntimeError("SQLite has no trades table")
        trades=[dict(r) for r in con.execute(
            "SELECT * FROM trades WHERE COALESCE(exit_ts,'')<>'' ORDER BY entry_ts,id"
        )]
        snapshots=[]
        snap_table=next((x for x in ("market_snapshots","market_mtf_decision_snapshots") if x in ts),None)
        if snap_table: snapshots=rows(con,snap_table)
        reviews=rows(con,"agent_reviews") if "agent_reviews" in ts else []
        decisions=rows(con,"decisions") if "decisions" in ts else []
        review_cols=cols(con,"agent_reviews") if "agent_reviews" in ts else []
        trade_cols=cols(con,"trades")
        snap_cols=cols(con,snap_table) if snap_table else []
    finally:
        con.close()

    review_index=defaultdict(list)
    for r in reviews:
        review_index[(str(r.get("symbol") or "").upper(),
                      str(r.get("direction") or "").upper())].append(r)

    detail=[]
    for tr in trades:
        snap, delta=nearest_snapshot(tr,snapshots)
        d=str(tr.get("direction") or "").upper()
        rs=review_index.get((str(tr.get("symbol") or "").upper(),d),[])
        et=parse_ts(tr.get("entry_ts"))
        near=[]
        for r in rs:
            rt=parse_ts(r.get("ts"))
            if et is not None and rt is not None and abs(rt-et)<=300:
                near.append(r)
        # Keep raw JSON; parse agent review details without assuming a fixed schema.
        agent_summary=[]
        for r in near:
            obj=parse_json(r.get("detail_json"))
            agent_summary.append({
                "agent":r.get("agent_name"),"status":r.get("status"),
                "score":r.get("score"),"detail":safe_text(obj,1500)
            })
        ej=parse_json(tr.get("entry_analysis_json"))
        qj=parse_json(tr.get("entry_quality_json"))
        local_agents=(ej.get("local_agents") if isinstance(ej.get("local_agents"),dict) else {})
        lens=(ej.get("lens_reviews") or ej.get("lens") or [])
        pnl=fnum(tr.get("pnl"))
        snap_reason=(snap or {}).get("gate_reason") or (snap or {}).get("reason") or ""
        row={
            "trade_id":tr.get("id"),"symbol":tr.get("symbol"),"direction":d,
            "entry_ts":tr.get("entry_ts"),"exit_ts":tr.get("exit_ts"),
            "pnl":pnl,"result":"WIN" if pnl is not None and pnl>0 else ("LOSS" if pnl is not None and pnl<0 else "FLAT_OR_UNKNOWN"),
            "exit_reason":tr.get("reason"),"entry_price":tr.get("entry"),
            "exit_price":tr.get("exit"),"entry_confidence":tr.get("entry_confidence"),
            "entry_quality_score":tr.get("entry_quality_score"),
            "entry_regime":tr.get("entry_regime"),"entry_rsi":tr.get("entry_rsi"),
            "entry_gate_reason":tr.get("entry_gate_reason"),
            "entry_rationale":safe_text(tr.get("entry_rationale")),
            "entry_build_version":tr.get("entry_build_version"),
            "exit_policy":tr.get("exit_policy"),"mfe_r":tr.get("mfe_r"),
            "mae_r":tr.get("mae_r"),"mfe_pct":tr.get("mfe_pct"),"mae_pct":tr.get("mae_pct"),
            "snapshot_table":snap_table or "",
            "snapshot_age_seconds":round(delta,3) if delta is not None else None,
            "snapshot_action":(snap or {}).get("action"),
            "snapshot_confidence":(snap or {}).get("confidence"),
            "snapshot_gate_passed":(snap or {}).get("gate_passed"),
            "snapshot_gate_reason":safe_text(snap_reason),
            "snapshot_rationale":safe_text((snap or {}).get("rationale")),
            "snapshot_json":safe_text(snap,4000) if snap else "",
            "entry_quality_json":safe_text(qj,4000),
            "entry_analysis_json":safe_text(ej,6000),
            "local_agents_json":safe_text(local_agents,4000),
            "lens_reviews_json":safe_text(lens,4000),
            "agent_reviews_near_entry_json":safe_text(agent_summary,6000),
            "agent_reviews_matched":len(near)
        }
        detail.append(row)

    wins=[x for x in detail if x["result"]=="WIN"]
    losses=[x for x in detail if x["result"]=="LOSS"]
    scored=[x for x in detail if x["pnl"] is not None]
    total=sum(x["pnl"] for x in scored)
    gp=sum(x["pnl"] for x in scored if x["pnl"]>0)
    gl=-sum(x["pnl"] for x in scored if x["pnl"]<0)
    # Feature and agent status frequency, split by outcomes.
    def agent_counts(items):
        c=Counter()
        for x in items:
            for a in parse_json(x.get("local_agents_json")).values() if isinstance(parse_json(x.get("local_agents_json")),dict) else []:
                if isinstance(a,dict): c[str(a.get("status","UNKNOWN")).upper()]+=1
            for a in parse_json(x.get("agent_reviews_near_entry_json")) if isinstance(parse_json(x.get("agent_reviews_near_entry_json")),list) else []:
                if isinstance(a,dict): c[str(a.get("agent","?"))+":"+str(a.get("status","UNKNOWN")).upper()]+=1
        return dict(c)
    groups={
        "by_build":summarize_group(detail,"entry_build_version"),
        "by_exit_policy":summarize_group(detail,"exit_policy"),
        "by_regime":summarize_group(detail,"entry_regime"),
        "by_direction":summarize_group(detail,"direction"),
        "by_symbol":summarize_group(detail,"symbol"),
    }
    # Snapshot reasons and gate reasons.
    gate_loss=Counter(x["entry_gate_reason"] for x in losses if x["entry_gate_reason"])
    gate_win=Counter(x["entry_gate_reason"] for x in wins if x["entry_gate_reason"])
    summary={
        "generated_utc":datetime.now(timezone.utc).isoformat(),
        "database":str(db.resolve()),"sqlite_integrity":integrity,
        "tables_present":sorted(ts),"trades_columns":trade_cols,
        "snapshot_table":snap_table,"snapshot_columns":snap_cols,
        "agent_review_columns":review_cols,
        "closed_trades":len(trades),"scored_trades":len(scored),
        "wins":len(wins),"losses":len(losses),
        "win_rate_pct":round(100*len(wins)/len(scored),3) if scored else None,
        "net_pnl":round(total,6),
        "profit_factor":round(gp/gl,6) if gl else None,
        "snapshot_matched":sum(bool(x["snapshot_json"]) for x in detail),
        "snapshot_unmatched":sum(not bool(x["snapshot_json"]) for x in detail),
        "agent_reviews_matched":sum(x["agent_reviews_matched"]>0 for x in detail),
        "agent_reviews_unmatched":sum(x["agent_reviews_matched"]==0 for x in detail),
        "loss_gate_reasons":gate_loss.most_common(30),
        "win_gate_reasons":gate_win.most_common(30),
        "agent_status_counts_losses":agent_counts(losses),
        "agent_status_counts_wins":agent_counts(wins),
        "groups":groups,
        "limitations":[
            "This is descriptive association, not causal proof that a filter would have prevented a loss.",
            "Snapshot is nearest same-symbol/same-direction record at or before entry, within 15m; unmatched records remain unmatched.",
            "Agent reviews are matched only within +/-300 seconds; no synthetic reviews are created.",
            "If entry JSON does not contain a field, it is reported as unavailable rather than inferred.",
            "Trade P&L is taken from the database's pnl column; fee accounting depends on the bot's stored P&L convention."
        ]
    }
    out=ROOT/"research"/"entry_quality_forensics"
    out.mkdir(parents=True,exist_ok=True)
    write_csv(out/"entry_quality_trade_detail.csv",detail)
    (out/"entry_quality_summary.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding="utf-8")
    # Compact human-readable report
    lines=[
        "ENTRY QUALITY FORENSICS",
        f"Database: {db.resolve()}",
        f"SQLite integrity: {integrity}",
        f"Closed trades: {len(trades)} | scored: {len(scored)} | wins: {len(wins)} | losses: {len(losses)}",
        f"Win rate: {summary['win_rate_pct']}% | net P/L: {total:.6f} | PF: {summary['profit_factor']}",
        f"Snapshots matched: {summary['snapshot_matched']} | unmatched: {summary['snapshot_unmatched']}",
        f"Agent-review trades matched: {summary['agent_reviews_matched']} | unmatched: {summary['agent_reviews_unmatched']}",
        "",
        "BY BUILD:"
    ]
    for x in groups["by_build"]: lines.append(str(x))
    lines += ["","BY EXIT POLICY:"]
    for x in groups["by_exit_policy"]: lines.append(str(x))
    lines += ["","BY REGIME:"]
    for x in groups["by_regime"]: lines.append(str(x))
    lines += ["","MOST COMMON LOSS ENTRY-GATE REASONS:"]
    for x,n in gate_loss.most_common(30): lines.append(f"{n} | {x}")
    lines += ["","MOST COMMON WIN ENTRY-GATE REASONS:"]
    for x,n in gate_win.most_common(30): lines.append(f"{n} | {x}")
    lines += ["","Interpretation warning: associations are not causal proof. Inspect detail CSV before changing filters."]
    (out/"ENTRY_QUALITY_FORENSICS_REPORT.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("ENTRY QUALITY FORENSICS COMPLETE")
    print(f"DB: {db.resolve()}")
    print(f"Integrity: {integrity}")
    print(f"Closed trades: {len(trades)} | wins={len(wins)} | losses={len(losses)}")
    print(f"Win rate={summary['win_rate_pct']}% | net P/L={total:.6f} | PF={summary['profit_factor']}")
    print(f"Snapshot matched={summary['snapshot_matched']} / {len(trades)}")
    print(f"Agent-review matched={summary['agent_reviews_matched']} / {len(trades)}")
    print(f"OUTPUT={out}")
    print("No bot/database/config/service changes were made.")

if __name__=="__main__":
    main()
