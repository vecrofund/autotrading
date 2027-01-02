AUTOTRADING V5.9.7 — FULL MARKET ANALYSIS + EXECUTION-ONLY POSITION CAP

Main changes
- Default scan scope is all eligible active crypto USDT-settled linear perpetual contracts on Bybit. Legacy TOP_LIQUID selections are upgraded to ALL; only an explicit SELECTED list narrows the universe.
- Scanner advances through the complete universe in rotating batches (SCAN_BATCH_SIZE, default 20), so open positions are checked between batches rather than waiting for the entire universe download.
- Existing open positions are included in every batch for monitoring and management.
- New entries require valid completed 15m timing plus aligned, available 1h and 4h context; missing 4h data is a blocker for opening, not silently treated as confirmation.
- MAX_OPEN_POSITIONS (default 8) restricts only new position execution. Dashboard launch explicitly sets UNIVERSE_MAX_SYMBOLS=0 so an old .env cap cannot silently truncate the discovered universe.
- If a valid entry is found while capacity is full, the signal is still fully analyzed and recorded with the explicit reason: Blocked: Max opened trades (n/8). Capacity, per-symbol cooldown and trading-pause blockers are logged together when applicable.
- Market preparation uses at least 2 and at most 8 parallel workers (default 4). DB writes, portfolio checks and paper execution remain serial to avoid race conditions.
- In AI mode, OpenAI review is limited to prefiltered candidate setups and open positions; deterministic local/LENS analysis still runs for every scanned market. This avoids one expensive AI call per market.
- Market selection UI now offers ALL (default) or SELECTED. Existing selected_markets.json files without scan_mode are treated as ALL.
- Market scan progress is atomically published to market_scan_status.json and shown in Dashboard Live Analysis.
- Live Analysis now displays latest confirmation rows across the full observed universe, not only the most recent 600 review records.

Safety / limitations
- All eligible crypto USDT linear perpetual markets are analyzed; synthetic non-crypto perpetuals remain excluded by the existing NON_CRYPTO_BASES list.
- Markets with insufficient completed candle history or unavailable Bybit data are marked/skipped with an error; they are not silently treated as valid signals.
- This does not guarantee profitability. PAPER forward results and costs/slippage must be evaluated before enabling any real-money execution.
- The 8-position limit remains an execution limit. When full, signal analysis and logging continue.
