V5.8.52 PAPER CLOSE-SAFETY FIX
- Makes close_position idempotent: no trade row or cash credit when the state has no active quantity.
- Preserves existing PAPER strategy, SL/TP, fees and slippage behavior.
- Version labels updated to V5.8.52.
- Backup your existing project/database before installing. This patch does not rewrite existing trade history.
