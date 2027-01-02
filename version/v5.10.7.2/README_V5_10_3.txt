AutoTrading v5.10.3 — local trade intelligence and research upgrade

WHAT IS INCLUDED
- Deterministic local specialist agents (no OpenAI calls): Entry Quality, Timeframe Alignment, LENS Confirmation, Market Regime, Portfolio Risk, Exit Management, plus coordinator.
- SHORT RSI 35–50 is an evidence-led scoring preference based on the supplied 82-trade snapshot sample, not a hard entry rule and not a win-probability estimate. SHORT RSI below 35 gets a caution/late-entry penalty.
- Entry Quality is advisory only by default. ENTRY_QUALITY_HARD_GATE stays disabled unless the operator deliberately enables it after independent validation.
- MAE/MFE in R and price percent from newly captured closed 15m OHLC bars; legacy trades without OHLC are not backfilled with guessed values.
- Entry-time provenance stored with each new trade: build version, indicators, 15m/1h/4h context, all LENS reviews, quality score, market regime, local agent decisions, initial stop/target and target R, and portfolio risk check.
- Portfolio stop-risk budget default is 5% of current marked equity. It sums each open position's distance to current stop plus proposed trade risk and adds a same-direction correlation surcharge when enough overlapping stored returns exist. It does not widen stops.
- Market regime performance, SHORT RSI bands and direction-specific ADX groups in the AI Analysis intelligence report. Legacy SHORT RSI may use the nearest direction-matching pre-entry market snapshot within 15 minutes; the UI labels this as a proxy and counts missing values separately.
- Conservative TP/SL replay on captured 15m OHLC, with fees/slippage and stop-first handling when intrabar order is ambiguous. Missing OHLC is reported as skipped, never fabricated.
- Chronological 60/20/20 strategy snapshot replay with frozen rules and no holdout tuning. It is not a full exchange-fill backtest.
- Local mode works without initializing the OpenAI client or making paid API calls.

LENS DEFINITION
1. Trend Alignment
2. Momentum + Volume
3. EMA20 Pullback Zone
4. Breakout Confirmation
5. Anti-Exhaustion
These are local confirmation filters, not separate LLM calls.

IMPORTANT LIMITATIONS
- Existing historical trades span multiple earlier bot versions; they are not proof that v5.10.3 rules produced those results. In the supplied DB, 49 SHORT entries have a direction-matching pre-entry snapshot RSI proxy and 4 SHORT entries have no reliable RSI record.
- MAE/MFE and alternate TP/SL replay improve only after installing the version and collecting new 15m OHLC bars while positions are open. Old trades without captured OHLC remain unavailable.
- Entry Quality is not statistically calibrated. A score of 85 does not mean an 85% win probability.
- Strategy Lab uses historical snapshots for its signal replay; this is not equivalent to tick-by-tick or full OHLC exchange execution.
- Paper Trading does not establish real-fill performance. Remain in PAPER until sufficiently large out-of-sample results after fees/slippage are stable.
- Do not widen stop losses to compensate for weak entries. Validate entry selection, exposure budget and exits separately.

CONFIGURATION
MAX_PORTFOLIO_STOP_RISK_PCT=5.0 (default; bounded by code to 0.5–25%)
ENTRY_QUALITY_HARD_GATE=0 (advisory only by default)
ENTRY_QUALITY_MIN_SCORE=65 (used only when hard gate is explicitly enabled)
ANALYSIS_WORKERS=4 (1–8)

COMMANDS
python ai_paper_trader.py --self-test
python trade_intelligence.py --db paper_trading.sqlite3 --out trade_intelligence_report.json
python trade_management_replay.py --db paper_trading.sqlite3 --out-dir trade_management_replay_ohlc
python strategy_lab.py --db paper_trading.sqlite3 --out-dir strategy_lab_reports_v1_3

VALIDATION AGAINST THE UPLOADED DATABASE (2026-12-22 SNAPSHOT)
- 82 closed historical PAPER trades: 30 winners, 52 losers, 36.6% win rate, +29.8271 USDT net P/L, Profit Factor 1.43. These records span earlier versions and are not a v5.10.3 performance claim.
- The largest winner was +23.0826 USDT. Removing it leaves +6.7446 USDT net P/L and approx. 1.10 Profit Factor; results are therefore concentrated in one outlier.
- On 2026-12-22, 33 trades closed with 8 winners and -15.1033 USDT net P/L.
- Among SHORT trades with a direction-matching pre-entry snapshot proxy: RSI 35–50: 15/28 winners, +39.6507 USDT; RSI <35: 6/21 winners, -5.5560 USDT. This is a small, mixed-version sample; the RSI zone only adjusts advisory score.
- SHORT ADX >40: 0/8 wins and -14.7121 USDT in this sample. ADX >40 only adds a caution score; it is not a hard gate.
- Five chronological monitor folds show earlier positive periods but the last two are negative. This is a realized-trade out-of-sample monitor, not parameter-fit walk-forward and the final data slice is short.
- Legacy TP/SL replay could evaluate 0 of 82 trades: 17 lack complete entry stop/quantity data and 65 lack enough captured post-entry OHLC bars. Do not infer alternate TP/SL outcomes for those records.
