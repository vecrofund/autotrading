AutoTrading v5.10.4
Upgrade base: v5.10.3

AI ANALYSIS PAGE
- Combines the full AI/LOCAL decision table and the LENS PASS/REJECT review into one unified per-market table.
- Five LENS performance summaries are compact cards above the table, not a second wide table.
- Each market row includes latest AI/LOCAL decision, confidence, price, status, LONG LENS, SHORT LENS, 15m/1h/4h trends and reason summary.
- Clicking a row opens the shared detailed 15m/1h/4h analysis for that symbol.
- Removes the separate "Sandorio analizė ir sprendimų laiko juosta" panel from the AI Analysis page.
- Trade Details keeps the trade-specific timeline; this change does not remove it there.

MONTHLY ROI
- The old dashboard metric summed each closed trade's P/L divided by that trade's own margin. That is a sum of per-trade returns, not account-level monthly return.
- The main KPI is now "Mėnesio grąža · realizuota": monthly closed-trade net P/L divided by a Modified Dietz weighted opening-equity base.
- The denominator uses contributed capital and realized P/L before the month, plus deposits during the month weighted by the fraction of the month remaining when they were added.
- Unrealized P/L is excluded from this realized-return KPI.
- The prior sum of individual trade ROI percentages remains visible as "Sandorių ROI suma" and is explicitly labeled as diagnostic, not account return.
- The calculation uses the server's local timezone and existing capital_transactions ledger. If there is no usable opening capital basis, the KPI displays a dash rather than a misleading zero.

FILES
- dashboard.py
- VERSION
- README_V5_10_4.txt

Only the dashboard layer is changed. Existing trading engine, database, settings, and Trade Details event timeline remain untouched.
