"""V5.8.46 deterministic LOCAL signal engine. PAPER-only; no network or order access."""
from dataclasses import dataclass

def evaluate(bar, position=None):
    """Return a normalized decision dict using completed-candle indicators."""
    def f(name, default=0.0):
        try:
            v = float(bar[name] if hasattr(bar, "__getitem__") else getattr(bar, name))
            return v if v == v else default
        except Exception:
            return default
    close, ema20, ema50 = f("close"), f("ema20"), f("ema50")
    rsi, adx, macd = f("rsi"), f("adx"), f("macd_hist")
    atr, vol, volavg = f("atr"), f("volume"), f("vol_sma20")
    if atr <= 0 or close <= 0:
        return _hold("LOCAL: insufficient indicator data")
    # LOCAL position management is deliberately conservative: hard SL/TP are
    # enforced by the main engine; this module does not widen or override them.
    if position and float(position.get("qty") or 0) > 0:
        return _hold("LOCAL: open position remains under hard SL/TP protection")
    bullish = int(close > ema20) + int(ema20 > ema50) + int(macd > 0)
    bearish = int(close < ema20) + int(ema20 < ema50) + int(macd < 0)
    volume_ratio = vol / max(volavg, 1e-12)
    # Need 2-of-3 directional alignment, non-exhausted RSI, and a modest
    # minimum trend-strength/volume confirmation. Final entry_gate remains authoritative.
    if bullish >= 2 and rsi < 75 and rsi > 35 and adx >= 12 and volume_ratio >= 0.20:
        conf = min(0.90, 0.55 + 0.07*(bullish-1) + min(adx,30)/300)
        return _decision("BUY", conf, "LOCAL LONG: 2-of-3 trend/momentum alignment; RSI/ADX/volume filters passed")
    if bearish >= 2 and rsi > 25 and rsi < 65 and adx >= 12 and volume_ratio >= 0.20:
        conf = min(0.90, 0.55 + 0.07*(bearish-1) + min(adx,30)/300)
        return _decision("SELL", conf, "LOCAL SHORT: 2-of-3 trend/momentum alignment; RSI/ADX/volume filters passed")
    return _hold("LOCAL HOLD: no sufficiently aligned, non-exhausted setup")

def _hold(reason):
    return _decision("HOLD", 0.0, reason)

def _decision(action, confidence, rationale):
    return {"action":action,"confidence":float(confidence),"stop_atr":1.5,"target_r":2.0,
            "update_action":"HOLD","new_stop":None,"new_target":None,
            "challenge":"Deterministic LOCAL rules; no AI request.",
            "counter_case":"Signal can fail in choppy or rapidly changing markets.",
            "invalidation":"Re-evaluate on the next completed 15m candle.",
            "rationale":rationale}
