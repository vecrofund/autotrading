AutoTrading v5.9.9

Trade Details chart execution-marker alignment fix.

Changes:
- Replaces the misleading aboveBar/belowBar B/S entry marker with an execution point
  positioned at the exact simulated fill price and the candle containing entry_ts.
- Keeps the horizontal ENTRY price line on the candlestick series price scale.
- If the simulated fill is outside the entry candle OHLC range, draws a dashed connector
  from the nearest candle wick edge to the exact fill point. Candle OHLC values are never
  modified to force visual alignment.
- Repositions the execution marker when the chart is resized, panned, zoomed, or live
  candle data is updated.
- Updates the visible dashboard build label to V5.9.9.

Files changed: dashboard.py, VERSION.

Validation performed:
- Python syntax compilation passed.
- Dashboard inline JavaScript passed Node.js syntax checking.
- Entry-marker coordinate regression checks passed for in-range and out-of-range fills.

Install by creating a versioned copy of v5.9.8 and switching current after validation.
No database files are included or overwritten.
