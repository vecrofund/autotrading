#!/usr/bin/env python3
"""Shared indicator calculations used by PAPER engine and Dashboard.

Optional indicators may be undefined for valid market bars (for example MFI
when a window has no negative money flow). Only rows missing core strategy
inputs are removed, so the latest closed candle cannot silently disappear.
This module does not access network, SQLite, exchange APIs, or orders.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def compute_features(df):
    d = df.copy()
    d["ema20"] = d.close.ewm(span=20, adjust=False).mean()
    d["ema50"] = d.close.ewm(span=50, adjust=False).mean()
    d["ema200"] = d.close.ewm(span=200, adjust=False).mean()
    d["sma20"] = d.close.rolling(20).mean()
    d["sma50"] = d.close.rolling(50).mean()
    d["sma200"] = d.close.rolling(200).mean()
    # UTC-session VWAP (Bybit kline open_time is UTC milliseconds).
    typical=(d.high+d.low+d.close)/3
    if "open_time" in d.columns:
        session=pd.to_datetime(d.open_time,unit="ms",utc=True).dt.floor("D")
        pv=(typical*d.volume).groupby(session).cumsum()
        vv=d.volume.groupby(session).cumsum().replace(0,np.nan)
        d["vwap"]=pv/vv
    else:
        d["vwap"]=(typical*d.volume).cumsum()/d.volume.cumsum().replace(0,np.nan)
    delta = d.close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    d["rsi"] = 100 - 100/(1+rs)
    # Wilder RSI has defined boundary values when one side is exactly zero.
    # Leaving these as NaN made a blanket dropna discard the newest candle in
    # one-way markets and could leave strategy decisions several bars stale.
    d["rsi"] = d["rsi"].mask((loss == 0) & (gain > 0), 100.0)
    d["rsi"] = d["rsi"].mask((loss == 0) & (gain == 0), 50.0)
    tr = pd.concat([(d.high-d.low), (d.high-d.close.shift()).abs(), (d.low-d.close.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    d["vol_sma20"] = d.volume.rolling(20).mean()
    d["support_20"] = d.low.rolling(20).min().shift(1)
    d["resistance_20"] = d.high.rolling(20).max().shift(1)
    up_move = d.high.diff()
    down_move = -d.low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=d.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=d.index)
    atr_w = tr.ewm(alpha=1/14, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False).mean() / atr_w.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False).mean() / atr_w.replace(0, np.nan)
    dx = 100 * (plus_di-minus_di).abs() / (plus_di+minus_di).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1/14, adjust=False).mean()
    # MACD
    macd = d.close.ewm(span=12, adjust=False).mean() - d.close.ewm(span=26, adjust=False).mean()
    d["macd_line"] = macd
    d["macd_signal"] = macd.ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d.macd_line - d.macd_signal
    rsi_min, rsi_max = d.rsi.rolling(14).min(), d.rsi.rolling(14).max()
    d["stoch_rsi"] = 100*(d.rsi-rsi_min)/(rsi_max-rsi_min).replace(0,np.nan)
    tp=(d.high+d.low+d.close)/3
    tp_sma=tp.rolling(20).mean()
    tp_mad=tp.rolling(20).apply(lambda x: np.mean(np.abs(x-np.mean(x))),raw=True)
    d["cci"]=(tp-tp_sma)/(0.015*tp_mad.replace(0,np.nan))
    d["roc"]=d.close.pct_change(12)*100
    d["bb_mid"]=d.close.rolling(20).mean()
    bb_std=d.close.rolling(20).std()
    d["bb_upper"],d["bb_lower"]=d.bb_mid+2*bb_std,d.bb_mid-2*bb_std
    d["kc_mid"]=d.close.ewm(span=20,adjust=False).mean()
    d["kc_upper"],d["kc_lower"]=d.kc_mid+1.5*d.atr,d.kc_mid-1.5*d.atr
    d["obv"]=(np.sign(d.close.diff()).fillna(0)*d.volume).cumsum()
    mfm=((d.close-d.low)-(d.high-d.close))/(d.high-d.low).replace(0,np.nan)
    d["cmf"]=(mfm*d.volume).rolling(20).sum()/d.volume.rolling(20).sum().replace(0,np.nan)
    pos=(tp*d.volume).where(tp.diff()>0,0).rolling(14).sum()
    neg=(tp*d.volume).where(tp.diff()<0,0).rolling(14).sum()
    d["mfi"]=100-100/(1+pos/neg.replace(0,np.nan))
    # MFI is 100 with only positive flow, 0 with only negative flow, and
    # neutral when both sides are zero. Do not lose valid candles to NaN here.
    d["mfi"] = d["mfi"].mask((neg == 0) & (pos > 0), 100.0)
    d["mfi"] = d["mfi"].mask((pos == 0) & (neg > 0), 0.0)
    d["mfi"] = d["mfi"].mask((pos == 0) & (neg == 0), 50.0)
    d["ichimoku_tenkan"]=(d.high.rolling(9).max()+d.low.rolling(9).min())/2
    d["ichimoku_kijun"]=(d.high.rolling(26).max()+d.low.rolling(26).min())/2
    d["ichimoku_span_a"]=(d.ichimoku_tenkan+d.ichimoku_kijun)/2
    d["ichimoku_span_b"]=(d.high.rolling(52).max()+d.low.rolling(52).min())/2
    hl2=(d.high+d.low)/2
    d["supertrend_upper"],d["supertrend_lower"]=hl2+3*d.atr,hl2-3*d.atr
    st=np.where(d.close>=d.supertrend_upper.shift(1),1,np.where(d.close<=d.supertrend_lower.shift(1),-1,np.nan))
    d["supertrend"]=pd.Series(st,index=d.index).ffill().fillna(0)
    d["psar_proxy"]=np.where(d.close>=d.close.shift(1),d.low.rolling(5).min(),d.high.rolling(5).max())
    body=(d.close-d.open).abs()
    rng=(d.high-d.low).replace(0,np.nan)
    lw=np.minimum(d.open,d.close)-d.low
    uw=d.high-np.maximum(d.open,d.close)
    d["bullish_engulfing"]=((d.close>d.open)&(d.close.shift(1)<d.open.shift(1))&(d.close>=d.open.shift(1))&(d.open<=d.close.shift(1))).astype(int)
    d["bearish_engulfing"]=((d.close<d.open)&(d.close.shift(1)>d.open.shift(1))&(d.open>=d.close.shift(1))&(d.close<=d.open.shift(1))).astype(int)
    d["pin_bar_bull"]=((lw>=2*body)&(uw<=body)&(lw/rng>.5)).astype(int)
    d["pin_bar_bear"]=((uw>=2*body)&(lw<=body)&(uw/rng>.5)).astype(int)
    d["doji"]=(body/rng<=.1).astype(int)
    d["inside_bar"]=((d.high<d.high.shift(1))&(d.low>d.low.shift(1))).astype(int)
    d = d.replace([np.inf,-np.inf],np.nan)
    # Keep the existing 200-bar warm-up (sma200) and discard rows only when a
    # field used by current entry/exit analysis is unavailable. Indicators such
    # as CCI, Stoch RSI and MFI are informative but optional and must not decide
    # which candle is considered the latest one.
    required = [
        "open", "high", "low", "close", "volume", "ema20", "ema50", "ema200",
        "sma200", "rsi", "atr", "vol_sma20", "support_20", "resistance_20",
        "adx", "macd_hist",
    ]
    if "open_time" in d.columns:
        required.append("open_time")
    return d.dropna(subset=required).reset_index(drop=True)


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Backward-compatible alias for the original engine function name."""
    return compute_features(df)


def bybit_rows_to_frame(rows) -> pd.DataFrame:
    """Convert Bybit V5 kline rows [start, open, high, low, close, volume, turnover]
    into the OHLCV DataFrame expected by compute_features().
    """
    parsed = []
    for row in rows:
        if len(row) < 6:
            continue
        try:
            parsed.append({
                "open_time": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": float(row[4]),
                "volume": float(row[5]),
            })
        except (TypeError, ValueError, OverflowError):
            continue
    return pd.DataFrame(parsed, columns=["open_time", "open", "high", "low", "close", "volume"])


def compute_features_from_bybit_rows(rows) -> pd.DataFrame:
    """Compute exactly the same features for Bybit kline rows as the trading engine."""
    return compute_features(bybit_rows_to_frame(rows))
