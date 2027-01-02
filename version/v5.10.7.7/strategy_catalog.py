#!/usr/bin/env python3
"""Read-only strategy catalog and latest PAPER Strategy Lab report loader."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STRATEGIES = [
    {
        "key": "CURRENT_GATE",
        "name": "Current Gate / LOCAL Engine",
        "side": "LONG + SHORT",
        "group": "LIVE",
        "description": "Dabartinis deterministinis local_strategy_engine.evaluate() įėjimų ir pozicijų valdymo modelis.",
        "rules": [
            "Įėjimo balas turi būti bent 82/100.",
            "Pasirinkta kryptis turi turėti bent 12 balų pranašumą prieš priešingą kryptį.",
            "Volume ratio turi būti bent 0,65×.",
            "Vertinami EMA20/50/200, MACD, ROC, RSI, CMF, MFI, Supertrend, 1h/4h kontekstas ir atstumas iki priešingo S/R lygio.",
            "Confidence yra taisyklių balas, ne statistinė laimėjimo tikimybė."
        ],
        "status_kind": "ACTIVE"
    },
    {
        "key": "CURRENT_GATE_NO_CHASE",
        "name": "No-Chase",
        "side": "LONG + SHORT",
        "group": "ENTRY FILTER",
        "description": "Dabartinis gate signalas priimamas tik jei kaina yra teisingoje EMA20 pusėje ir ne per toli nuo jos pagal ATR.",
        "rules": [
            "Privalo būti dabartinis BUY/SELL kandidatas (gate_passed=1).",
            "LONG: kaina virš EMA20, bet ne daugiau kaip 1,5 ATR.",
            "SHORT: kaina žemiau EMA20, bet ne daugiau kaip 1,5 ATR.",
            "RSI išimtis ribojama pagal laboratorijos filtrą; tai nėra gyvo variklio taisyklė."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_CONTINUATION_BASE",
        "name": "SHORT Continuation Base",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Stiprios 1h ir 4h bearish tendencijos tęsinio kandidatas.",
        "rules": [
            "1h ir 4h trendai BEARISH.",
            "ADX ≥ 28; volume ≥ 1,0×.",
            "EMA20 < EMA50, kaina žemiau EMA20.",
            "RSI 25–70; kaina ne daugiau kaip 1,5 ATR žemiau EMA20."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_CONTINUATION_30_12",
        "name": "SHORT Continuation 30 / 1.2",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Griežtesnė SHORT tęsinio versija, su didesniu tendencijos ir apyvartos patvirtinimu.",
        "rules": [
            "1h ir 4h trendai BEARISH.",
            "ADX ≥ 30; volume ≥ 1,2×.",
            "EMA20 < EMA50, kaina žemiau EMA20.",
            "RSI 25–70; atstumas nuo EMA20 iki 1,5 ATR."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_CONTINUATION_35_12",
        "name": "SHORT Continuation 35 / 1.2",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Dar griežtesnis tęsinio variantas, reikalaujantis stipresnio ADX.",
        "rules": [
            "1h ir 4h trendai BEARISH.",
            "ADX ≥ 35; volume ≥ 1,2×.",
            "EMA20 < EMA50, kaina žemiau EMA20.",
            "RSI 25–70; atstumas nuo EMA20 iki 1,5 ATR."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_MIXED_CONTINUATION",
        "name": "SHORT Mixed Continuation",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Eksperimentas, kai 1h jau bearish, o 4h dar MIXED.",
        "rules": [
            "1h BEARISH, 4h MIXED.",
            "ADX ≥ 30; volume ≥ 1,5×.",
            "EMA20 < EMA50 ir palaikymas pramuštas bent 0,1 ATR.",
            "Tai atskira eksperimentinė šaka, ne dabartinis gyvas įėjimas."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_OVERSOLD_BREAKDOWN",
        "name": "SHORT Oversold Breakdown",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Tiria ar stiprus palaikymo pramušimas gali tęstis net esant RSI < 25.",
        "rules": [
            "1h ir 4h BEARISH; ADX ≥ 35; volume ≥ 1,2×.",
            "RSI < 25 ir MACD histogram neigiama.",
            "Support pramuštas bent 0,1 ATR.",
            "Kaina ne daugiau kaip 1,5 ATR žemiau EMA20."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "SHORT_OVERSOLD_BREAKDOWN_EXTENDED",
        "name": "SHORT Oversold Breakdown Extended",
        "side": "SHORT",
        "group": "SHORT",
        "description": "Išplėstinis oversold tęsinio testas, leidžiantis didesnį atstumą nuo EMA20.",
        "rules": [
            "Taikomi Oversold Breakdown bearish, ADX, volume, RSI ir support-breakdown filtrai.",
            "Leidžiamas atstumas iki 4 ATR žemiau EMA20.",
            "Didesnė pavėluoto įėjimo ir atšokimo rizika; eksperimentinis variantas."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_FILTER_B_VOLUME_12",
        "name": "LONG Filter B · Volume ≥1.2",
        "side": "LONG",
        "group": "LONG FILTERS B/C/E/H",
        "description": "B variant: tests only the relative-volume confirmation on top of a valid LOCAL LONG candidate.",
        "rules": [
            "Base: LOCAL Engine generated BUY and the regular entry gate passed.",
            "Volume ratio ≥ 1.2×.",
            "No additional ADX ≥30 or EMA20-distance filter."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_NO_CHASE_VOLUME_12",
        "name": "LONG No-Chase + Volume ≥1.2",
        "side": "LONG",
        "group": "LONG",
        "description": "Bazinis LONG gate su įėjimo atstumo ir apyvartos patvirtinimu.",
        "rules": [
            "Privalo būti priimtas CURRENT_GATE BUY kandidatas.",
            "Kaina virš EMA20 ir ne daugiau kaip 1,5 ATR nuo EMA20.",
            "RSI ≤75 ir Volume ratio ≥1,2×.",
            "Naujas eksperimentinis kandidatas; kol kas nepatvirtintas realiai prekybai."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_FILTER_C_ADX_30",
        "name": "LONG Filter C · ADX ≥30",
        "side": "LONG",
        "group": "LONG FILTERS B/C/E/H",
        "description": "C variant: tests only stronger trend strength on top of a valid LOCAL LONG candidate.",
        "rules": [
            "Base: LOCAL Engine generated BUY and the regular entry gate passed.",
            "ADX ≥30.",
            "No additional Volume ≥1.2× or EMA20-distance filter."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_FILTER_E_VOLUME_ADX",
        "name": "LONG Filter E · Volume + ADX",
        "side": "LONG",
        "group": "LONG FILTERS B/C/E/H",
        "description": "E variant: combines the two independent filters B and C.",
        "rules": [
            "Base: LOCAL Engine generated BUY and the regular entry gate passed.",
            "Volume ratio ≥1.2× and ADX ≥30.",
            "No additional EMA20-distance restriction."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_FILTER_H_ALL_THREE",
        "name": "LONG Filter H · All three filters",
        "side": "LONG",
        "group": "LONG FILTERS B/C/E/H",
        "description": "H variant: combines Volume, ADX and EMA20-distance filters. The third filter is reconstructed as EMA20 distance ≤2.5% from the earlier filter review data; it is configurable.",
        "rules": [
            "Base: LOCAL Engine generated BUY and the regular entry gate passed.",
            "Volume ratio ≥1.2×.",
            "ADX ≥30.",
            "Price must be above EMA20 and no more than 2.5% away from EMA20."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "CURRENT_GATE_PARTIAL_30_70",
        "name": "Current Gate · 30% at 2R / 70% runner",
        "side": "LONG + SHORT",
        "group": "POSITION MANAGEMENT",
        "description": "Porinis valdymo eksperimentas: tie patys CURRENT_GATE signalai, bet 30% virtualios pozicijos realizuojama ties 2R; likę 70% perkeliami į fee-adjusted breakeven ir 1.5 ATR trailing.",
        "rules": [
            "Įėjimai identiški CURRENT_GATE kontrolinei strategijai.",
            "2R pasiekus, uždaroma 30% virtualaus kiekio.",
            "Likę 70% perkeliami į fee-adjusted breakeven ir valdomi 1.5 ATR trailing.",
            "Palyginimas vyksta atskiroje virtualioje sąskaitoje; gyvų pozicijų nekeičia."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LENS_TREND_ALIGNMENT",
        "name": "Lens · Trend Alignment",
        "side": "LONG + SHORT",
        "group": "SIGNAL QUALITY LENS",
        "description": "Vertina, ar 1h ir 4h kryptys sutampa su EMA20/50 ir MACD.",
        "rules": [
            "1h ir 4h trendai turi sutapti.",
            "EMA20/50 ir MACD turi patvirtinti tą pačią kryptį.",
            "ADX ≥22; LONG RSI 45–70, SHORT RSI 30–55."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LENS_MOMENTUM_VOLUME",
        "name": "Lens · Momentum + Volume",
        "side": "LONG + SHORT",
        "group": "SIGNAL QUALITY LENS",
        "description": "Vertina stiprų tęstinį judėjimą, kai trendą palaiko ADX ir santykinė apyvarta.",
        "rules": [
            "1h ir 4h trendai sutampa; EMA20/50 ir MACD suderinti.",
            "ADX ≥30 ir Volume ratio ≥1,2×.",
            "LONG RSI 45–70; SHORT RSI 30–55."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LENS_PULLBACK_ENTRY",
        "name": "Lens · EMA20 Pullback Zone",
        "side": "LONG + SHORT",
        "group": "SIGNAL QUALITY LENS",
        "description": "Ieško geresnio įėjimo po atsitraukimo link EMA20, o ne po išsiplėtusios žvakės.",
        "rules": [
            "1h ir 4h trendai sutampa; EMA20/50 ir MACD patvirtina kryptį.",
            "Kaina yra 0–0,8 ATR nuo EMA20 krypties pusėje.",
            "ADX ≥20, Volume ≥0,8× ir RSI ne ekstremalus."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LENS_BREAKOUT_CONFIRMATION",
        "name": "Lens · Breakout Confirmation",
        "side": "LONG + SHORT",
        "group": "SIGNAL QUALITY LENS",
        "description": "Vertina struktūrinį 20 periodų support/resistance pramušimą su apyvarta ir krypties patvirtinimu.",
        "rules": [
            "1h kryptis turi sutapti; 4h gali sutapti arba būti MIXED.",
            "Kaina pramuša 20 periodų ribą bent 0,1 ATR.",
            "ADX ≥22, Volume ≥1,2×, EMA ir MACD kryptis suderintos."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LENS_EXHAUSTION_GUARD",
        "name": "Lens · Anti-Exhaustion",
        "side": "LONG + SHORT",
        "group": "SIGNAL QUALITY LENS",
        "description": "Atmeta pavėluotus įėjimus, kai kaina per toli nuo EMA20, RSI išsekęs arba žvakė pernelyg išsiplėtusi.",
        "rules": [
            "1h ir 4h trendai sutampa; EMA ir MACD patvirtina kryptį.",
            "Atstumas nuo EMA20 ≤1,5 ATR.",
            "Žvakės kūnas ≤1,5 ATR; RSI LONG 45–70 / SHORT 30–55.",
            "ADX ≥20 ir Volume ≥0,8×."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_CONFIRMATION",
        "name": "LONG Confirmation",
        "side": "LONG",
        "group": "LONG",
        "description": "LONG įėjimas tik kai aukštesni periodai ir apyvarta patvirtina augimą.",
        "rules": [
            "1h ir 4h trendai BULLISH.",
            "ADX ≥ 22; volume ≥ 1,2×.",
            "RSI 45–72 ir EMA struktūra bullish.",
            "Kaina ne daugiau kaip 1,5 ATR virš EMA20."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_MIXED_BREAKOUT_SIMPLE",
        "name": "LONG Mixed Breakout",
        "side": "LONG",
        "group": "LONG",
        "description": "Tiria LONG breakout, kai 1h bullish, o 4h dar mixed.",
        "rules": [
            "1h BULLISH, 4h MIXED.",
            "Resistance pramušta bent 0,1 ATR; ADX ≥ 22; volume ≥ 1,2×.",
            "RSI 50–72; EMA struktūra bullish."
        ],
        "status_kind": "EXPERIMENT"
    },
    {
        "key": "LONG_MIXED_BREAKOUT_RETEST",
        "name": "LONG Mixed Breakout Retest",
        "side": "LONG",
        "group": "LONG",
        "description": "Breakout retest/reclaim modelis, skirtas vengti pirkimo per pirmą staigų šuolį.",
        "rules": [
            "Taikomi LONG Mixed Breakout trend, ADX, volume ir RSI filtrai.",
            "Per paskutines 90 min. turi būti buvęs resistance breakout.",
            "Kaina turi grįžti į ±0,25 ATR nuo resistance ir vėl pakilti bent 0,1 ATR virš jo."
        ],
        "status_kind": "EXPERIMENT"
    },
]


def _read_csv(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))
    except (OSError, UnicodeError, csv.Error):
        return []


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_strategy_page_data(report_root: Path, ai_settings: dict | None = None) -> dict:
    report_root = Path(report_root).expanduser()
    summary_files = sorted(
        report_root.rglob("summary_*.csv"),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True
    ) if report_root.exists() else []
    latest_summary = summary_files[0] if summary_files else None
    summary_rows = _read_csv(latest_summary) if latest_summary else []

    # Load the matching 2R -> BE -> 1.5 ATR report next to the selected summary.
    trailing_rows = []
    suffix = latest_summary.stem[len("summary_"):] if latest_summary else ""
    if latest_summary:
        trailing_file = latest_summary.parent / f"management_2R_BE_1p5ATR_{suffix}.csv"
        trailing_rows = _read_csv(trailing_file)

    by_strategy_80 = {}
    for row in summary_rows:
        target = _float(row.get("target_roi_pct"))
        if target is not None and abs(target - 80.0) < 1e-6:
            by_strategy_80[str(row.get("strategy") or "")] = row
    trail_by_strategy = {str(r.get("strategy") or ""): r for r in trailing_rows}
    scenario_by_strategy: dict[str, list[dict[str, Any]]] = {}
    for row in summary_rows:
        key = str(row.get("strategy") or "")
        target = _float(row.get("target_roi_pct"))
        if not key or target is None:
            continue
        scenario_by_strategy.setdefault(key, []).append({
            "scenario": f"+{target:g}% ROI",
            "target_roi_pct": target,
            "signals": int(_float(row.get("selected")) or 0),
            "completed": int(_float(row.get("valid")) or 0),
            "wins": int(_float(row.get("target_hits")) or 0),
            "losses": int(_float(row.get("stop_hits")) or 0),
            "incomplete": int((_float(row.get("censored")) or 0) + (_float(row.get("no_followup")) or 0)),
            "wide_stop": int(_float(row.get("wide_stop")) or 0),
            "win_rate": _float(row.get("win_rate_pct")),
            "avg_roi": _float(row.get("avg_net_roi_pct")),
            "profit_factor": _float(row.get("profit_factor")),
            "pnl": _float(row.get("noncompounded_pnl_usdt")),
        })
    for key, row in trail_by_strategy.items():
        scenario_by_strategy.setdefault(key, []).append({
            "scenario": "2R → BE → 1,5 ATR trailing",
            "target_roi_pct": None,
            "signals": int(_float(row.get("selected")) or 0),
            "completed": int(_float(row.get("valid")) or 0),
            "tp_activated": int(_float(row.get("tp_activated")) or 0),
            "initial_stop_hits": int(_float(row.get("initial_stop_hits")) or 0),
            "trailing_stop_hits": int(_float(row.get("trailing_stop_hits")) or 0),
            "incomplete": int(_float(row.get("censored")) or 0),
            "wide_stop": int(_float(row.get("wide_stop")) or 0),
            "win_rate": None,
            "avg_roi": _float(row.get("avg_net_roi_pct")),
            "profit_factor": _float(row.get("profit_factor")),
            "pnl": _float(row.get("noncompounded_pnl_usdt")),
        })

    mode = str((ai_settings or {}).get("mode") or "UNKNOWN").upper()
    definitions = []
    for item in STRATEGIES:
        key = item["key"]
        result = dict(item)
        if item["status_kind"] == "ACTIVE":
            result["status"] = "AKTYVI"
            result["status_detail"] = f"Faktinė prekybos logika; dabartinis variklio režimas: {mode}."
        else:
            metric = by_strategy_80.get(key)
            if metric and int(_float(metric.get("selected")) or 0) > 0:
                result["status"] = "TESTUOJAMA"
                result["status_detail"] = "Yra Python Strategy Lab atrinktų signalų; tai nepakeičia gyvos prekybos logikos."
            else:
                result["status"] = "LAUKIA DUOMENŲ"
                result["status_detail"] = "Kol kas nėra atrinktų signalų paskutinėje įkeltoje laboratorijos ataskaitoje."
        result["fixed_roi_80"] = by_strategy_80.get(key)
        result["trailing"] = trail_by_strategy.get(key)
        result["scenario_results"] = sorted(
            scenario_by_strategy.get(key, []),
            key=lambda x: (x.get("target_roi_pct") is None, x.get("target_roi_pct") or 0)
        )
        definitions.append(result)

    report = None
    if latest_summary:
        try:
            report = {
                "file": str(latest_summary),
                "updated_at": datetime.fromtimestamp(latest_summary.stat().st_mtime, timezone.utc).isoformat(),
                "directory": str(latest_summary.parent),
                "suffix": suffix,
            }
        except OSError:
            report = {"file": str(latest_summary), "updated_at": None, "directory": str(latest_summary.parent), "suffix": suffix}

    return {
        "ok": True,
        "mode": mode,
        "active_strategy": "CURRENT_GATE",
        "active_engine": "local_strategy_engine.evaluate()",
        "report": report,
        "strategies": definitions,
    }
