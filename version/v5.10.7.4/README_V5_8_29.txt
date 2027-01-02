V5.8.29 — MULTI-TIMEFRAME 15m + 1h + 4h

Changes:
- Keeps the existing 15m entry timing and AI Challenge / Counter-Case.
- Fetches Binance public spot candles for 1h and 4h.
- Uses only completed 1h/4h candles whose close time is no later than the analyzed 15m candle.
- Adds 1h and 4h EMA20/50/200, RSI, ADX and MACD histogram context to the AI input.
- Defines each higher-timeframe trend as BULLISH, BEARISH or MIXED.
- New LONG entries are blocked unless BOTH 1h and 4h are BULLISH.
- New SHORT entries are blocked unless BOTH 1h and 4h are BEARISH.
- Missing higher-timeframe data causes a safe HOLD; no entry is opened.
- Open positions still receive AI management using the higher-timeframe context.
- GUI build badge updated to V5.8.29.

Important:
- PAPER trading only; no real orders.
- Market data is Binance public SPOT data, not Bybit perpetual mark-price data.
- The 1h/4h filter is a conservative confirmation rule, not a guarantee of profitability.
- The strategy may produce fewer trades. Observe it in paper mode before changing thresholds.

Install:
1. Stop the running bot (Ctrl+C in its terminal).
2. Extract this ZIP.
3. Back up your current ai_paper_trader.py and dashboard.py.
4. Copy the two files from this archive into ~/Downloads/btc_xrp_v5_5_web_terminal/
5. Start with your existing virtual environment, e.g.:
   cd ~/Downloads/btc_xrp_v5_5_web_terminal
   source .venv/bin/activate
   python dashboard.py

Database is not replaced or deleted.
