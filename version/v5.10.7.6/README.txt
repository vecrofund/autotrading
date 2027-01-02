V5.10.7.6 — Candle freshness and indicator validity patch

Purpose
- Keep the latest closed candle in the feature frame when optional indicators
  (for example MFI, Stoch RSI, or CCI) are mathematically undefined.
- Define RSI and MFI boundary values for one-way/flat windows.
- Verify that 15m, 1h, 4h, and 1d feature timestamps match the latest eligible
  closed candle; stale higher-timeframe data fails closed.
- Show a clear error in dashboard position analysis if its feature timestamp
  does not match the latest closed 15m bar.

Timeframes
- 15m: primary entry and closed-candle position analysis.
- 1h and 4h: mandatory directional context and entry gating.
- 1d: optional broad context, used by deterministic entry sizing tier.
- 5m: separate Hull + AlphaTrend Forward PAPER observer; it does not enter the
  primary strategy's decision path.

Additional isolated experiment
- HULL_ALPHA_TREND_15M_TP120 monitors the top turnover-ranked selected markets
  (20 by default) using closed 15m candles, HMA 40x2.0 and AlphaTrend 2/60.
- Entry requires the AlphaTrend direction to agree with Hull direction; it has
  no 1h/4h or LENS gate.
- Forward PAPER sizing is a separate 300 USDT virtual account, 3% margin per
  position and 10x leverage. It permits at most 3 open positions.
- Stop is 1.8 ATR; entries with a stop wider than 6% are rejected. At +120%
  net margin ROI, 50% closes and the remaining 50% trails at 1.5 ATR, with
  its stop locked no worse than the TP120 price. Trailing begins on the next
  closed 15m candle; a 12h time stop still applies. Fees and slippage are
  modeled. This is not connected to live orders.
- The experiment adds rows and a 15m candle-history table to
  `strategies/forward_paper.sqlite3`; it does not alter the primary trading DB
  or disable the primary strategy's LENS entry gate.

The bot remains in PAPER mode. The 15m replay was net negative without MTF
confirmation, so the forward result must be treated as experimental rather
than evidence of profitability.
