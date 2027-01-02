V5.10.7.7 — HULL PAPER dashboard and configurable strategy controls

- Adds a separate HULL + AlphaTrend dashboard for the 5m and 15m Forward PAPER
  accounts: equity, realized/unrealized P/L, open positions, and per-position
  candle charts with entry, initial SL, active SL, TP, and event markers.
- Adds validated dashboard controls for HMA / AlphaTrend inputs, 5m MTF,
  closed-signal freshness, entry gap, TP, position sizing, ATR stops/trailing,
  portfolio limits, fees, slippage, and timeouts. HULL settings do not alter
  the primary PAPER portfolio or other Forward experiments.
- HULL settings can be saved only when the engine is paused. Indicator and
  entry-filter changes affect new entries; trailing, timeout, and cost settings
  can also affect open HULL positions from the next candle.
- HULL dashboard and chart reads use a read-only database connection and do
  not wait for the shared lock used by full LENS/Forward analysis.
- Preserves the separate HULL portfolios and their history in
  `strategies/forward_paper.sqlite3`. Default 5m sizing is 3.6% of its current
  virtual equity at 10x (about 9 USDT margin / 90 USDT nominal at 250 USDT
  equity); 15m sizing remains 3% of its 300 USDT virtual account at 10x.
- New main-bot entries use the existing Legacy SL/TP and post-TP ATR management.
  The three-stage exit policy is no longer assigned to new positions. Positions
  already stored with that policy continue to be managed by their saved policy.
- PAPER only; no exchange orders are submitted. Existing database paths and
  persisted account balances are unchanged.
