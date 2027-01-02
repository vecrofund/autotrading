V5.8.4 – Bybit fee/accounting consistency fix

Fees:
- Uses Bybit VIP 0 standard USDT perpetual taker fee: 0.055% per fill.
- All simulated entries/exits are market/taker fills. Maker 0.02% is not used because the bot models market execution.
- Current open V5.8.3 positions are migrated ONCE from the previous 0.10% entry-fee assumption to 0.055%; the difference is refunded to the shared PAPER wallet.
- New opens, closes, reversals, position edits, and estimated close fees use the same fee rate.

Accounting:
- Mark-to-market equity includes estimated closing fee. Entry fee is already deducted from cash and is not double-counted.
- Dashboard uses one server-side calculation for total, realized, unrealized P/L and equity.
- Uses a fresh public Binance ticker for the dashboard mark price (fallback to last closed candle).
- Equity curve is rebuilt from net closed trades plus current marked equity; old inconsistent snapshots are not reused.
- Trade size reserve accounts for leverage when estimating opening fees.

Limitations:
- PAPER only. Price feed remains Binance spot public data, not Bybit perpetual mark price.
- Funding, actual Bybit spread, exact fills, and exchange liquidation tiers are not modeled.
- Bybit fee tiers/region may differ; VIP 0 base rate is used by default. Override with BYBIT_TAKER_FEE_RATE if your My Fee Rate differs.
