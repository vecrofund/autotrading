V5.10.7.8 — HULL + AlphaTrend in the shared main PAPER portfolio

- Routes confirmed 5m and 15m HULL + AlphaTrend signals into the normal main
  PAPER account; no HULL exchange orders are submitted.
- Migrates open HULL Forward PAPER positions into the main PAPER state before
  HULL monitor threads start. The migration is preflighted and idempotent;
  source rows are marked MIGRATED_TO_MAIN only after the main database commits.
- Keeps HULL-specific stops, targets, 15m TP120 partial closes, trailing, and
  timeouts while sharing main-wallet capacity, cash, Bybit sizing, liquidation,
  and portfolio-risk checks.
- HULL 15m moves the fee-adjusted stop to breakeven at the configurable margin
  ROI threshold (default 35%; about a 3.5% favorable price move at 10x), before
  the 120% ROI partial take-profit. It also checks recorded favorable price
  extremes so already-open positions can activate the stop after an upgrade.
- Stores HULL signals and candles in the main PAPER database. HULL positions
  are identified in the normal active/closed trade tables and use the main
  trade chart for entry, SL, TP, and liquidation levels.
- Live Analizė shows HULL direction and the latest AlphaTrend chart label
  for 5m and 15m independently. Each scanner saves its latest closed bar
  in hull_live_indicators. A label awaits confirmation on the next closed
  bar. The symbol detail shows the last confirmation and its PAPER outcome
  when logged. A label by itself never opens a trade.
- Removes the separate HULL Forward position dashboard/API surface. HULL
  controls remain editable from the Markets settings page.
- HULL 5m / 15m can scan every verified Bybit USDT perpetual market (`0`
  symbol limit). Open HULL positions are queued first, then markets by
  turnover. Each worker analyses its own market as soon as its candles arrive.
  PAPER writes remain serialized and the entry age is rechecked after locking.
  The monitors schedule sweeps from candle boundaries, with a two-minute
  offset for 15m. Both share the existing Bybit request limiter.
- A 15m HULL max-hold setting of `0` disables only the time-stop; SL, TP,
  trailing, liquidation checks, and portfolio risk caps remain active.
- Partial TP proceeds, fees, and realized P/L are aggregated into the final
  main PAPER trade record without double-crediting the wallet.
- Preserves the existing main PAPER database and Forward database paths.
  Installation remains PAPER-only; no live exchange orders are submitted.
