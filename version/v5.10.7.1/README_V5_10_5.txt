AutoTrading v5.10.5
Upgrade base: v5.10.4

DASHBOARD MONTHLY ROI DISPLAY
- The dashboard KPI is labeled simply "Mėnesio ROI".
- The card shows only the percentage below the label; no trade count, P/L note, or secondary explanation is displayed in the card.
- The displayed value is the sum of individual ROI percentages for all trades closed in the current calendar month.
- Each closed trade ROI is calculated as net trade P/L divided by that trade's used margin, multiplied by 100.
- The calculation uses net P/L from the stored closed trade record and margin / initial_margin / position_margin, falling back to qty * entry / leverage when needed.
- The monthly ROI sum is not account-equity growth; it is the user's requested sum of per-trade percentage returns.

SCOPE
- Only dashboard.py presentation logic is changed; VERSION and this README are added.
- Trading logic, settings, database schema, trade history, and capital calculations are unchanged.
