"""V5.8.57 deterministic LOCAL signal and position engine.

PAPER-only decision logic. No network, exchange, database, or order access.
Uses completed-candle indicators supplied by ai_paper_trader.
"""
import math

def _num(bar, name, default=None):
    try:
        value = float(bar[name] if hasattr(bar, "__getitem__") else getattr(bar, name))
        return value if math.isfinite(value) else default
    except Exception:
        return default

def _decision(action="HOLD", confidence=0.0, rationale="LOCAL HOLD", **extra):
    result = {
        "action": action, "confidence": float(max(0.0, min(1.0, confidence))),
        "stop_atr": 1.8, "target_r": 2.0,
        "update_action": "HOLD", "new_stop": None, "new_target": None,
        "challenge": "Deterministic LOCAL rules; no AI request.",
        "counter_case": "A sudden volatility or regime change can invalidate the setup.",
        "invalidation": "Re-evaluate after the next completed 15m candle.",
        "rationale": rationale,
    }
    result.update(extra)
    return result

def _trend_votes(v, side):
    sign = 1 if side == "LONG" else -1
    tests = [
        sign * (v["close"] - v["ema20"]) > 0,
        sign * (v["ema20"] - v["ema50"]) > 0,
        sign * (v["ema50"] - v["ema200"]) > 0,
        sign * v["macd_hist"] > 0,
        sign * v["roc"] > 0,
        (v.get("supertrend", 0) * sign) > 0,
    ]
    return sum(bool(x) for x in tests), len(tests)

def evaluate(bar, position=None, mtf=None):
    """Score entries and manage open positions using completed candle data.

    confidence is an evidence score, not a statistical win probability.
    """
    required = ("close","ema20","ema50","ema200","rsi","adx","macd_hist",
                "atr","volume","vol_sma20","support_20","resistance_20")
    vals = {k: _num(bar, k) for k in required}
    if any(v is None for v in vals.values()) or vals["close"] <= 0 or vals["atr"] <= 0:
        return _decision(rationale="LOCAL: insufficient valid indicator data; no trade action",
                         needs_ai_review=False, data_quality="INSUFFICIENT")
    v = vals
    for k in ("roc","cmf","mfi","vwap","supertrend","stoch_rsi","cci"):
        v[k] = _num(bar, k, 0.0)
    vol_ratio = v["volume"] / max(v["vol_sma20"], 1e-12)
    mtf = mtf or {}
    t1 = mtf.get("1h", {}).get("trend", "UNAVAILABLE")
    t4 = mtf.get("4h", {}).get("trend", "UNAVAILABLE")

    # Open-position supervision: only make a change when several independent
    # completed-candle signals agree. Hard SL/TP remain enforced by the caller.
    if position and float(position.get("qty") or 0) > 0:
        direction = str(position.get("direction") or "LONG").upper()
        entry = _num(position, "entry", v["close"])
        stop = _num(position, "stop", None)
        initial = _num(position, "initial_stop", stop)
        tp_done = bool(position.get("tp_activated", 0))
        if entry is None:
            return _decision(rationale="POSITION WATCH: entry price unavailable; preserve existing SL/TP")
        risk = abs(entry - (initial if initial is not None else stop or entry))
        risk = max(risk, v["atr"] * 0.25, 1e-12)
        favorable = (v["close"] - entry) if direction == "LONG" else (entry - v["close"])
        r_multiple = favorable / risk
        aligned, total = _trend_votes(v, direction)
        opposite = total - aligned
        expected = "BULLISH" if direction == "LONG" else "BEARISH"
        mtf_opposes = t1 in ("BULLISH","BEARISH") and t1 != expected
        opposite_confirmed = opposite >= 5 and v["adx"] >= 20 and mtf_opposes
        weakening = opposite >= 3 or (direction == "LONG" and v["rsi"] < 45) or (direction == "SHORT" and v["rsi"] > 55)

        reversal_momentum = (
            (direction == "SHORT" and v["macd_hist"] > 0 and v["rsi"] >= 50) or
            (direction == "LONG" and v["macd_hist"] < 0 and v["rsi"] <= 50)
        )
        if favorable < 0 and v["adx"] >= 18 and (
            opposite_confirmed or (opposite >= 4 and (mtf_opposes or reversal_momentum))
        ):
            return _decision("UPDATE", 0.88,
                f"POSITION EXIT: {opposite}/{total} indicators oppose {direction}; ADX {v['adx']:.1f}; "
                f"1h_opposes={mtf_opposes}; momentum_reversal={reversal_momentum}. Original thesis materially weakened.",
                update_action="EXIT", needs_ai_review=False,
                challenge="A fast reversal can still snap back after the candle closes.",
                invalidation="At least four opposing votes plus opposing 1h trend or MACD/RSI reversal.")

        # Conservative, data-informed PAPER protection: at +1.0R lock +0.2R;
        # from +1.5R use an ATR trail. The caller applies fee/slippage-aware
        # breakeven and only tightens the existing stop.
        if not tp_done and stop is not None:
            arm_r = float(__import__("os").getenv("PROFIT_PROTECT_ARM_R", "1.0"))
            trail_r = float(__import__("os").getenv("PROFIT_TRAIL_ARM_R", "1.5"))
            lock_r = float(__import__("os").getenv("PROFIT_LOCK_R", "0.2"))
            trail_atr = float(__import__("os").getenv("PROFIT_TRAIL_ATR", "1.2"))
            if r_multiple >= arm_r:
                if r_multiple >= trail_r:
                    candidate = v["close"] - trail_atr * v["atr"] if direction == "LONG" else v["close"] + trail_atr * v["atr"]
                    # Never loosen the existing stop.
                    proposed = max(stop, candidate) if direction == "LONG" else min(stop, candidate)
                    mode = f"ATR trail {trail_atr:.2f}x"
                else:
                    proposed = entry + (lock_r * risk if direction == "LONG" else -lock_r * risk)
                    mode = f"profit lock +{lock_r:.2f}R"
                tighter = proposed > stop if direction == "LONG" else proposed < stop
                if tighter:
                    return _decision("UPDATE", 0.86,
                        f"POSITION PROTECT: +{r_multiple:.2f}R reached; {mode}; tighten stop without loosening risk.",
                        update_action="ADJUST_SL", new_stop=proposed, needs_ai_review=False,
                        challenge="A normal pullback may trigger the protective stop.",
                        invalidation="Stop remains fixed once tightened; only a later favorable candle may tighten it further.")
        if opposite >= 3 and v["adx"] >= 18:
            return _decision("UPDATE", 0.70,
                f"POSITION WATCH: {opposite}/{total} indicators oppose {direction}; ADX {v['adx']:.1f}; keep existing SL/TP and reassess.",
                update_action="HOLD", needs_ai_review=True,
                challenge="Signals are mixed and do not yet justify exiting.",
                invalidation="A second completed candle confirming the opposing trend.")
        status = "post-TP trail active" if tp_done else f"{r_multiple:+.2f}R unrealized move"
        return _decision("UPDATE", 0.78 if aligned >= 4 else 0.62,
            f"POSITION HOLD: {aligned}/{total} indicators still support {direction}; {status}; existing SL/TP unchanged.",
            update_action="HOLD", needs_ai_review=False)

    # Conservative market-regime gate. Thresholds are deliberately configurable
    # via environment variables and only block new entries; open-position risk
    # management above remains active in every regime.
    try:
        sideways_adx = float(__import__("os").getenv("REGIME_SIDEWAYS_ADX", "14"))
        high_atr_pct = float(__import__("os").getenv("REGIME_HIGH_ATR_PCT", "0.035"))
    except Exception:
        sideways_adx, high_atr_pct = 14.0, 0.035
    atr_pct = v["atr"] / v["close"]
    if atr_pct >= high_atr_pct:
        return _decision(rationale=f"REGIME BLOCK: HIGH_VOLATILITY; ATR/price={atr_pct:.2%} >= {high_atr_pct:.2%}; no new entry.",
                         needs_ai_review=False, market_regime="HIGH_VOLATILITY", entry_allowed=False)
    if v["adx"] < sideways_adx:
        return _decision(rationale=f"REGIME BLOCK: SIDEWAYS; ADX={v['adx']:.1f} < {sideways_adx:.1f}; no new entry.",
                         needs_ai_review=False, market_regime="SIDEWAYS", entry_allowed=False)
    if v["adx"] < 20:
        regime = "WEAK_TREND"
    elif t1 in ("BULLISH", "BEARISH") and t4 == t1:
        regime = "STRONG_TREND"
    else:
        regime = "MIXED_TREND"
    if regime == "MIXED_TREND":
        return _decision(rationale=f"REGIME BLOCK: MIXED_TREND; 1h={t1}, 4h={t4}; no new entry without timeframe alignment.",
                         needs_ai_review=False, market_regime="MIXED_TREND", entry_allowed=False)

    # Entry scoring: require broad agreement, volume participation and space to
    # the next opposing level. The score is a rule score, not win probability.
    results = {}
    for side in ("LONG","SHORT"):
        sign = 1 if side == "LONG" else -1
        trend, _ = _trend_votes(v, side)
        score = 0.0
        # Trend (25)
        score += 10 if sign*(v["close"]-v["ema20"]) > 0 else 0
        score += 8 if sign*(v["ema20"]-v["ema50"]) > 0 else 0
        score += 7 if sign*(v["ema50"]-v["ema200"]) > 0 else 0
        # Momentum (20)
        rsi_ok = (42 <= v["rsi"] <= 68) if side == "LONG" else (32 <= v["rsi"] <= 58)
        score += 8 if sign*v["macd_hist"] > 0 else 0
        score += 6 if rsi_ok else (2 if (35 < v["rsi"] < 72 if side=="LONG" else 28 < v["rsi"] < 65) else 0)
        score += 6 if sign*v["roc"] > 0 else 0
        # Volume / flow (15)
        score += 7 if vol_ratio >= 0.85 else (4 if vol_ratio >= 0.65 else 0)
        score += 4 if sign*v["cmf"] > 0.03 else 0
        score += 4 if (v["mfi"] >= 50 if side=="LONG" else v["mfi"] <= 50) else 0
        # Multi-timeframe (20)
        expected = "BULLISH" if side=="LONG" else "BEARISH"
        score += 12 if t1 == expected else 0
        score += 8 if t4 == expected else (3 if t4 == "MIXED" else 0)
        # Risk/reward space to opposing S/R (15)
        gap = ((v["resistance_20"]-v["close"]) if side=="LONG" else (v["close"]-v["support_20"])) / v["atr"]
        if gap < 0: gap = 3.0  # level already cleared
        score += 15 if gap >= 2.5 else (11 if gap >= 1.8 else (6 if gap >= 1.0 else 0))
        # Regime (5)
        score += 5 if 18 <= v["adx"] <= 45 else (2 if 14 <= v["adx"] < 18 else 0)
        # Hard penalties for exhaustion, thin volume and supertrend conflict.
        if side=="LONG" and (v["rsi"] >= 74 or v["rsi"] <= 30): score -= 12
        if side=="SHORT" and (v["rsi"] <= 26 or v["rsi"] >= 70): score -= 12
        if vol_ratio < 0.50: score -= 12
        if v["supertrend"] and sign*v["supertrend"] < 0: score -= 8
        results[side] = max(0.0, min(100.0, score))

    side = max(results, key=results.get)
    score = results[side]
    other = results["SHORT" if side=="LONG" else "LONG"]
    # Do not enter on marginal edge or near-tied direction.
    threshold = 88 if regime == "WEAK_TREND" else 82
    mtf_confirmed = (t1 == ("BULLISH" if side == "LONG" else "BEARISH")
                     and t4 == ("BULLISH" if side == "LONG" else "BEARISH"))
    if score >= threshold and score - other >= 12 and vol_ratio >= 0.65 and (regime != "WEAK_TREND" or mtf_confirmed):
        action = "BUY" if side=="LONG" else "SELL"
        conf = score / 100.0
        return _decision(action, conf,
            f"LOCAL {side}: score {score:.0f}/100 vs opposite {other:.0f}; regime={regime}; 1h={t1}, 4h={t4}, volume={vol_ratio:.2f}x, ADX={v['adx']:.1f}.",
            needs_ai_review=False, score=score, opposite_score=other,
            market_regime=regime, entry_allowed=True)
    # Rare AI review only for a borderline, genuinely conflicting candidate.
    borderline = score >= 74 and (score - other < 12 or t4 == "MIXED")
    return _decision(rationale=f"LOCAL HOLD: LONG {results['LONG']:.0f}/100, SHORT {results['SHORT']:.0f}/100; require >=82 and >=12-point directional edge.",
                     confidence=score/100.0, needs_ai_review=bool(borderline),
                     score=score, opposite_score=other, market_regime=regime,
                     entry_allowed=False)


def run_self_tests():
    base = dict(close=110, ema20=108, ema50=105, ema200=100, rsi=58, adx=28,
                macd_hist=1.2, atr=2, volume=150, vol_sma20=100,
                support_20=102, resistance_20=114, roc=1.5, cmf=0.12,
                mfi=60, vwap=106, supertrend=1, stoch_rsi=65, cci=90)
    aligned = {"1h":{"trend":"BULLISH"}, "4h":{"trend":"BULLISH"}}
    entry = evaluate(base, None, aligned)
    assert entry["action"] == "BUY" and entry["confidence"] >= 0.82, entry
    pos = {"qty":10,"direction":"LONG","entry":100,"stop":96,
           "initial_stop":96,"tp_activated":0}
    hold = evaluate(base, pos, aligned)
    assert hold["action"] == "UPDATE" and hold["update_action"] == "HOLD", hold
    adverse = dict(base, close=94, ema20=96, ema50=99, ema200=101,
                   rsi=35, adx=25, macd_hist=-1, roc=-2, supertrend=-1)
    reverse = evaluate(adverse, pos, {"1h":{"trend":"BEARISH"},"4h":{"trend":"BEARISH"}})
    assert reverse["action"] == "UPDATE" and reverse["update_action"] == "EXIT", reverse
    missing = evaluate({"close":100}, None, aligned)
    assert missing["action"] == "HOLD" and not missing["needs_ai_review"], missing
    sideways = evaluate(dict(base, adx=10), None, aligned)
    assert sideways["action"] == "HOLD" and sideways.get("market_regime") == "SIDEWAYS", sideways
    high_vol = evaluate(dict(base, atr=5), None, aligned)
    assert high_vol["action"] == "HOLD" and high_vol.get("market_regime") == "HIGH_VOLATILITY", high_vol
    mixed = evaluate(base, None, {"1h":{"trend":"BULLISH"},"4h":{"trend":"MIXED"}})
    assert mixed["action"] == "HOLD" and mixed.get("market_regime") == "MIXED_TREND", mixed
    print("LOCAL ENGINE SELF-TEST PASSED: entry, position management, reversal exit, missing data, sideways/high-volatility entry blocks")

if __name__ == "__main__":
    run_self_tests()
