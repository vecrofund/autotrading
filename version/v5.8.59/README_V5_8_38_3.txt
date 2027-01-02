V5.8.38.3 — Chart dropdown asset list fix

Fix: dashboard process now loads/caches the Bybit USDT perpetual instrument list for /api/status.
The chart dropdown and market-selection page previously read an empty ASSETS list because only the separate trading engine refreshed its own process memory.

No strategy, AI budget, paper-trading, or database logic changed.
After starting, /api/status populates the dashboard's market list; dropdown includes popular symbols and all active USDT perpetuals A-Z.

This requires access to Bybit's public instruments-info endpoint. If that endpoint is unavailable, the dropdown cannot be populated until connectivity returns.
