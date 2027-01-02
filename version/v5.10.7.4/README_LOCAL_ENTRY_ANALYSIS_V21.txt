LOCAL ENTRY ANALYSIS V2.1 — PAPER ONLY
Version: 5.10.6-mtf2-exit3-entry21

What changes
- Activates deterministic local entry analysis at the actual PAPER execution stage.
- Keeps the pre-existing entry_gate, direction-specific LENS, mark-price/liquidation,
  instrument-size, portfolio stop-risk and three-stage exit safeguards.
- Makes no OpenAI/API calls and places no exchange orders.
- Adds the verdict and inputs to entry_analysis_json for later audit.

Position-size tiers
- APPROVE: 100% of normal per-trade margin only when 4h and 1d EMA200 are aligned,
  at least 4/5 direction-specific LENS checks pass, and local quality is >=75/100.
- APPROVE_REDUCED: 50% of normal per-trade margin when 4h EMA200 is aligned,
  at least 3/5 LENS checks pass and quality is >=65/100, but the full tier is not met.
- WAIT: 25% probe when the existing hard gate passes but confirmation is weaker
  (2/5 LENS, quality 55–64.9, or 4h EMA200 is not aligned).
- BLOCK: no new position if the LENS packet is incomplete/insufficient or quality <55.

Sizing meaning
The percentages above multiply the configured normal POSITION_MARGIN_PCT. They do
not mean a percentage of the whole account is spent. With the default 5% margin,
the effective margins are 5%, 2.5%, and 1.25% of current equity, respectively.
Leverage scales notional exposure; it does not change the margin amount.

No database schema migration is required. The installer clones the current version
and its PAPER DB, overlays the new trader code, runs py_compile and --self-test,
then atomically switches the current symlink. On failure it restores the prior
symlink and restarts the previous service if it was active.
