V5.8.25 – AI CHALLENGE (single-call self-critique)

PAPER only. No live orders.

Changes:
- Keeps the V5.8.24 deterministic, symbol-agnostic entry/reversal filter.
- Adds a two-pass reasoning instruction within the SAME OpenAI API request:
  1) form a provisional market view;
  2) challenge it with the strongest counter-evidence, late-entry risk,
     nearby support/resistance, trend/momentum/volume agreement and extension;
  3) issue a final BUY/SELL/HOLD/UPDATE decision.
- Conflicting or weak evidence should lead to HOLD.
- AI confidence is explicitly an evidence-quality score, NOT a win probability.
- The model returns challenge, counter_case and invalidation fields.
  These are appended to the existing decision rationale, so the AI Analysis
  page and market_snapshots audit record can show why the first idea was rejected
  or retained. No second API call is made.
- Does not change API model, leverage, position sizing, fees, SL/TP mechanics,
  or paper/live mode.
- Entry filter and market snapshot auditing from V5.8.24 remain active.

Note:
Self-critique is not independent verification and does not guarantee better
performance. Keep PAPER mode enabled and evaluate a meaningful sample before
considering any strategy changes.
