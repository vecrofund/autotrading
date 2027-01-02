V5.8.3 PAPER upgrade
====================

What's changed:
- UPDATE may adjust Stop Loss only after the open position reaches +1R,
  measured against the original stop distance captured at entry.
- At/after +1R, the accepted stop cannot be worse than Entry (break-even).
  LONG stops can only move upward; SHORT stops can only move downward.
- Every accepted/rejected SL update is written to the bot log with old/new
  stop and R progress.
- Active positions table shows gross P/L, estimated entry+exit fees, and
  net P/L separately. Estimated exit fee uses FEE_RATE (default 0.1%).
- Adds state.initial_stop with a safe migration; existing open positions
  initialize it from their current stop.
- Includes the V5.8.2 database connection and direction-query fixes.

Install:
1. Stop the bot and dashboard (Ctrl+C in their terminals).
2. Back up your folder and database:
   cp -a ~/Downloads/btc_xrp_v5_5_web_terminal ~/Downloads/btc_xrp_v5_5_web_terminal_backup_v5_8_2
3. Extract this ZIP in ~/Downloads.
4. Copy only ai_paper_trader.py and dashboard.py into your existing folder.
5. Activate venv, compile, start dashboard:
   cd ~/Downloads/btc_xrp_v5_5_web_terminal
   source .venv/bin/activate
   python -m py_compile ai_paper_trader.py dashboard.py
   python dashboard.py

No live exchange orders are sent. PAPER simulation only.
