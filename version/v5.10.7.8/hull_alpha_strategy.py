"""Closed-candle Hull Suite and AlphaTrend signal calculations for PAPER."""
from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from indicators import configured_supertrend


def _wma(values: pd.Series, length: int) -> pd.Series:
    if length < 1:
        raise ValueError("WMA length must be positive")
    weights = np.arange(1, length + 1, dtype=float)
    weight_sum = float(weights.sum())
    return values.rolling(length, min_periods=length).apply(
        lambda window: float(np.dot(window, weights) / weight_sum), raw=True
    )


def hull_ma(source: pd.Series, length: int = 40, multiplier: float = 2.0) -> pd.Series:
    """Reproduce the Pine v4 HMA branch with the selected chart inputs."""
    if length < 1 or not math.isfinite(multiplier) or multiplier <= 0:
        raise ValueError("HMA length and multiplier must be positive")
    scaled_length = int(length * multiplier)
    if scaled_length < 2:
        raise ValueError("scaled HMA length must be at least 2")
    half_length = max(1, int(scaled_length / 2))
    root_length = max(1, int(math.floor(math.sqrt(scaled_length) + 0.5)))
    return _wma(
        2.0 * _wma(source.astype(float), half_length)
        - _wma(source.astype(float), scaled_length),
        root_length,
    )


def _bars_since(condition: np.ndarray) -> np.ndarray:
    result = np.full(len(condition), np.nan, dtype=float)
    last = None
    for index, matched in enumerate(condition):
        if matched:
            last = index
        if last is not None:
            result[index] = index - last
    return result


def indicator_signals(
    candles: pd.DataFrame,
    *,
    hma_length: int = 40,
    hma_multiplier: float = 2.0,
    alpha_multiplier: float = 2.0,
    alpha_period: int = 60,
) -> pd.DataFrame:
    """Return Pine-equivalent Hull direction and confirmed AlphaTrend labels."""
    required = {"high", "low", "close", "volume"}
    if not required.issubset(candles.columns):
        raise ValueError(f"candles missing required columns: {sorted(required - set(candles.columns))}")
    if len(candles) < 2 or alpha_period < 1 or not math.isfinite(alpha_multiplier) or alpha_multiplier <= 0:
        raise ValueError("insufficient candles or invalid AlphaTrend settings")

    high = candles["high"].astype(float)
    low = candles["low"].astype(float)
    close = candles["close"].astype(float)
    volume = candles["volume"].astype(float)
    typical = (high + low + close) / 3.0

    true_range = pd.concat(
        ((high - low), (high - close.shift()).abs(), (low - close.shift()).abs()),
        axis=1,
    ).max(axis=1)
    true_range.iloc[0] = high.iloc[0] - low.iloc[0]
    atr = true_range.rolling(alpha_period, min_periods=alpha_period).mean()

    money_flow = typical * volume
    positive_flow = money_flow.where(typical > typical.shift(), 0.0).rolling(
        alpha_period, min_periods=alpha_period
    ).sum()
    negative_flow = money_flow.where(typical < typical.shift(), 0.0).rolling(
        alpha_period, min_periods=alpha_period
    ).sum()
    total_flow = positive_flow + negative_flow
    mfi = 100.0 * positive_flow / total_flow.replace(0.0, np.nan)
    mfi = mfi.mask((negative_flow == 0.0) & (positive_flow > 0.0), 100.0)
    mfi = mfi.mask((positive_flow == 0.0) & (negative_flow > 0.0), 0.0)

    up_trend = low - atr * alpha_multiplier
    down_trend = high + atr * alpha_multiplier
    alpha = np.full(len(candles), np.nan, dtype=float)
    for index in range(len(candles)):
        if not np.isfinite(up_trend.iloc[index]) or not np.isfinite(down_trend.iloc[index]):
            continue
        previous = alpha[index - 1] if index > 0 and np.isfinite(alpha[index - 1]) else 0.0
        if mfi.iloc[index] >= 50.0:
            alpha[index] = max(float(up_trend.iloc[index]), previous)
        else:
            alpha[index] = min(float(down_trend.iloc[index]), previous)

    alpha_series = pd.Series(alpha, index=candles.index)
    alpha_two_back = alpha_series.shift(2)
    crossed_up = (alpha_series > alpha_two_back) & (alpha_series.shift(1) <= alpha_series.shift(3))
    crossed_down = (alpha_series < alpha_two_back) & (alpha_series.shift(1) >= alpha_series.shift(3))
    buy_event = crossed_up.fillna(False).to_numpy(dtype=bool)
    sell_event = crossed_down.fillna(False).to_numpy(dtype=bool)

    bars_since_buy = _bars_since(buy_event)
    bars_since_sell = _bars_since(sell_event)
    bars_since_previous_buy = _bars_since(np.r_[False, buy_event[:-1]])
    bars_since_previous_sell = _bars_since(np.r_[False, sell_event[:-1]])
    buy_label = buy_event & (bars_since_previous_buy > bars_since_sell)
    sell_label = sell_event & (bars_since_previous_sell > bars_since_buy)

    hull = hull_ma(close, hma_length, hma_multiplier)
    hull_lag = hull.shift(2)
    hull_up = hull > hull_lag
    hull_down = hull < hull_lag
    return pd.DataFrame(
        {
            "atr": atr,
            "hull": hull,
            "hull_lag": hull_lag,
            "hull_up": hull_up.fillna(False),
            "hull_down": hull_down.fillna(False),
            "alpha_trend": alpha_series,
            "alpha_buy_label": buy_label,
            "alpha_sell_label": sell_label,
            "confirmed_buy": np.r_[False, buy_label[:-1]],
            "confirmed_sell": np.r_[False, sell_label[:-1]],
        },
        index=candles.index,
    )


def supertrend_snapshot(candles, settings):
    st = configured_supertrend(candles, settings or {})
    last = st[-1] or {}
    flip = next((i for i in range(len(st) - 1, -1, -1) if st[i] and st[i]["signal"]), None)
    label_ts = None
    if flip is not None:
        ms = int(candles["close_time"].iloc[flip])
        label_ts = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat()
    return {
        "st_direction": last.get("direction"), "st_value": last.get("value"),
        "st_label": st[flip]["signal"] if flip is not None else None, "st_label_ts": label_ts,
    }


def live_indicators(candles: pd.DataFrame, signals: pd.DataFrame, settings=None) -> dict:
    """Keep the chart label separate from the strategy's next-bar confirmation."""
    last = signals.iloc[-1]
    closes = candles["close_time"].to_numpy()

    def close_ts(i):
        return datetime.fromtimestamp(int(closes[i]) / 1000, tz=timezone.utc).isoformat()

    def last_event(buy, sell):
        indices = np.flatnonzero(signals[buy].to_numpy() | signals[sell].to_numpy())
        if not len(indices):
            return None, None
        i = indices[-1]
        return ("BUY" if signals[buy].iat[i] else "SELL"), close_ts(i)

    label, label_ts = last_event("alpha_buy_label", "alpha_sell_label")
    confirmed, confirmed_ts = last_event("confirmed_buy", "confirmed_sell")
    hull_direction = None
    if pd.notna(last["hull"]) and pd.notna(last["hull_lag"]):
        hull_direction = "UP" if last["hull_up"] else "DOWN" if last["hull_down"] else "FLAT"
    return {
        "hull_direction": hull_direction,
        "hull": float(last["hull"]) if pd.notna(last["hull"]) else None,
        "alpha_trend": float(last["alpha_trend"]) if pd.notna(last["alpha_trend"]) else None,
        **supertrend_snapshot(candles, settings),
        "label": label, "label_ts": label_ts,
        "confirmed": confirmed, "confirmed_ts": confirmed_ts,
    }


def evaluate_closed_signal(
    candles: pd.DataFrame,
    timeframe_trends: dict[str, str],
    *,
    hma_length: int = 40,
    hma_multiplier: float = 2.0,
    alpha_multiplier: float = 2.0,
    alpha_period: int = 60,
    require_mtf_alignment: bool = True,
) -> dict:
    """Evaluate the latest completed 5m candle; never infer an open-bar signal."""
    signals = indicator_signals(
        candles,
        hma_length=hma_length,
        hma_multiplier=hma_multiplier,
        alpha_multiplier=alpha_multiplier,
        alpha_period=alpha_period,
    )
    return evaluate_indicator_rows(signals, timeframe_trends, require_mtf_alignment=require_mtf_alignment)


def evaluate_indicator_rows(signals, timeframe_trends, *, require_mtf_alignment=True):
    """Reuse the same closed-bar calculation for the scan, MTF check and dashboard."""
    last = signals.iloc[-1]
    buy = bool(last["confirmed_buy"])
    sell = bool(last["confirmed_sell"])
    if buy and sell:
        raise RuntimeError("AlphaTrend reported BUY and SELL on the same confirmed candle")
    direction = "LONG" if buy else "SHORT" if sell else None
    hull_direction = "LONG" if last["hull_up"] else "SHORT" if last["hull_down"] else None
    normalized_trends = {
        timeframe: str(timeframe_trends.get(timeframe, "UNKNOWN")).upper()
        for timeframe in ("15m", "1h", "4h")
    }
    mtf_aligned = all(
        normalized_trends[timeframe] == ("BULLISH" if direction == "LONG" else "BEARISH")
        for timeframe in normalized_trends
    )
    aligned = direction is not None and hull_direction == direction and (
        not require_mtf_alignment or mtf_aligned
    )
    if direction is None:
        reason = "No confirmed AlphaTrend label on the latest closed 5m candle."
    elif hull_direction != direction:
        reason = f"AlphaTrend {direction}; Hull direction {hull_direction or 'FLAT'} conflicts."
    elif not require_mtf_alignment:
        reason = "AlphaTrend and Hull align; higher-timeframe confirmation is disabled."
    else:
        mismatched = [
            f"{timeframe}={trend}"
            for timeframe, trend in normalized_trends.items()
            if trend != ("BULLISH" if direction == "LONG" else "BEARISH")
        ]
        reason = "All filters aligned." if not mismatched else (
            f"AlphaTrend {direction} and Hull align; higher-timeframe conflict: {', '.join(mismatched)}."
        )
    return {
        "direction": direction,
        "hull_direction": hull_direction,
        "timeframe_trends": normalized_trends,
        "passed": bool(aligned),
        "reason": reason,
        "hull": float(last["hull"]) if pd.notna(last["hull"]) else None,
        "alpha_trend": float(last["alpha_trend"]) if pd.notna(last["alpha_trend"]) else None,
        "confirmed": buy or sell,
    }
