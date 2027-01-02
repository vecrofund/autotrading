V5.8.38.1 – CHART SYMBOL SEARCH FIX
- Fixed broken selector: JS previously looked for chartMarketButtons while HTML contained chartSymbolSelect, leaving the control empty.
- Replaced non-searchable select with a searchable input + datalist containing all loaded Bybit USDT perpetual symbols.
- Type BTC, ETH, SOL or a full symbol; choose a valid result, or press Enter.
- Keeps existing database, .env, AI settings and paper state when overlaying this update onto the V5.8.38 folder.
- PAPER ONLY.
