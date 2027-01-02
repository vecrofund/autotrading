V5.8.28 – API Cost Optimization + AI Challenge

PAPER only. No live orders.

Cost controls:
- Deterministic local technical prefilter skips AI calls for flat symbols with no
  aligned EMA/MACD setup, weak ADX/volume, or poor room to nearby support/resistance.
- Existing open positions ALWAYS continue to receive AI management calls.
- AI context shortened from 20 to 12 recent rows and from 8 to 5 candle samples.
- AI Challenge is retained in the same API call; output is constrained to concise
  rationale/challenge/counter-case/invalidation fields.
- Max output budget reduced from 900 to 650 tokens.
- Daily API spend hard cap defaults to $0.50 UTC/day:
  MAX_DAILY_API_SPEND_USD (can be overridden in .env).
- Existing lifetime hard cap remains $4.50 by default:
  MAX_API_SPEND_USD (can be overridden in .env).
- When a cap is reached, new AI calls pause and decisions safely become HOLD.
  The bot continues market polling, stop/target checks, and existing-position
  management through the normal deterministic SL/TP checks. Note that AI-based
  management decisions are paused while the cap is reached.

Prefilter:
- Only flat symbols are prefiltered.
- A looser candidate check looks for aligned EMA20/EMA50 and MACD, RSI range,
  ADX >=14, volume >=0.65x, and at least 0.6 ATR room to nearby structure.
- This is only a cost-saving screen, not an entry authorization. V5.8.24
  deterministic entry_gate still decides whether BUY/SELL can open/reverse.
- Every skipped symbol still gets a local HOLD decision and market snapshot.

The $0.50 daily default is deliberately conservative because the current project
budget is limited. Change in .env only if desired; do not enable automatic
recharging. Monitor API spend dashboard. AI Challenge is not independent
verification and does not guarantee profitability.
