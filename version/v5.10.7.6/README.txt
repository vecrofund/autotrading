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
- 5m: not consumed by the strategy; it is a chart display interval selected
  for some position durations.

This patch does not change existing positions, the SQLite schema, .env, DB_PATH,
position size, stop/target values, or any live exchange order behavior. The bot
remains in PAPER mode. Run install_v51076.sh to deploy. rollback_v51076.sh
returns the current symlink to V5.10.7.5.
