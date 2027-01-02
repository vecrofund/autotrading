V5.8.30.1 — LOGGING FORMAT FIX

Fixed the 15m CLOSED log call: the price argument is now passed in the correct position, preventing TypeError: must be a real number, not str. No strategy, risk, API budget, or paper-trading behavior changed.

V5.8.30 — BYBIT ALL ACTIVE USDT LINEAR PERPETUALS
==================================================
Based on the uploaded V5.8.29 archive.

- Discovers all active Bybit USDT-settled LinearPerpetual instruments with cursor pagination.
- Uses Bybit linear perpetual OHLCV and lastPrice public endpoints; no exchange key needed.
- Rotates through the full discovered universe in batches (default 20 symbols/cycle); open positions are always prioritized.
- 15m entry timing, completed-candle 1h/4h confirmation, 1D context.
- Local indicators: EMA/SMA 20/50/200, UTC-session VWAP, RSI, Stoch RSI, MACD, CCI, ROC, ADX/DMI, ATR, Bollinger, Keltner, OBV, MFI, CMF, Ichimoku, Supertrend, PSAR proxy, support/resistance, engulfing, pin bars, doji, inside bar.
- Local indicator computation does not spend OpenAI API tokens. Existing prefilter, AI Challenge and API caps remain.
- PAPER ONLY: no live trading/order endpoints are called.

CONFIG (.env)
SCAN_BATCH_SIZE=20
SCAN_BATCH_PAUSE_SECONDS=0.15
UNIVERSE_REFRESH_SECONDS=21600
TICKER_REFRESH_SECONDS=20
UNIVERSE_MAX_SYMBOLS=0
BYBIT_BASE_URL=https://api.bybit.com

LIMITATIONS
- Full universe is scanned over rotating batches, not every symbol in one instant. Approximate full-pass cycles = ceil(active contracts / SCAN_BATCH_SIZE).
- PSAR is a simplified proxy, not an exact TradingView implementation. Other indicator formulas are standard local approximations, not every proprietary/community TradingView script.
- 1D is contextual; entry gate still requires 1h and 4h alignment.
- Protective price checks use Bybit lastPrice, not markPrice. Liquidation remains simplified and is not exchange-accurate.
- Taker fee default remains 0.055% per side; confirm actual account tier.
- Existing SQLite paper positions are retained; newly discovered contracts receive empty state rows.
