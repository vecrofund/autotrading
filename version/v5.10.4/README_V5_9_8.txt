AUTOTRADING V5.9.8 — FAIL-CLOSED ENTRY CONFIRMATION + TRADE CHART PRICE ALIGNMENT

ENTRY GATE
- New LONG/SHORT entries now require the existing deterministic 15m/1h/4h checks AND a complete direction-specific five-LENS confirmation packet.
- Default requirement is at least 2 of 5 LENS confirmations for the intended direction (ENTRY_MIN_LENS_PASSES=2; configurable from 1 to 5).
- Missing or failed LENS preview data is fail-closed for fresh entries. The market remains scanned and its decision is recorded; missing confirmation never gets silently treated as a pass.
- Rejection detail is persisted in the decision/snapshot reason, e.g. "LENS XRPUSDT SHORT: 0/5 PASS; required >= 2/5".
- Regression self-tests include XRPUSDT and SHKYNIUSDT: 0/5 LENS results must block even with 95% AI confidence. No symbol-specific blacklist or special-case recommendation is added.
- MAX_OPEN_POSITIONS remains execution-only. Existing position monitoring/SL/TP/liquidation management remains independent from fresh-entry confirmation. A technically valid opposite signal may still close an existing position through the close-only reversal path; that path cannot open an opposite position and does not bypass LENS for new entries.
- Forward PAPER base-gate evaluation uses the same LENS requirement. Individual research strategies continue to report their own independent strategy signals.

TRADE CHART FIX
- Historical and active trade chart endpoints now fetch the candle that contains the exact entry timestamp; previously a trade opened mid-candle could omit that candle because the API query began at the entry timestamp.
- API responses include entry_candle_time and interval_seconds so the entry marker is pinned to the correct candle, not an arbitrary nearest candle where the entry candle was excluded.
- Trade detail candlestick series explicitly includes the exact recorded PAPER fill price in the right-axis autoscale range. The ENTRY horizontal price line and candlestick OHLC now share the same series and price scale.
- Dashboard market chart recalculates the right-hand price axis after ENTRY/SL/TP/LIQ overlays are added.
- The ENTRY line is the exact simulated fill (including configured slippage); it is not expected to equal a candle open/close tick, but its vertical coordinate and right-axis value must represent the same price.

VALIDATION
- Python compile checks: PASS.
- JavaScript syntax check (inline dashboard JS): PASS.
- Entry gate regression checks: 0/5 blocked for XRPUSDT and SHKYNIUSDT; 2/5 passes when other deterministic checks pass.
- Missing LENS packet: blocked for fresh entries.
- Offline Bybit endpoint/visual browser E2E test was not performed in this build environment.

SAFETY
- PAPER mode only. No live orders were enabled.
- This update improves consistency and chart correctness; it does not guarantee strategy profitability.
