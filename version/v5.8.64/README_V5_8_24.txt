V5.8.24 – Conservative Entry Filter + Market Audit

PAPER only. No live orders.

Changes:
- Adds ADX(14), prior 20-candle support and resistance levels, and volume ratio to AI context.
- AI instructions warn against chasing shorts into oversold/support and longs into overbought/resistance.
- Deterministic, symbol-agnostic entry/reversal gate:
  * confidence >= 75%
  * ADX >= 16
  * volume >= 0.65x 20-candle average
  * SHORT: RSI > 35, close < EMA20 < EMA50, MACD histogram < 0,
    support at least 0.6 ATR below price
  * LONG: RSI < 65, close > EMA20 > EMA50, MACD histogram > 0,
    resistance at least 0.6 ATR above price
- Rejected entries/reversals are visible in AI decision rationale and bot log.
- An opposite signal cannot close an existing position unless the new direction
  passes the gate first.
- Persists market_snapshots for every AI decision: indicator values, support/
  resistance, action, confidence, filter outcome, position direction and rationale.
- New positions store entry_ts; closing trades copy it to trade history.

Existing open positions are not force-closed or modified by this update.
The entry filter applies only to new entries and reversals. Existing SL/TP
execution and position management are otherwise unchanged.

The filter is intentionally conservative and may reduce trade frequency.
It is an experiment, not evidence of profitability. Keep PAPER mode enabled.
