V5.10.7 — CRYPTO-ONLY NEW ENTRIES + TRUE WAIT
============================================

Base: v5.10.6-mtf2-exit3-entry21
Version file: 5.10.7

Changes
-------
1. Bybit new-entry universe is restricted to confirmed crypto USDT-settled
   linear perpetuals using Bybit instrument metadata:
   - Trading status
   - quoteCoin=USDT and settleCoin=USDT
   - contractType=LinearPerpetual
   - symbolType, marketRegion and underlyingTicker must be present and empty
   - known TradFi underlyings are explicitly rejected
   Unknown/incomplete metadata fails closed for NEW entries.

2. LOCAL ENTRY ANALYSIS V2.2:
   - WAIT now has size_multiplier=0.0 and never opens a position.
   - BLOCK remains 0.0.
   - APPROVE_REDUCED remains 0.5 of normal per-trade margin.
   - APPROVE remains 1.0 of normal per-trade margin.
   - quality_score is still a deterministic diagnostic score, not a win probability.

3. Bybit Market Update is intentionally unchanged:
   `/v5/market/tickers?category=linear` continues to refresh all linear tickers.
   Already-open positions, including any legacy non-crypto position, remain
   included in the management scan so they can be marked, protected and closed.
   The crypto filter affects only new position entries.

Not changed
-----------
- No live orders; PAPER mode remains.
- No API key requirement.
- No OpenAI/Claude API calls added.
- Existing 3-stage exit logic and database schema are unchanged.
- 1m position management, full 1D structure, confidence calibration and
  multi-agent research are NOT part of this release.

Validation
----------
- Python compile
- existing bot --self-test plus V5.10.7 regression tests
- Bybit crypto metadata fixtures (crypto, XAUT/PAXG, TradFi, equities,
  unknown metadata, invalid market status and quote asset)
- Wait decision tier test proving WAIT/BLOCK never authorise entry
