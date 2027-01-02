#!/usr/bin/env python3
"""
V5.10.7.8: Route HULL/AlphaTrend signals and positions through the primary PAPER portfolio.
- Public Bybit USDT linear perpetual market data; no exchange keys and no live orders.
- AI proposes BUY / HOLD / SELL decisions; deterministic risk controls execute paper trades.
- One multi-timeframe evaluation per newly closed 15m candle, using the last closed 15m / 1h / 4h context.
"""
import os, time, json, sqlite3, logging, re, threading, uuid, sys, math
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal, ROUND_DOWN
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace

try:
    APP_VERSION = (Path(__file__).resolve().parent / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
except Exception:
    APP_VERSION = "unknown"

import requests
import pandas as pd
import numpy as np
from dotenv import load_dotenv
try:
    from openai import OpenAI
except ImportError:
    OpenAI = None
import local_strategy_engine
import indicators as shared_indicators
import strategy_forward
import hull_alpha_strategy
import trade_intelligence
import mtf_snapshot_store  # Additive MTF telemetry; never participates in trade decisions.
import bybit_instrument_filter

load_dotenv()
# V5.10.7.5: scan only Bybit-confirmed crypto USDT linear perpetuals for new entries.
SYMBOLS = []
# The dashboard may pass an explicit selection. If it passes the full universe,
# the engine rotates across the complete eligible universe for analysis by default.
REQUESTED_SYMBOLS = [x.strip().upper() for x in os.getenv("SYMBOLS", "").split(",") if x.strip()]
# Full-universe analysis is the default. TOP_LIQUID_SYMBOLS is retained only
# for configuration compatibility; legacy TOP_LIQUID mode now upgrades to ALL.
TOP_LIQUID_SYMBOLS = max(1, min(100, int(os.getenv("TOP_LIQUID_SYMBOLS", "20"))))
# Bybit's linear category can also contain synthetic equities/commodities.
INTERVAL = "15m"
BYBIT_BASE_URL = os.getenv("BYBIT_BASE_URL", "https://api.bybit.com")
UNIVERSE_REFRESH_SECONDS = int(os.getenv("UNIVERSE_REFRESH_SECONDS", "21600"))
TICKER_REFRESH_SECONDS = int(os.getenv("TICKER_REFRESH_SECONDS", "20"))
SCAN_BATCH_SIZE = max(1, min(200, int(os.getenv("SCAN_BATCH_SIZE", "20"))))
PRIORITY_SCAN_SYMBOLS = max(20, int(os.getenv("PRIORITY_SCAN_SYMBOLS", "100")))
BACKGROUND_SCAN_EVERY = max(2, int(os.getenv("BACKGROUND_SCAN_EVERY", "5")))
# Request pacing is enforced centrally by _reserve_bybit_request_slot; no extra
# per-symbol sleep is needed when cycling through the full universe.
SCAN_BATCH_PAUSE_SECONDS = max(0.0, float(os.getenv("SCAN_BATCH_PAUSE_SECONDS", "0")))
BYBIT_MIN_REQUEST_INTERVAL = max(0.20, float(os.getenv("BYBIT_MIN_REQUEST_INTERVAL", "0.25")))
ANALYSIS_WORKERS = max(1, min(8, int(os.getenv("ANALYSIS_WORKERS", "4"))))
BYBIT_KLINE_CACHE_SECONDS = max(30, int(os.getenv("BYBIT_KLINE_CACHE_SECONDS", "90")))
_bybit_request_lock = threading.Lock()
_bybit_next_request_at = 0.0
_bybit_kline_cache = {}
UNIVERSE_MAX_SYMBOLS = int(os.getenv("UNIVERSE_MAX_SYMBOLS", "0"))
_universe_loaded_at = 0.0
_ticker_cache = {}  # Last traded price cache (execution/mark-to-market simulation)
_ticker_mark_cache = {}  # Bybit Mark Price cache (liquidation trigger only)
_ticker_turnover = {}
_ticker_change_24h = {}
_ticker_cache_at = 0.0
_lens_market_data_cache = {}
_lens_market_data_lock = threading.Lock()
_risk_limit_cache = {}  # symbol -> (fetched_at, normalized risk tiers)
_instrument_size_rules = {}  # symbol -> Bybit min notional / qty step / max market qty
RISK_LIMIT_CACHE_SECONDS = max(60, int(os.getenv("RISK_LIMIT_CACHE_SECONDS", "900")))
LIQUIDATION_STOP_BUFFER_PCT = max(0.1, min(2.0, float(os.getenv("LIQUIDATION_STOP_BUFFER_PCT", "0.5"))))
_scan_cursor = 0
_background_scan_cursor = 0
_scan_cycle_count = 0
_scan_cycle_complete = True
_scan_pass_number = 0
_scan_pass_started_at = None
_scan_last_completed_at = None
_scan_progress_file = Path(__file__).resolve().parent / "market_scan_status.json"
_market_selection_file = Path(__file__).resolve().parent / "selected_markets.json"

START_BALANCE = float(os.getenv("START_BALANCE", "200"))
# MARGIN is a percentage of CURRENT marked-to-market virtual equity.
# Position notional = MARGIN * LEVERAGE; leverage scales exposure, not the MARGIN amount.
POSITION_MARGIN_PCT = float(os.getenv("POSITION_MARGIN_PCT", os.getenv("POSITION_NOTIONAL_PCT", os.getenv("TRADE_MARGIN_PCT", "5"))))
LEVERAGE = float(os.getenv("LEVERAGE", "10"))
MAX_OPEN_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "8"))
# A fresh entry must have corroboration from at least this many LENS modules.
# direction-specific LENS confirmation models. Fresh SHORT entries also need
# either an EMA20 pullback or a structure breakout.
ENTRY_MIN_LENS_PASSES = int(os.getenv("ENTRY_MIN_LENS_PASSES", "6"))
ENTRY_HTF_RSI_EXHAUSTION_LOW = float(os.getenv("ENTRY_HTF_RSI_EXHAUSTION_LOW", "30"))
ENTRY_MAX_SIGNAL_GAP_ATR = float(os.getenv("ENTRY_MAX_SIGNAL_GAP_ATR", "0.5"))
MAX_PORTFOLIO_STOP_RISK_PCT = float(os.getenv("MAX_PORTFOLIO_STOP_RISK_PCT", "5.0"))
ENTRY_QUALITY_HARD_GATE = os.getenv("ENTRY_QUALITY_HARD_GATE", "0").strip().lower() in ("1", "true", "yes")
ENTRY_QUALITY_MIN_SCORE = float(os.getenv("ENTRY_QUALITY_MIN_SCORE", "65"))

ENTRY_LENS_KEYS = trade_intelligence.LENS_KEYS
if not np.isfinite(POSITION_MARGIN_PCT) or not (0.5 <= POSITION_MARGIN_PCT <= 100.0):
    raise ValueError("POSITION_MARGIN_PCT must be between 0.5 and 100 percent of current equity.")
if not np.isfinite(LEVERAGE) or not (1.0 <= LEVERAGE <= 10.0):
    raise ValueError("LEVERAGE must be between 1x and 10x.")
if not (1 <= MAX_OPEN_POSITIONS <= 50):
    raise ValueError("MAX_OPEN_POSITIONS must be between 1 and 50.")
if not np.isfinite(START_BALANCE) or START_BALANCE <= 0:
    raise ValueError("START_BALANCE must be finite and positive.")
if not (1 <= ENTRY_MIN_LENS_PASSES <= len(ENTRY_LENS_KEYS)):
    raise ValueError(f"ENTRY_MIN_LENS_PASSES must be between 1 and {len(ENTRY_LENS_KEYS)}.")
if (not np.isfinite(ENTRY_HTF_RSI_EXHAUSTION_LOW)
        or not (0.0 < ENTRY_HTF_RSI_EXHAUSTION_LOW < 50.0)):
    raise ValueError("ENTRY_HTF_RSI_EXHAUSTION_LOW must be finite and between 0 and 50.")
if (not np.isfinite(ENTRY_MAX_SIGNAL_GAP_ATR)
        or not (0.0 < ENTRY_MAX_SIGNAL_GAP_ATR <= 5.0)):
    raise ValueError("ENTRY_MAX_SIGNAL_GAP_ATR must be finite and between 0 and 5.")
if (not np.isfinite(MAX_PORTFOLIO_STOP_RISK_PCT)
        or not 0.5 <= MAX_PORTFOLIO_STOP_RISK_PCT <= 25.0):
    raise ValueError("MAX_PORTFOLIO_STOP_RISK_PCT must be finite and between 0.5 and 25.")
if (not np.isfinite(ENTRY_QUALITY_MIN_SCORE)
        or not 0.0 <= ENTRY_QUALITY_MIN_SCORE <= 100.0):
    raise ValueError("ENTRY_QUALITY_MIN_SCORE must be finite and between 0 and 100.")
RISK_PCT = float(os.getenv("RISK_PCT", "0.03"))
BYBIT_TAKER_FEE_RATE = float(os.getenv("BYBIT_TAKER_FEE_RATE", "0.00055"))  # Bybit VIP 0 USDT perpetual market/taker
SLIPPAGE = float(os.getenv("SLIPPAGE", "0.0002"))
POST_TP_TRAIL_ATR = float(os.getenv("POST_TP_TRAIL_ATR", "1.5"))
if not np.isfinite(BYBIT_TAKER_FEE_RATE) or not 0.0 <= BYBIT_TAKER_FEE_RATE <= 0.05:
    raise ValueError("BYBIT_TAKER_FEE_RATE must be finite and between 0 and 0.05.")
if not np.isfinite(SLIPPAGE) or not 0.0 <= SLIPPAGE <= 0.10:
    raise ValueError("SLIPPAGE must be finite and between 0 and 0.10.")
if not np.isfinite(POST_TP_TRAIL_ATR) or not 0.5 <= POST_TP_TRAIL_ATR <= 5.0:
    raise ValueError("POST_TP_TRAIL_ATR must be finite and between 0.5 and 5.")
if not np.isfinite(RISK_PCT) or not 0.0 <= RISK_PCT <= 1.0:
    raise ValueError("RISK_PCT must be finite and between 0 and 1.")

# New entries use Legacy; existing positions continue under their stored exit policy.
EXIT_POLICY_THREE_STAGE = "BE_TRAIL_3STAGE_V1"
EXIT_INITIAL_SL_PCT = 0.0200       # 2.0% adverse move from entry
EXIT_BE_TRIGGER_PCT = 0.0100       # 1.0% favorable excursion
EXIT_BE_BUFFER_PCT = 0.0015        # +0.15% above/below entry
EXIT_TRAIL_TRIGGER_PCT = 0.0200    # 2.0% favorable excursion
EXIT_TRAIL_DISTANCE_PCT = 0.0080   # 0.8% from best favorable extreme
NEW_ENTRY_EXIT_POLICY = "LEGACY"
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "20"))
MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")
MAX_API_SPEND_USD = min(5.00, max(0.0, float(os.getenv("MAX_API_SPEND_USD", "4.50"))))
MAX_DAILY_API_SPEND_USD = min(3.00, max(0.0, float(os.getenv("MAX_DAILY_API_SPEND_USD", "3.00"))))
# OpenAI Standard API rates, USD per 1M tokens. gpt-6-luna is the default.
MODEL_PRICING = {
    "gpt-6-luna": {"input": 0.10, "cached_input": 0.01, "output": 0.50},
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05, "output": 5.00},
    "gpt-6.2-sol": {"input": 2.00, "cached_input": 0.10, "output": 10.00},
    "gpt-6.3-astra": {"input": 8.00, "cached_input": 0.40, "output": 40.00},
}
MAX_OUTPUT_TOKENS = max(150, min(2000, int(os.getenv("MAX_OUTPUT_TOKENS", "650"))))
MAX_API_CALLS_PER_HOUR = max(1, min(600, int(os.getenv("MAX_API_CALLS_PER_HOUR", "30"))))
AI_ENABLED = os.getenv("AI_ENABLED", "1").strip().lower() not in ("0", "false", "no")
AI_MANAGE_OPEN_POSITIONS = os.getenv("AI_MANAGE_OPEN_POSITIONS", "1").strip().lower() not in ("0", "false", "no")

# V5.8.46: persistent three-mode strategy selection (read-only by the engine).
MODE_SETTINGS_PATH = Path(__file__).resolve().parent / "ai_settings.json"
try:
    _mode_cfg = json.loads(MODE_SETTINGS_PATH.read_text(encoding="utf-8"))
except Exception:
    _mode_cfg = {}
TRADING_MODE = str(_mode_cfg.get("mode", "HYBRID")).upper()
if TRADING_MODE not in {"LOCAL", "HYBRID", "AI"}:
    TRADING_MODE = "HYBRID"
AI_ENABLED = bool(_mode_cfg.get("enabled", AI_ENABLED)) and TRADING_MODE != "LOCAL"
AI_MANAGE_OPEN_POSITIONS = bool(_mode_cfg.get("manage_open_positions", AI_MANAGE_OPEN_POSITIONS))
MAX_DAILY_API_SPEND_USD = min(3.00, max(0.0, float(_mode_cfg.get("daily_budget_usd", MAX_DAILY_API_SPEND_USD))))
MAX_API_SPEND_USD = min(5.00, max(0.0, float(_mode_cfg.get("lifetime_budget_usd", MAX_API_SPEND_USD))))
MAX_OUTPUT_TOKENS = max(150, min(2000, int(_mode_cfg.get("max_output_tokens", MAX_OUTPUT_TOKENS))))
MAX_API_CALLS_PER_HOUR = max(1, min(600, int(_mode_cfg.get("max_calls_per_hour", MAX_API_CALLS_PER_HOUR))))


def get_model_pricing(model):
    pricing = MODEL_PRICING.get(str(model).lower())
    if pricing is None:
        raise RuntimeError(f"No verified API price table for model {model!r}; add its official rates.")
    return pricing

def calculate_api_cost(model, input_tokens, output_tokens, cached_input_tokens=0):
    rates = get_model_pricing(model)
    cached = max(0, min(int(input_tokens), int(cached_input_tokens or 0)))
    uncached = max(0, int(input_tokens) - cached)
    output = max(0, int(output_tokens))
    return (uncached*rates["input"] + cached*rates["cached_input"] + output*rates["output"]) / 1_000_000
DB_PATH = Path(os.getenv("DB_PATH", "paper_trading.sqlite3"))
BASE_URL = BYBIT_BASE_URL + "/v5/market/kline"

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")

client = OpenAI() if AI_ENABLED and OpenAI is not None else None  # No client/API setup in LOCAL or disabled-AI mode.
db_connection = None

def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=30000")
    con.execute("""CREATE TABLE IF NOT EXISTS state (
        symbol TEXT PRIMARY KEY, cash REAL NOT NULL, qty REAL NOT NULL,
        entry REAL, stop REAL, target REAL, last_candle INTEGER
    )""")
    # Backward-compatible columns for existing V5.6 databases.
    cols = {r[1] for r in con.execute("PRAGMA table_info(state)")}
    for name, decl in [("margin", "REAL DEFAULT 0"), ("leverage", "REAL DEFAULT 1"),
                       ("entry_fee", "REAL DEFAULT 0"), ("direction", "TEXT DEFAULT 'LONG'"), ("initial_stop", "REAL"),
                       ("tp_activated", "INTEGER DEFAULT 0"), ("entry_ts", "TEXT"),
                       ("entry_build_version", "TEXT"), ("entry_confidence", "REAL"),
                       ("entry_gate_reason", "TEXT"), ("entry_rationale", "TEXT"),
                       ("entry_analysis_json", "TEXT"), ("mfe_r", "REAL DEFAULT 0"),
                       ("mae_r", "REAL DEFAULT 0"), ("mfe_pct", "REAL DEFAULT 0"),
                       ("mae_pct", "REAL DEFAULT 0"), ("entry_quality_score", "REAL"),
                       ("entry_quality_json", "TEXT"), ("entry_regime", "TEXT"),
                       ("entry_rsi", "REAL"), ("portfolio_risk_pct_at_entry", "REAL"),
                       ("exit_policy", "TEXT DEFAULT 'LEGACY'"), ("exit_peak_price", "REAL"),
                       ("exit_trough_price", "REAL"), ("exit_be_triggered", "INTEGER DEFAULT 0"),
                       ("exit_trailing_active", "INTEGER DEFAULT 0"), ("exit_last_candle_open_ms", "INTEGER"),
                       ("strategy_source", "TEXT NOT NULL DEFAULT 'MAIN'"),
                       ("strategy_timeframe", "TEXT"),
                       ("management_mode", "TEXT NOT NULL DEFAULT 'LEGACY'"),
                       ("initial_qty", "REAL"), ("initial_margin", "REAL"),
                       ("partial_qty", "REAL NOT NULL DEFAULT 0"),
                       ("partial_net_pnl_usdt", "REAL NOT NULL DEFAULT 0"),
                       ("partial_entry_fee", "REAL NOT NULL DEFAULT 0"),
                       ("partial_exit_fee", "REAL NOT NULL DEFAULT 0"),
                       ("partial_exit_price", "REAL"), ("partial_exit_ts", "TEXT"),
                       ("strategy_atr", "REAL")]:
        if name not in cols:
            con.execute(f"ALTER TABLE state ADD COLUMN {name} {decl}")
    con.execute("UPDATE state SET initial_stop=stop WHERE qty>0 AND initial_stop IS NULL")
    # Existing positions are never silently migrated to the new exit rules.
    con.execute("UPDATE state SET exit_policy='LEGACY' WHERE qty>0 AND (exit_policy IS NULL OR exit_policy='')")
    con.execute("UPDATE state SET mfe_r=COALESCE(mfe_r,0),mae_r=COALESCE(mae_r,0),mfe_pct=COALESCE(mfe_pct,0),mae_pct=COALESCE(mae_pct,0)")
    con.execute("""CREATE TABLE IF NOT EXISTS portfolio (
        id INTEGER PRIMARY KEY CHECK(id=1), cash REAL NOT NULL,
        starting_capital REAL NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS decisions (
        ts TEXT, symbol TEXT, action TEXT, confidence REAL, reason TEXT,
        price REAL, stop REAL, target REAL, equity REAL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, entry_ts TEXT,
        exit_ts TEXT, entry REAL, exit REAL, qty REAL, pnl REAL, reason TEXT, direction TEXT DEFAULT 'LONG',
        entry_stop REAL, initial_stop REAL, target REAL, margin REAL, leverage REAL,
        entry_fee REAL, exit_fee REAL, tp_activated INTEGER DEFAULT 0, liquidation_price REAL,
        entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
        entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL DEFAULT 0, mae_r REAL DEFAULT 0,
        mfe_pct REAL DEFAULT 0, mae_pct REAL DEFAULT 0, entry_quality_score REAL,
        entry_quality_json TEXT, entry_regime TEXT, entry_rsi REAL, portfolio_risk_pct_at_entry REAL,
        exit_policy TEXT DEFAULT 'LEGACY', exit_peak_price REAL, exit_trough_price REAL,
        exit_be_triggered INTEGER DEFAULT 0, exit_trailing_active INTEGER DEFAULT 0, exit_last_candle_open_ms INTEGER,
        strategy_source TEXT NOT NULL DEFAULT 'MAIN', strategy_timeframe TEXT, management_mode TEXT,
        initial_qty REAL, initial_margin REAL, partial_qty REAL NOT NULL DEFAULT 0,
        partial_net_pnl_usdt REAL NOT NULL DEFAULT 0, partial_entry_fee REAL NOT NULL DEFAULT 0,
        partial_exit_fee REAL NOT NULL DEFAULT 0, partial_exit_price REAL, partial_exit_ts TEXT
    )""")
    # V5.8.58: persistent 30-minute re-entry cooldown after every closed trade.
    con.execute("""CREATE TABLE IF NOT EXISTS entry_cooldowns (
        symbol TEXT PRIMARY KEY, closed_at TEXT NOT NULL, cooldown_until TEXT NOT NULL,
        close_reason TEXT, pnl REAL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS market_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, symbol TEXT, price REAL,
        ema20 REAL, ema50 REAL, ema200 REAL, rsi REAL, adx REAL, macd_hist REAL,
        atr REAL, volume_ratio REAL, support_20 REAL, resistance_20 REAL,
        action TEXT, confidence REAL, gate_passed INTEGER, gate_reason TEXT,
        position_direction TEXT, rationale TEXT
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS market_candles (
        symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, open REAL, high REAL, low REAL,
        close REAL, volume REAL, PRIMARY KEY(symbol,candle_ts)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS hull_signal_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        strategy_key TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        symbol TEXT NOT NULL,
        candle_ts TEXT NOT NULL,
        direction TEXT,
        passed INTEGER NOT NULL,
        status TEXT NOT NULL,
        reason TEXT NOT NULL,
        signal_close REAL NOT NULL,
        entry_price REAL,
        atr REAL,
        created_at TEXT NOT NULL,
        UNIQUE(strategy_key,symbol,candle_ts)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS hull_live_indicators (
        strategy_key TEXT NOT NULL, symbol TEXT NOT NULL, timeframe TEXT NOT NULL,
        candle_ts TEXT NOT NULL, hull_direction TEXT, hull REAL, alpha_trend REAL,
        label TEXT, label_ts TEXT, confirmed TEXT, confirmed_ts TEXT,
        PRIMARY KEY(symbol,timeframe)
    )""")
    live_cols = {r[1] for r in con.execute("PRAGMA table_info(hull_live_indicators)")}
    for name, kind in (("st_direction", "TEXT"), ("st_value", "REAL"),
                       ("st_label", "TEXT"), ("st_label_ts", "TEXT")):
        if name not in live_cols:
            con.execute(f"ALTER TABLE hull_live_indicators ADD COLUMN {name} {kind}")
    con.execute("""CREATE TABLE IF NOT EXISTS hull_market_candles (
        strategy_key TEXT NOT NULL,
        symbol TEXT NOT NULL,
        candle_ts TEXT NOT NULL,
        open REAL NOT NULL,
        high REAL NOT NULL,
        low REAL NOT NULL,
        close REAL NOT NULL,
        atr REAL,
        PRIMARY KEY(strategy_key,symbol,candle_ts)
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS hull_position_migrations (
        forward_position_id INTEGER PRIMARY KEY,
        strategy_key TEXT NOT NULL,
        symbol TEXT NOT NULL,
        main_entry_ts TEXT NOT NULL,
        migrated_at TEXT NOT NULL,
        source_snapshot_json TEXT NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS hull_position_reopenings (
        closed_trade_id INTEGER PRIMARY KEY,
        strategy_key TEXT NOT NULL,
        symbol TEXT NOT NULL,
        reopened_at TEXT NOT NULL,
        reversed_cash REAL NOT NULL,
        source_snapshot_json TEXT NOT NULL
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_market_candles_ts ON market_candles(candle_ts)")
    # Additive diagnostics only: save closed 1h/4h/1d bars and the exact MTF
    # indicator view used for each 15m evaluation. No trading logic is changed.
    mtf_snapshot_store.ensure_schema(con)
    con.execute("""CREATE TABLE IF NOT EXISTS trade_ohlc_bars (
        symbol TEXT NOT NULL, candle_ts TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL,
        PRIMARY KEY(symbol,candle_ts)
    )""")
    con.execute("CREATE INDEX IF NOT EXISTS idx_trade_ohlc_ts ON trade_ohlc_bars(symbol,candle_ts)")
    con.execute("""CREATE TABLE IF NOT EXISTS agent_reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, symbol TEXT NOT NULL,
        direction TEXT NOT NULL, agent_name TEXT NOT NULL, status TEXT, score REAL, detail_json TEXT
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_usage (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, model TEXT,
        input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL,
        cached_input_tokens INTEGER DEFAULT 0, reasoning_tokens INTEGER DEFAULT 0
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS api_budget_reservations (
        id TEXT PRIMARY KEY, ts TEXT NOT NULL, day_utc TEXT NOT NULL, reserved_usd REAL NOT NULL
    )""")
    con.execute("""CREATE TABLE IF NOT EXISTS manual_close_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        symbol TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING',
        result TEXT
    )""")
    # V5.8.71: persist Bybit isolated liquidation-risk snapshots and closed-trade LIQ history.
    con.execute("""CREATE TABLE IF NOT EXISTS position_risk (
        symbol TEXT PRIMARY KEY,
        updated_at TEXT NOT NULL,
        mark_price REAL,
        liquidation_price REAL,
        mmr REAL,
        mm_deduction REAL,
        risk_limit_value REAL,
        risk_lower_limit REAL,
        risk_tier_id INTEGER,
        max_leverage REAL,
        distance_pct REAL,
        status TEXT NOT NULL,
        detail TEXT
    )""")
    usage_cols = {r[1] for r in con.execute("PRAGMA table_info(api_usage)")}
    for name, decl in [("cached_input_tokens", "INTEGER DEFAULT 0"), ("reasoning_tokens", "INTEGER DEFAULT 0")]:
        if name not in usage_cols:
            con.execute(f"ALTER TABLE api_usage ADD COLUMN {name} {decl}")
    # Reprice old records using their recorded token counts. Old cached-token counts are unknown,
    # so they are conservatively treated as uncached.
    for usage_row in con.execute("SELECT id, model, input_tokens, output_tokens FROM api_usage").fetchall():
        try:
            corrected = calculate_api_cost(usage_row["model"], usage_row["input_tokens"] or 0,
                                           usage_row["output_tokens"] or 0, 0)
            con.execute("UPDATE api_usage SET cost_usd=? WHERE id=?", (corrected, usage_row["id"]))
        except RuntimeError:
            logging.warning("No verified pricing for historical model %s; preserving stored cost", usage_row["model"])
    trade_cols = {r[1] for r in con.execute("PRAGMA table_info(trades)")}
    if "direction" not in trade_cols:
        con.execute("ALTER TABLE trades ADD COLUMN direction TEXT DEFAULT 'LONG'")
    for name, decl in [
        ("entry_stop", "REAL"), ("initial_stop", "REAL"), ("target", "REAL"),
        ("margin", "REAL"), ("leverage", "REAL"), ("entry_fee", "REAL"),
        ("exit_fee", "REAL"), ("tp_activated", "INTEGER DEFAULT 0"), ("liquidation_price", "REAL"),
        ("entry_build_version", "TEXT"), ("entry_confidence", "REAL"),
        ("entry_gate_reason", "TEXT"), ("entry_rationale", "TEXT"),
        ("entry_analysis_json", "TEXT"), ("mfe_r", "REAL"), ("mae_r", "REAL"),
        ("mfe_pct", "REAL"), ("mae_pct", "REAL"), ("entry_quality_score", "REAL"),
        ("entry_quality_json", "TEXT"), ("entry_regime", "TEXT"), ("entry_rsi", "REAL"),
        ("portfolio_risk_pct_at_entry", "REAL"), ("exit_policy", "TEXT"),
        ("exit_stage", "TEXT"), ("exit_be_triggered", "INTEGER"),
        ("exit_trailing_active", "INTEGER"), ("exit_peak_price", "REAL"),
        ("exit_trough_price", "REAL"), ("strategy_source", "TEXT NOT NULL DEFAULT 'MAIN'"),
        ("strategy_timeframe", "TEXT"), ("management_mode", "TEXT"),
        ("initial_qty", "REAL"), ("initial_margin", "REAL"),
        ("partial_qty", "REAL NOT NULL DEFAULT 0"),
        ("partial_net_pnl_usdt", "REAL NOT NULL DEFAULT 0"),
        ("partial_entry_fee", "REAL NOT NULL DEFAULT 0"),
        ("partial_exit_fee", "REAL NOT NULL DEFAULT 0"),
        ("partial_exit_price", "REAL"), ("partial_exit_ts", "TEXT")
    ]:
        if name not in trade_cols:
            con.execute(f"ALTER TABLE trades ADD COLUMN {name} {decl}")
    for s in SYMBOLS:
        con.execute("INSERT OR IGNORE INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee) "
                    "VALUES (?,0,0,NULL,NULL,NULL,NULL,0,1,0)", (s,))
    con.execute("UPDATE state SET initial_qty=qty WHERE qty>0 AND initial_qty IS NULL")
    con.execute("UPDATE state SET initial_margin=margin WHERE qty>0 AND initial_margin IS NULL")
    con.execute("CREATE INDEX IF NOT EXISTS idx_state_strategy_source ON state(strategy_source,qty)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_hull_signal_log_key_symbol_ts ON hull_signal_log(strategy_key,symbol,candle_ts)")
    # Initialize one shared wallet exactly once. Carry forward existing open paper positions
    # at their current notional as 1x margin; discard duplicated per-symbol seed cash.
    if con.execute("SELECT 1 FROM portfolio WHERE id=1").fetchone() is None:
        opened = con.execute("SELECT symbol,qty,entry FROM state WHERE qty>0").fetchall()
        used_margin = 0.0
        for row in opened:
            m = float(row["qty"] or 0) * float(row["entry"] or 0)
            used_margin += m
            con.execute("UPDATE state SET margin=?,leverage=1,entry_fee=? WHERE symbol=?",
                        (m, m*BYBIT_TAKER_FEE_RATE, row["symbol"]))
        wallet_cash = max(0.0, START_BALANCE - used_margin - used_margin*BYBIT_TAKER_FEE_RATE)
        con.execute("INSERT INTO portfolio(id,cash,starting_capital) VALUES(1,?,?)",
                    (wallet_cash, START_BALANCE))
        logging.warning("Shared portfolio initialized: %.2f USDT; migrated open margin %.2f USDT. Per-symbol duplicate balances were not added.",
                        START_BALANCE, used_margin)
    # One-time fee migration for currently open positions from legacy 0.10% to Bybit VIP0 taker 0.055%.
    con.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    # Older signal/stop records valued other positions at entry. Mark their
    # boundary once so the chart can distinguish them without rewriting history.
    con.execute("""INSERT OR IGNORE INTO app_meta(key,value)
                   SELECT 'legacy_equity_last_rowid', COALESCE(MAX(rowid),0) FROM decisions""")
    fee_migrated = con.execute("SELECT value FROM app_meta WHERE key='bybit_vip0_fee_migration_v1'").fetchone()
    if fee_migrated is None:
        wallet = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"])
        open_rows = con.execute("SELECT symbol,qty,entry,entry_fee FROM state WHERE qty>0").fetchall()
        for pos in open_rows:
            old_fee = float(pos["entry_fee"] or 0)
            new_fee = float(pos["qty"] or 0) * float(pos["entry"] or 0) * BYBIT_TAKER_FEE_RATE
            wallet += old_fee - new_fee
            con.execute("UPDATE state SET entry_fee=? WHERE symbol=?", (new_fee, pos["symbol"]))
        con.execute("UPDATE portfolio SET cash=? WHERE id=1", (wallet,))
        con.execute("INSERT INTO app_meta(key,value) VALUES('bybit_vip0_fee_migration_v1','done')")
        logging.warning("Migrated open-position entry fees to Bybit VIP0 taker %.4f%%", BYBIT_TAKER_FEE_RATE*100)
    con.commit()
    return con

def _reserve_bybit_request_slot():
    """Schedule a globally rate-limited request without serializing network I/O.

    Worker threads receive spaced start slots, then perform independent HTTP calls
    concurrently. This keeps Bybit request pacing bounded while avoiding the old
    lock-held-during-network behavior that made the market scan effectively serial.
    """
    global _bybit_next_request_at
    with _bybit_request_lock:
        now = time.monotonic()
        scheduled = max(now, _bybit_next_request_at)
        _bybit_next_request_at = scheduled + BYBIT_MIN_REQUEST_INTERVAL
    delay = scheduled - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def _bybit_get(path, params=None, timeout=20):
    """Rate-limited concurrent public GET with kline cache and retry/backoff."""
    params = params or {}
    is_kline = path.endswith("/kline")
    cache_key = (path, tuple(sorted((str(k), str(v)) for k, v in params.items())))
    now = time.time()
    if is_kline:
        # A cached response may contain a still-forming last bar. Never reuse
        # that response as a completed candle on the other side of a close.
        interval = str((params or {}).get("interval", ""))
        period = int(interval) * 60 if interval.isdecimal() else 86400
        cache_key += (int(now // max(period, 1)),)
        cached = _bybit_kline_cache.get(cache_key)
        if cached and now - cached[0] < BYBIT_KLINE_CACHE_SECONDS:
            return cached[1]
    last_error = None
    for attempt in range(5):
        try:
            _reserve_bybit_request_slot()
            response = requests.get(BYBIT_BASE_URL + path, params=params, timeout=timeout)
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                try:
                    parsed_retry_after = float(retry_after) if retry_after else 0.0
                except (TypeError, ValueError, OverflowError):
                    parsed_retry_after = 0.0
                if not np.isfinite(parsed_retry_after) or parsed_retry_after <= 0:
                    parsed_retry_after = min(30.0, 1.0 * (2 ** attempt))
                delay = min(30.0, max(1.0, parsed_retry_after))
                last_error = RuntimeError("Bybit HTTP 429 rate limit")
                time.sleep(delay)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Bybit returned a non-object JSON payload")
            code = payload.get("retCode")
            if code == 10006:
                last_error = RuntimeError(f"Bybit API error 10006: {payload.get('retMsg')}")
                time.sleep(min(30.0, 1.5 * (2 ** attempt)))
                continue
            if code != 0:
                raise RuntimeError(f"Bybit API error {code}: {payload.get('retMsg')}")
            result = payload.get("result")
            if not isinstance(result, dict):
                raise ValueError("Bybit response is missing an object result")
            if is_kline:
                _bybit_kline_cache[cache_key] = (time.time(), result)
                # Bound memory during long-running scans.
                if len(_bybit_kline_cache) > 5000:
                    cutoff = time.time() - BYBIT_KLINE_CACHE_SECONDS
                    for key in list(_bybit_kline_cache):
                        if _bybit_kline_cache[key][0] < cutoff:
                            _bybit_kline_cache.pop(key, None)
            return result
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 4:
                time.sleep(min(20.0, 0.75 * (2 ** attempt)))
    raise RuntimeError(f"Bybit request failed after retries: {last_error}")


def bybit_crypto_instrument_rejection_reason(item):
    """Delegate to the shared dashboard/PAPER Bybit crypto-only classifier."""
    return bybit_instrument_filter.bybit_crypto_linear_rejection_reason(item)


def is_bybit_crypto_linear_instrument(item):
    """Return True only for active Bybit crypto USDT linear perpetual metadata."""
    return bybit_crypto_instrument_rejection_reason(item) is None


def refresh_bybit_universe(force=False):
    """Discover active Bybit crypto USDT perpetuals and retain size constraints.

    This filter controls NEW ENTRY scanning only. The all-linear ticker cache is
    intentionally unchanged so any already-open position, including a legacy
    non-crypto position, can continue receiving Mark/Last Price updates and be
    managed or closed safely.
    """
    global SYMBOLS, _universe_loaded_at, _instrument_size_rules
    if SYMBOLS and not force and time.time() - _universe_loaded_at < UNIVERSE_REFRESH_SECONDS:
        return SYMBOLS
    cursor = None
    seen_cursors = set()
    discovered_rules = {}
    page_count = 0
    while True:
        page_count += 1
        if page_count > 100:
            raise RuntimeError("Bybit instrument pagination exceeded 100 pages; refusing incomplete universe")
        params = {"category": "linear", "limit": 1000}
        if cursor:
            if cursor in seen_cursors:
                raise RuntimeError("Bybit instrument pagination returned a repeated cursor")
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        result = _bybit_get("/v5/market/instruments-info", params)
        if not isinstance(result, dict) or not isinstance(result.get("list"), list):
            raise RuntimeError("Bybit instruments-info returned an invalid response shape")
        for item in result["list"]:
            symbol = str(item.get("symbol") or "").strip().upper() if isinstance(item, dict) else ""
            rejection = bybit_crypto_instrument_rejection_reason(item)
            if symbol and rejection is None:
                lot = item.get("lotSizeFilter") or {}
                try:
                    rule = {
                        "min_notional": float(lot.get("minNotionalValue")),
                        "min_qty": float(lot.get("minOrderQty")),
                        "qty_step": float(lot.get("qtyStep")),
                        "max_market_qty": float(lot.get("maxMktOrderQty")),
                    }
                    if (not all(np.isfinite(v) for v in rule.values())
                            or rule["min_notional"] <= 0
                            or rule["min_qty"] <= 0
                            or rule["qty_step"] <= 0
                            or rule["max_market_qty"] <= 0):
                        raise ValueError("non-positive/non-finite Bybit lot size")
                except (AttributeError, TypeError, ValueError, OverflowError) as exc:
                    logging.warning("BYBIT NEW-ENTRY UNIVERSE EXCLUDED %s: invalid lot-size metadata (%s)", symbol, exc)
                    continue
                discovered_rules[symbol] = rule
            elif symbol:
                logging.debug("BYBIT NEW-ENTRY UNIVERSE EXCLUDED %s: %s", symbol, rejection)
        next_cursor = result.get("nextPageCursor")
        if not next_cursor:
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors:
            raise RuntimeError("Bybit instrument pagination returned a repeated nextPageCursor")
        cursor = next_cursor

    new_symbols = sorted(discovered_rules)
    if UNIVERSE_MAX_SYMBOLS > 0:
        # Apply a configured cap by current turnover, not arbitrary alphabetical order.
        new_symbols = sorted(
            new_symbols,
            key=lambda sym: (-float(_ticker_turnover.get(sym, 0.0) or 0.0), sym)
        )[:UNIVERSE_MAX_SYMBOLS]
    new_rules = {symbol: discovered_rules[symbol] for symbol in new_symbols}
    if not new_symbols:
        raise RuntimeError("Bybit returned no verified crypto USDT linear perpetuals with valid lot-size metadata")
    # Replace universe + lot rules atomically only after every page is validated.
    SYMBOLS = new_symbols
    _instrument_size_rules = new_rules
    _universe_loaded_at = time.time()
    logging.info("Bybit universe refreshed: %s active crypto USDT perpetual contracts", len(SYMBOLS))
    return SYMBOLS


def configured_scan_universe():
    """Return ALL eligible crypto perpetuals by default; narrow only on explicit request."""
    try:
        cfg = json.loads(_market_selection_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    configured_mode = cfg.get("scan_mode")
    mode = str(configured_mode or "").strip().upper()
    valid_symbols = set(SYMBOLS)
    # The dashboard's explicit ALL setting takes priority over a legacy SYMBOLS env list.
    if mode == "ALL":
        return "ALL", list(SYMBOLS)
    if mode == "SELECTED":
        configured_symbols = cfg.get("symbols", [])
        if not isinstance(configured_symbols, list):
            configured_symbols = []
        selected = list(dict.fromkeys(
            str(x).strip().upper() for x in configured_symbols
            if str(x).strip().upper() in valid_symbols
        ))
        if selected:
            return "SELECTED", selected
        logging.warning("Market scan mode SELECTED has no valid symbols; falling back to ALL active crypto USDT perpetuals")
        return "ALL", list(SYMBOLS)
    if mode == "TOP_LIQUID":
        logging.warning("Legacy TOP_LIQUID scan mode is deprecated; using ALL eligible crypto USDT perpetual markets")
        return "ALL", list(SYMBOLS)
    # Backward compatibility: a non-empty legacy SYMBOLS env var is an explicit
    # whitelist only when the dashboard has not saved an ALL/SELECTED mode yet.
    if REQUESTED_SYMBOLS:
        requested = [x for x in REQUESTED_SYMBOLS if x in valid_symbols]
        if requested:
            if set(requested) == valid_symbols:
                return "ALL", list(SYMBOLS)
            return "SELECTED", requested
    return "ALL", list(SYMBOLS)


def write_scan_progress(mode, total, scanned, batch_size, complete, opened_count, ready_symbols=0):
    """Atomically publish scanner progress for the dashboard; never touches trade state."""
    global _scan_last_completed_at
    now = datetime.now(timezone.utc).isoformat()
    if complete:
        _scan_last_completed_at = now
    payload = {
        "scan_mode": mode,
        "scan_scope": "Visos aktyvios kripto USDT perpetual rinkos" if mode == "ALL" else
                      "Tik pasirinktos aktyvios kripto USDT perpetual rinkos" if mode == "SELECTED" else
                      "Visos aktyvios kripto USDT perpetual rinkos",
        "total_symbols": int(total),
        "scanned_symbols": int(scanned),
        "last_batch_size": int(batch_size),
        "last_batch_ready_symbols": int(ready_symbols),
        "progress_pct": round((int(scanned) / int(total) * 100.0), 1) if total else 100.0,
        "workers": int(ANALYSIS_WORKERS),
        "batch_size": int(SCAN_BATCH_SIZE),
        "pass_number": int(_scan_pass_number),
        "pass_started_at": _scan_pass_started_at,
        "last_cycle_completed_at": _scan_last_completed_at,
        "updated_at": now,
        "cycle_complete": bool(complete),
        "open_positions": int(opened_count),
        "max_open_positions": int(MAX_OPEN_POSITIONS),
        "entry_capacity": "FULL" if int(opened_count) >= int(MAX_OPEN_POSITIONS) else "AVAILABLE",
    }
    try:
        tmp = _scan_progress_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _scan_progress_file)
    except OSError as exc:
        logging.warning("Could not publish market scan progress: %s", exc)


def refresh_ticker_cache(force=False):
    """Fetch Bybit last + mark prices together; liquidation must use Mark Price."""
    global _ticker_cache, _ticker_mark_cache, _ticker_turnover, _ticker_change_24h, _ticker_cache_at
    if _ticker_cache and not force and time.time() - _ticker_cache_at < TICKER_REFRESH_SECONDS:
        return _ticker_cache
    result = _bybit_get("/v5/market/tickers", {"category": "linear"})
    if not isinstance(result, dict) or not isinstance(result.get("list"), list):
        raise RuntimeError("Bybit linear tickers returned an invalid response shape")
    last_cache = {}
    mark_cache = {}
    turnover_cache = {}
    change_cache = {}
    for row in result["list"]:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        try:
            last = float(row.get("lastPrice"))
            turnover = float(row.get("turnover24h") or 0.0)
        except (TypeError, ValueError, OverflowError):
            continue
        if not np.isfinite(last) or last <= 0 or not np.isfinite(turnover) or turnover < 0:
            continue
        last_cache[symbol] = last
        turnover_cache[symbol] = turnover
        try:
            change = float(row.get("price24hPcnt"))
        except (TypeError, ValueError, OverflowError):
            change = float("nan")
        if np.isfinite(change):
            change_cache[symbol] = change * 100.0
        raw_mark = row.get("markPrice")
        if raw_mark not in (None, "", "0"):
            try:
                mark = float(raw_mark)
            except (TypeError, ValueError, OverflowError):
                mark = float("nan")
            if np.isfinite(mark) and mark > 0:
                mark_cache[symbol] = mark
    if not last_cache:
        raise RuntimeError("Bybit linear tickers contained no valid positive Last Prices")
    _ticker_cache = last_cache
    _ticker_mark_cache = mark_cache
    _ticker_turnover = turnover_cache
    _ticker_change_24h = change_cache
    _ticker_cache_at = time.time()
    return _ticker_cache


def _bybit_interval(interval):
    return {"5m":"5", "15m":"15", "1h":"60", "4h":"240", "1d":"D", "1D":"D"}.get(str(interval), str(interval))


def candles(symbol, interval=INTERVAL):
    """Bybit linear perpetual OHLCV; only completed candles are returned."""
    result = _bybit_get("/v5/market/kline", {
        "category":"linear", "symbol":symbol, "interval":_bybit_interval(interval), "limit":300
    })
    raw = result.get("list", [])
    if not raw:
        raise RuntimeError(f"No Bybit candles for {symbol} {interval}")
    df = pd.DataFrame(raw, columns=["open_time","open","high","low","close","volume","turnover"])
    for col in ["open_time","open","high","low","close","volume","turnover"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna().sort_values("open_time").reset_index(drop=True)
    interval_ms = {"5m":300000,"15m":900000,"1h":3600000,"4h":14400000,"1d":86400000,"1D":86400000}.get(str(interval),900000)
    df["close_time"] = df["open_time"] + interval_ms - 1
    df = df[df.close_time < int(time.time()*1000)].copy()
    return df.reset_index(drop=True)


def live_price(symbol):
    prices = refresh_ticker_cache()
    if symbol not in prices:
        refresh_ticker_cache(force=True)
    if symbol not in _ticker_cache:
        raise RuntimeError(f"No Bybit ticker price for {symbol}")
    return float(_ticker_cache[symbol])

def live_mark_price(symbol):
    """Return Bybit Mark Price. Never fall back to Last Price for liquidation checks."""
    refresh_ticker_cache()
    value = _ticker_mark_cache.get(symbol)
    if value is None or value <= 0:
        refresh_ticker_cache(force=True)
        value = _ticker_mark_cache.get(symbol)
    if value is None or value <= 0:
        raise RuntimeError(f"Bybit Mark Price unavailable for {symbol}")
    return float(value)


def get_risk_limit_tiers(symbol, force=False):
    """Fetch the public Bybit linear risk-limit tiers for one symbol and cache them."""
    now = time.time()
    cached = _risk_limit_cache.get(symbol)
    if cached and not force and now - cached[0] < RISK_LIMIT_CACHE_SECONDS:
        return cached[1]
    cursor = None
    seen_cursors = set()
    raw_rows = []
    for page in range(20):
        params = {"category": "linear", "symbol": symbol}
        if cursor:
            if cursor in seen_cursors:
                raise RuntimeError(f"Bybit risk-limit returned a repeated cursor for {symbol}")
            seen_cursors.add(cursor)
            params["cursor"] = cursor
        result = _bybit_get("/v5/market/risk-limit", params)
        if not isinstance(result, dict) or not isinstance(result.get("list"), list):
            raise RuntimeError(f"Bybit risk-limit returned an invalid response shape for {symbol}")
        raw_rows.extend(result["list"])
        next_cursor = result.get("nextPageCursor")
        if not next_cursor:
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors:
            raise RuntimeError(f"Bybit risk-limit returned a repeated nextPageCursor for {symbol}")
        cursor = next_cursor
    else:
        raise RuntimeError(f"Bybit risk-limit pagination exceeded 20 pages for {symbol}")
    tiers = []
    for item in raw_rows:
        if not isinstance(item, dict):
            raise RuntimeError(f"Invalid Bybit risk-limit row for {symbol}: expected object")
        if str(item.get("symbol") or symbol).upper() != symbol.upper():
            continue
        try:
            # Bybit's risk-limit endpoint expresses maintenanceMargin in percent (e.g. 0.5 = 0.5%).
            raw_mmr = float(item["maintenanceMargin"])
            mmr = raw_mmr / 100.0
            tier = {
                "id": int(item["id"]),
                "risk_limit_value": float(item["riskLimitValue"]),
                "mmr": mmr,
                "mm_deduction": float(item.get("mmDeduction") or 0.0),
                "max_leverage": float(item["maxLeverage"]),
            }
            if (tier["id"] <= 0 or not np.isfinite(tier["risk_limit_value"])
                    or tier["risk_limit_value"] <= 0
                    or not np.isfinite(mmr) or not (0 < mmr < 1)
                    or not np.isfinite(tier["mm_deduction"]) or tier["mm_deduction"] < 0
                    or not np.isfinite(tier["max_leverage"]) or tier["max_leverage"] <= 0):
                raise ValueError("Invalid/missing Bybit risk-tier parameters")
            tiers.append(tier)
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"Invalid Bybit risk-limit data for {symbol}: {exc}") from exc
    tiers.sort(key=lambda x: x["risk_limit_value"])
    if not tiers:
        raise RuntimeError(f"Bybit returned no linear risk-limit tiers for {symbol}")
    _risk_limit_cache[symbol] = (now, tiers)
    return tiers


def _tier_for_value(tiers, position_value):
    lower = 0.0
    for tier in tiers:
        upper = float(tier["risk_limit_value"])
        if position_value <= upper + max(1e-8, upper * 1e-10):
            return tier, lower
        lower = upper
    raise RuntimeError(f"Position value {position_value:.8f} exceeds highest Bybit risk limit tier")


def calculate_isolated_liquidation(symbol, direction, entry, qty, leverage, margin, mark_price):
    """Bybit USDT-linear isolated liquidation estimate using live Mark Price + risk tier.

    Bybit's current margin logic selects the risk tier dynamically from current
    Mark-Price position value. This estimate uses that tier and is refreshed as
    Mark Price changes. It is not a private account liquidation price.
    """
    direction = str(direction or "").strip().upper()
    entry, qty, leverage, margin, mark_price = map(float, (entry, qty, leverage, margin, mark_price))
    if (direction not in ("LONG", "SHORT")
            or not all(np.isfinite(v) for v in (entry, qty, leverage, margin, mark_price))
            or min(entry, qty, leverage, margin, mark_price) <= 0):
        raise ValueError("Invalid/non-finite position inputs for liquidation calculation")
    tiers = get_risk_limit_tiers(symbol)
    current_tier, current_lower = _tier_for_value(tiers, qty * mark_price)
    initial_margin = entry * qty / leverage
    extra_margin = margin - initial_margin
    tolerance = max(0.01, initial_margin * 1e-4)
    if extra_margin < -tolerance:
        raise RuntimeError(
            f"Stored margin ({margin:.6f}) is below entry notional/leverage ({initial_margin:.6f}); position state inconsistent"
        )
    extra_margin = max(0.0, extra_margin)
    fee = BYBIT_TAKER_FEE_RATE

    def candidate_for(tier):
        mmr = float(tier["mmr"])
        deduction = float(tier["mm_deduction"])
        if direction == "LONG":
            numerator = entry * qty - (entry * qty / leverage) - (extra_margin / (1.0 - fee)) - deduction
            denominator = qty * (1.0 - mmr)
        else:
            numerator = entry * qty + (entry * qty / leverage) + (extra_margin / (1.0 + fee)) + deduction
            denominator = qty * (1.0 + mmr)
        if denominator <= 0:
            raise RuntimeError("Invalid liquidation denominator")
        result = numerator / denominator
        if not (result > 0 and result < float("inf")):
            raise RuntimeError("Invalid calculated liquidation price")
        return result

    # Bybit's current margin logic selects the risk tier dynamically from the
    # current Mark-Price position value (qty * Mark Price), not from a guessed
    # notional at the hypothetical liquidation price. Re-evaluating this on
    # each mark-price update lets the tier change naturally as Mark Price moves.
    chosen_tier, chosen_lower = current_tier, current_lower
    tier_match = True
    liq_price = candidate_for(chosen_tier)

    if direction == "LONG":
        distance_pct = (mark_price - liq_price) / mark_price * 100.0
        stop_buffer_ok = True  # evaluated by caller where stop is available
        liquidating = mark_price <= liq_price
    else:
        distance_pct = (liq_price - mark_price) / mark_price * 100.0
        stop_buffer_ok = True
        liquidating = mark_price >= liq_price

    max_lev = float(chosen_tier.get("max_leverage") or 0)
    if not tier_match:
        status = "TIER_ESTIMATE"
        detail = "Liquidation tier boundary could not be matched exactly; current Mark Price tier used."
    elif liquidating:
        status = "LIQUIDATING"
        detail = "Mark Price has reached/passed the calculated liquidation threshold."
    elif max_lev and leverage > max_lev + 1e-8:
        status = "LEVERAGE_EXCEEDS_TIER_MAX"
        detail = f"Position leverage {leverage:g}x exceeds selected Bybit tier maximum {max_lev:g}x."
    elif distance_pct <= 1.0:
        status = "CRITICAL"
        detail = "Mark Price is within 1% of estimated liquidation price (internal PAPER warning band)."
    elif distance_pct <= 3.0:
        status = "HIGH"
        detail = "Mark Price is within 3% of estimated liquidation price (internal PAPER warning band)."
    elif distance_pct <= 7.0:
        status = "WATCH"
        detail = "Mark Price is within 7% of estimated liquidation price (internal PAPER warning band)."
    else:
        status = "SAFE"
        detail = "Liquidation distance is above the internal PAPER warning bands."

    return {
        "mark_price": mark_price,
        "liquidation_price": liq_price,
        "mmr": float(chosen_tier["mmr"]),
        "mm_deduction": float(chosen_tier["mm_deduction"]),
        "risk_limit_value": float(chosen_tier["risk_limit_value"]),
        "risk_lower_limit": float(chosen_lower),
        "risk_tier_id": int(chosen_tier["id"]),
        "max_leverage": max_lev,
        "distance_pct": distance_pct,
        "status": status,
        "detail": detail,
        "tier_match": tier_match,
        "liquidating": liquidating,
    }


def update_position_risk(con, symbol, risk_info=None, error=None, commit=True):
    """Persist last risk snapshot; missing live data is explicit, never replaced with a guessed MMR."""
    if risk_info is None:
        con.execute("""INSERT INTO position_risk
            (symbol,updated_at,mark_price,liquidation_price,mmr,mm_deduction,risk_limit_value,
             risk_lower_limit,risk_tier_id,max_leverage,distance_pct,status,detail)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(symbol) DO UPDATE SET updated_at=excluded.updated_at,mark_price=excluded.mark_price,
             liquidation_price=NULL,mmr=NULL,mm_deduction=NULL,risk_limit_value=NULL,risk_lower_limit=NULL,
             risk_tier_id=NULL,max_leverage=NULL,distance_pct=NULL,status=excluded.status,detail=excluded.detail""",
            (symbol, datetime.now(timezone.utc).isoformat(), None, None, None, None, None, None, None, None, None,
             "DATA_UNAVAILABLE", str(error or "Bybit liquidation inputs unavailable")[:400]))
    else:
        con.execute("""INSERT INTO position_risk
            (symbol,updated_at,mark_price,liquidation_price,mmr,mm_deduction,risk_limit_value,
             risk_lower_limit,risk_tier_id,max_leverage,distance_pct,status,detail)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(symbol) DO UPDATE SET updated_at=excluded.updated_at,mark_price=excluded.mark_price,
             liquidation_price=excluded.liquidation_price,mmr=excluded.mmr,mm_deduction=excluded.mm_deduction,
             risk_limit_value=excluded.risk_limit_value,risk_lower_limit=excluded.risk_lower_limit,
             risk_tier_id=excluded.risk_tier_id,max_leverage=excluded.max_leverage,distance_pct=excluded.distance_pct,
             status=excluded.status,detail=excluded.detail""",
            (symbol, datetime.now(timezone.utc).isoformat(), risk_info["mark_price"], risk_info["liquidation_price"],
             risk_info["mmr"], risk_info["mm_deduction"], risk_info["risk_limit_value"],
             risk_info["risk_lower_limit"], risk_info["risk_tier_id"], risk_info["max_leverage"],
             risk_info["distance_pct"], risk_info["status"], risk_info["detail"][:400]))
    if commit:
        con.commit()


def liquidation_stop_is_safe(direction, stop_price, liquidation_price, entry_price):
    """Require the protective stop to sit at least the configured buffer before liquidation."""
    direction = str(direction or "").strip().upper()
    try:
        stop_price, liquidation_price, entry_price = map(float, (stop_price, liquidation_price, entry_price))
    except (TypeError, ValueError, OverflowError):
        return False
    if (direction not in {"LONG", "SHORT"}
            or not all(np.isfinite(v) and v > 0 for v in (stop_price, liquidation_price, entry_price))
            or not np.isfinite(LIQUIDATION_STOP_BUFFER_PCT)
            or LIQUIDATION_STOP_BUFFER_PCT < 0):
        return False
    buffer = entry_price * LIQUIDATION_STOP_BUFFER_PCT / 100.0
    if direction == "LONG":
        return stop_price > liquidation_price + buffer
    if direction == "SHORT":
        return stop_price < liquidation_price - buffer
    return False



def features(df):
    """Backward-compatible wrapper around the shared indicator implementation."""
    return shared_indicators.compute_features(df)


def _require_latest_closed_feature(raw, frame, symbol, interval):
    """Reject a feature frame that silently fell behind its latest closed bar."""
    if raw is None or raw.empty or frame is None or frame.empty:
        raise RuntimeError(f"{symbol} {interval} has no feature-ready closed candle")
    try:
        expected = int(raw.iloc[-1].open_time)
        actual = int(frame.iloc[-1].open_time)
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise RuntimeError(f"{symbol} {interval} candle timestamp unavailable: {exc}") from exc
    if actual != expected:
        raise RuntimeError(
            f"{symbol} {interval} features are stale: latest closed open_time={expected}, "
            f"latest feature open_time={actual}"
        )


def higher_timeframe_context(symbol, reference_close_time, capture=None):
    """Use closed 1h/4h/1d context; optional capture stores data for later audit.

    The `capture` side-channel is deliberately separate from `context`, so the
    strategy and AI prompt receive exactly the same fields as before this patch.
    """
    context = {}
    for tf in ("1h", "4h", "1d"):
        captured = {"status": "UNAVAILABLE", "raw_rows": [], "latest_features": {}}
        try:
            raw = candles(symbol, tf)
            raw = raw[raw.close_time.astype("int64") <= int(reference_close_time)].copy()
            if capture is not None:
                captured["raw_candle_count"] = int(len(raw))
                raw_columns = [c for c in ("open_time", "close_time", "open", "high", "low", "close", "volume", "turnover") if c in raw.columns]
                captured["raw_rows"] = [
                    {str(k): mtf_snapshot_store.json_safe(v) for k, v in rec.items()}
                    for rec in raw[raw_columns].to_dict(orient="records")
                ]
                captured["status"] = "RAW_ONLY"
            feat = features(raw)
            if len(feat) < 5:
                raise RuntimeError(f"only {len(feat)} feature-ready completed candles (raw={len(raw)})")
            _require_latest_closed_feature(raw, feat, symbol, tf)
            row = feat.iloc[-1]
            numeric_fields = ("open", "high", "low", "close", "ema20", "ema50", "ema200",
                              "rsi", "adx", "macd_hist", "atr", "support_20", "resistance_20")
            context[tf] = {}
            for field in numeric_fields:
                try:
                    value = float(row[field])
                    context[tf][field] = round(value, 8) if np.isfinite(value) else None
                except (KeyError, TypeError, ValueError):
                    context[tf][field] = None
            try:
                volume = float(row["volume"])
                volume_average = float(row["vol_sma20"])
                context[tf]["volume_ratio"] = round(volume / max(volume_average, 1e-12), 4) if np.isfinite(volume) and np.isfinite(volume_average) else None
            except (KeyError, TypeError, ValueError):
                context[tf]["volume_ratio"] = None
            context[tf]["trend"] = (
                "BULLISH" if row.close > row.ema50 and row.ema20 > row.ema50 and row.macd_hist > 0
                else "BEARISH" if row.close < row.ema50 and row.ema20 < row.ema50 and row.macd_hist < 0
                else "MIXED"
            )
            if capture is not None:
                captured["status"] = "OK"
                captured["feature_candle_count"] = int(len(feat))
                captured["latest_features"] = {
                    str(k): mtf_snapshot_store.json_safe(v) for k, v in row.to_dict().items()
                }
                captured["error_reason"] = None
                capture[tf] = captured
        except Exception as exc:
            if capture is not None:
                captured["status"] = "INSUFFICIENT_HISTORY" if captured.get("raw_rows") else "UNAVAILABLE"
                captured["error_reason"] = str(exc)[:300]
                capture[tf] = captured
            if tf == "1h":
                raise RuntimeError(f"required 1h confirmation unavailable: {exc}")
            context[tf] = {"trend": "UNAVAILABLE", "reason": str(exc)[:120]}
    return context


def prepare_symbol_market_data(symbol):
    """Fetch and calculate one symbol's closed-candle packet for parallel scanning."""
    try:
        raw = candles(symbol)
        frame = features(raw)
        if len(frame) < 10:
            return {"ok": False, "symbol": symbol, "error": f"only {len(frame)} completed 15m candles"}
        _require_latest_closed_feature(raw, frame, symbol, "15m")
        reference_close_time = int(raw.iloc[-1].close_time)
        mtf = None
        mtf_error = None
        mtf_capture = {}
        try:
            mtf = higher_timeframe_context(symbol, reference_close_time, capture=mtf_capture)
        except Exception as exc:
            mtf_error = str(exc)[:240]
        last = frame.iloc[-1]
        candle_ts = datetime.fromtimestamp(reference_close_time / 1000.0, tz=timezone.utc).isoformat()
        lens_ohlc = {"open": float(last.open), "high": float(last.high),
                     "low": float(last.low), "close": float(last.close)}
        lens_features = {
            "ema20": float(last.ema20), "ema50": float(last.ema50),
            "rsi": float(last.rsi), "adx": float(last.adx),
            "macd_hist": float(last.macd_hist), "atr": float(last.atr),
            "volume": float(last.volume), "vwap": float(last.vwap),
            "bb_upper": float(last.bb_upper), "bb_lower": float(last.bb_lower),
            "volume_ratio": float(last.volume) / max(float(last.vol_sma20), 1e-12),
            "support_20": float(last.support_20), "resistance_20": float(last.resistance_20),
            "recent_bars": [
                {
                    key: float(bar[key]) if pd.notna(bar[key]) and np.isfinite(float(bar[key])) else None
                    for key in ("open", "high", "low", "close", "volume", "atr", "vwap",
                                "bb_upper", "bb_lower", "ema20")
                }
                for _, bar in frame.tail(80).iterrows()
            ],
        }
        # Compare 24h performance with the currently verified crypto universe.
        changes = [
            _ticker_change_24h[peer]
            for peer in (SYMBOLS or list(_ticker_change_24h))
            if peer in _ticker_change_24h
        ]
        own_change = _ticker_change_24h.get(symbol)
        if own_change is not None and changes:
            lens_features["relative_strength_24h"] = own_change - float(np.median(changes))
        try:
            lens_features["oi_change_pct"] = _fetch_lens_open_interest_change(symbol, reference_close_time)
        except Exception as oi_error:
            logging.warning("%s Open Interest LENS data unavailable: %s", symbol, oi_error)
        try:
            cvd_divergence = _fetch_lens_cvd_divergence(symbol, reference_close_time)
            lens_features["cvd_divergence"] = cvd_divergence
        except Exception as cvd_error:
            logging.warning("%s CVD LENS data unavailable: %s", symbol, cvd_error)
        # BTC returns are aligned by closed 15m candle timestamps; no future bar is used.
        try:
            btc_raw = raw if symbol == "BTCUSDT" else candles("BTCUSDT")
            asset_closed = raw[raw.close_time.astype("int64") <= reference_close_time]
            btc_closed = btc_raw[btc_raw.close_time.astype("int64") <= reference_close_time]
            paired = asset_closed[["open_time", "close"]].merge(
                btc_closed[["open_time", "close"]], on="open_time", suffixes=("_asset", "_btc")
            ).sort_values("open_time").tail(21)
            paired_returns = paired[["close_asset", "close_btc"]].pct_change().dropna()
            if len(paired_returns) >= 10:
                corr = float(paired_returns["close_asset"].corr(paired_returns["close_btc"]))
                btc_change = float(paired["close_btc"].iloc[-1] / paired["close_btc"].iloc[0] - 1.0)
                if np.isfinite(corr) and np.isfinite(btc_change):
                    lens_features["btc_correlation_20"] = corr
                    lens_features["btc_return_20"] = btc_change
        except Exception as btc_error:
            logging.warning("%s BTC-correlation LENS data unavailable: %s", symbol, btc_error)
        try:
            lens_reviews = strategy_forward.preview_signal_lenses(
                symbol, candle_ts, lens_ohlc, lens_features, mtf or {}
            )
        except Exception as lens_error:
            # Keep scanning/recording the market, but fresh entries fail closed
            # because an unavailable confirmation packet cannot authorize a trade.
            logging.warning("%s parallel signal-confirmation preview unavailable; entries will be blocked: %s", symbol, lens_error)
            lens_reviews = []
            lens_error_text = str(lens_error)[:200]
        else:
            lens_error_text = None
        return {
            "ok": True, "symbol": symbol, "raw": raw, "frame": frame,
            "candle_id": int(raw.iloc[-1].open_time), "mtf": mtf,
            "mtf_error": mtf_error, "mtf_capture": mtf_capture,
            "lens_features": lens_features,
            "lens_reviews": lens_reviews,
            "lens_error": lens_error_text,
        }
    except Exception as exc:
        return {"ok": False, "symbol": symbol, "error": str(exc)[:300]}


def _hull_alpha_15m_trend(frame):
    if frame.empty:
        return "UNKNOWN"
    row = frame.iloc[-1]
    if row.close > row.ema50 and row.ema20 > row.ema50 and row.macd_hist > 0:
        return "BULLISH"
    if row.close < row.ema50 and row.ema20 < row.ema50 and row.macd_hist < 0:
        return "BEARISH"
    return "MIXED"


def _hull_alpha_feature_row(raw5, close_time, feature_rows):
    """Resolve features for backlog bars outside the warmed feature frame."""
    last5 = feature_rows.get(close_time)
    if last5 is not None:
        return last5
    prefix = raw5[raw5.close_time.astype("int64") <= close_time]
    if prefix.empty:
        return None
    prefix_features = features(prefix)
    prefix_rows = {
        int(row.close_time): row
        for row in prefix_features.itertuples(index=False)
    }
    return prefix_rows.get(close_time)


def _hull_scan_symbols(candidate_symbols, symbol_limit, open_symbols):
    """Prioritize open HULL positions, then scan capped or full markets by turnover."""
    limit = int(symbol_limit)
    universe = SYMBOLS if limit == 0 else (candidate_symbols or SYMBOLS)
    ranked = sorted(
        {str(symbol).strip().upper() for symbol in universe if str(symbol).strip()},
        key=lambda symbol: (-float(_ticker_turnover.get(symbol, 0.0) or 0.0), symbol),
    )
    if limit > 0:
        ranked = ranked[:limit]
    return list(dict.fromkeys(
        [str(symbol).strip().upper() for symbol in open_symbols if str(symbol).strip()]
        + ranked
    ))


def _fill_missing_supertrend(con, symbol, timeframe, stamp, bars, cfg):
    """Enrich an existing live row only. Never replay a trading decision."""
    st = hull_alpha_strategy.supertrend_snapshot(bars, cfg)
    con.execute("""UPDATE hull_live_indicators SET st_direction=:st_direction,
                   st_value=:st_value, st_label=:st_label, st_label_ts=:st_label_ts
                   WHERE symbol=:symbol AND timeframe=:tf AND candle_ts=:stamp
                   AND st_direction IS NULL""", dict(st, symbol=symbol, tf=timeframe, stamp=stamp))


def _warm_supertrend_15m(con):
    """Use a full contiguous local window on upgrade, without extra Bybit requests."""
    missing = con.execute("""SELECT strategy_key,symbol,candle_ts FROM hull_live_indicators
                             WHERE timeframe='15m' AND st_direction IS NULL""").fetchall()
    if not missing:
        return
    cfg = strategy_forward.load_config()
    for key, symbol, stamp in missing:
        rows = {r[0]: tuple(r)[1:] for r in con.execute(
            """SELECT candle_ts,open,high,low,close FROM market_candles WHERE symbol=?
               AND candle_ts<=? ORDER BY candle_ts DESC LIMIT 299""", (symbol, stamp))}
        for r in con.execute(
            """SELECT candle_ts,open,high,low,close FROM hull_market_candles WHERE strategy_key=?
               AND symbol=? AND candle_ts<=? ORDER BY candle_ts DESC LIMIT 299""", (key, symbol, stamp)):
            rows[r[0]] = tuple(r)[1:]
        times = sorted(rows)[-299:]
        if len(times) != 299 or times[-1] != stamp:
            continue
        ms = [round(datetime.fromisoformat(t).timestamp() * 1000) for t in times]
        if any(b - a != 900000 for a, b in zip(ms, ms[1:])):
            continue
        bars = pd.DataFrame([rows[t] for t in times], columns=["open", "high", "low", "close"])
        if not np.isfinite(bars.to_numpy(dtype=float)).all():
            continue
        bars["close_time"] = ms
        _fill_missing_supertrend(con, symbol, "15m", stamp, bars, cfg)
    con.commit()


def _hull_scan_parallel(symbols, timeframe, cfg, latest, missing_st=()):
    """Fetch and analyse each market in one worker. Only PAPER execution is serialized."""
    analyse = {"5m": _hull_scan_5m_symbol, "15m": _hull_scan_15m_symbol}[timeframe]
    symbols = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not symbols:
        return 0

    def scan(symbol):
        bars = candles(symbol, timeframe)
        stamp = latest.get(symbol)
        if symbol in missing_st and stamp and not bars.empty and int(bars.iloc[-1].close_time) == round(datetime.fromisoformat(stamp).timestamp() * 1000):
            con = _main_paper_connection()
            try:
                _fill_missing_supertrend(con, symbol, timeframe, stamp, bars, cfg)
                con.commit()
            finally:
                con.close()
            return
        analyse(symbol, bars, cfg, stamp)

    # Submit open positions first. A slow fetch or MTF check only occupies its
    # own worker. Futures retain no candle frames once analysis has finished.
    with ThreadPoolExecutor(
        max_workers=min(ANALYSIS_WORKERS, len(symbols)),
        thread_name_prefix=f"hull-{timeframe}",
    ) as pool:
        futures = {pool.submit(scan, symbol): symbol for symbol in symbols}
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as exc:
                logging.warning("%s Hull+AlphaTrend %s PAPER scan failed: %s",
                                futures[future], timeframe, exc)
    return len(symbols)


def _hull_scan_cadence_seconds(poll_seconds, timeframe_seconds):
    timeframe_seconds = max(1, int(timeframe_seconds))
    requested = max(timeframe_seconds, int(poll_seconds))
    return int(math.ceil(requested / timeframe_seconds) * timeframe_seconds)


def _hull_monitor_sleep_seconds(
    started_monotonic, cadence_seconds, timeframe_seconds,
    phase_offset_seconds=0, now_epoch=None, now_monotonic=None,
):
    """Anchor to the candle boundary so startup jitter cannot skip the next bar."""
    now_epoch = time.time() if now_epoch is None else float(now_epoch)
    now_monotonic = time.monotonic() if now_monotonic is None else float(now_monotonic)
    timeframe_seconds = max(1, int(timeframe_seconds))
    elapsed = max(0.0, now_monotonic - float(started_monotonic))
    boundary = math.floor((now_epoch - elapsed) / timeframe_seconds) * timeframe_seconds
    next_slot = boundary + int(cadence_seconds) + int(phase_offset_seconds) + 2
    # A late startup or an overrun catches up without running overlapping sweeps.
    return max(5.0, next_slot - now_epoch)


def _hull_scan_5m_symbol(symbol, raw5, hull_settings, stored_ts):
    latest_close_time = int(raw5.iloc[-1].close_time)
    if stored_ts:
        stored_close_time = int(datetime.fromisoformat(stored_ts).timestamp() * 1000)
        new_bars = raw5[raw5.close_time.astype("int64") > stored_close_time]
    else:
        new_bars = raw5.tail(1)
    if new_bars.empty:
        return
    frame5 = features(raw5)
    feature_rows = {
        int(row.close_time): row
        for row in frame5.itertuples(index=False)
    }
    for _, candle in new_bars.iterrows():
        close_time = int(candle.close_time)
        last5 = _hull_alpha_feature_row(raw5, close_time, feature_rows)
        if last5 is None:
            signal = {
                "direction": None, "passed": False,
                "reason": "Historical 5m candle has insufficient warm-up for indicators.",
                "timeframe_trends": {},
            }
        else:
            signal = {
                "direction": None, "passed": False,
                "reason": "No confirmed AlphaTrend label on this closed 5m candle.",
                "timeframe_trends": {},
            }
        if close_time == latest_close_time:
            signal_rows = hull_alpha_strategy.indicator_signals(
                raw5,
                hma_length=hull_settings["hull_hma_length"],
                hma_multiplier=hull_settings["hull_hma_multiplier"],
                alpha_multiplier=hull_settings["hull_alpha_multiplier"],
                alpha_period=hull_settings["hull_alpha_period"],
            )
            signal = hull_alpha_strategy.evaluate_indicator_rows(
                signal_rows, {}, require_mtf_alignment=False,
            )
            if signal["direction"]:
                # Do not spend shared API slots on confirmation after expiry.
                # Check the age again below in case the MTF requests ran long.
                deadline = close_time / 1000.0 + hull_settings["hull_5m_max_entry_delay_seconds"]
                if hull_settings["hull_5m_require_mtf_alignment"] and time.time() <= deadline:
                    try:
                        raw15 = candles(symbol, "15m")
                        raw15 = raw15[
                            raw15.close_time.astype("int64") <= close_time
                        ].reset_index(drop=True)
                        frame15 = features(raw15)
                        mtf = higher_timeframe_context(symbol, close_time)
                        timeframe_trends = {
                            "15m": _hull_alpha_15m_trend(frame15),
                            "1h": str((mtf or {}).get("1h", {}).get("trend") or "UNKNOWN").upper(),
                            "4h": str((mtf or {}).get("4h", {}).get("trend") or "UNKNOWN").upper(),
                        }
                    except Exception as context_error:
                        signal["passed"] = False
                        signal["reason"] = f"Higher-timeframe confirmation unavailable: {context_error}"
                        logging.warning(
                            "%s Hull+AlphaTrend MTF confirmation unavailable: %s",
                            symbol, context_error,
                        )
                    else:
                        signal = hull_alpha_strategy.evaluate_indicator_rows(
                            signal_rows, timeframe_trends,
                        )
                age_seconds = max(0.0, time.time() - close_time / 1000.0)
                if age_seconds > hull_settings["hull_5m_max_entry_delay_seconds"]:
                    signal["passed"] = False
                    signal["reason"] = (
                        f"Closed 5m signal is stale ({age_seconds:.0f}s old; "
                        f"limit {hull_settings['hull_5m_max_entry_delay_seconds']}s)."
                    )
            signal["live_indicators"] = hull_alpha_strategy.live_indicators(raw5, signal_rows, hull_settings)
        signal_close = float(candle.close)
        if last5 is None:
            atr = max(
                float(candle.high) - float(candle.low),
                signal_close * 1e-8,
            )
            features5 = {
                "atr": atr,
                "rsi": 50.0,
                "adx": 0.0,
                "volume_ratio": 1.0,
                "ema20_distance_pct": 0.0,
                "entry_price": signal_close,
            }
        else:
            atr = float(last5.atr)
            features5 = {
                "atr": atr,
                "rsi": float(last5.rsi),
                "adx": float(last5.adx),
                "volume_ratio": float(last5.volume) / max(float(last5.vol_sma20), 1e-12),
                "ema20_distance_pct": abs(signal_close - float(last5.ema20)) / signal_close * 100.0,
                "entry_price": signal_close,
            }
        if signal.get("direction") and signal.get("passed"):
            try:
                execution_price = live_price(symbol)
                entry_gap_atr = abs(execution_price - signal_close) / atr
                if entry_gap_atr > hull_settings["hull_5m_max_entry_gap_atr"]:
                    signal["passed"] = False
                    signal["reason"] = (
                        f"Live price moved {entry_gap_atr:.2f} ATR from the confirmed 5m close; "
                        f"limit {hull_settings['hull_5m_max_entry_gap_atr']:.2f} ATR."
                    )
                else:
                    features5["entry_price"] = execution_price
            except Exception as price_error:
                signal["passed"] = False
                signal["reason"] = f"Live entry price unavailable: {price_error}"
        candle_ts = datetime.fromtimestamp(
            close_time / 1000.0, tz=timezone.utc
        ).isoformat()
        result = process_hull_main_candle(
            strategy_forward.HULL_ALPHA_5M_KEY, symbol, candle_ts,
            ohlc={
                "open": float(candle.open), "high": float(candle.high),
                "low": float(candle.low), "close": signal_close,
            },
            features=features5, signal=signal,
            max_entry_delay_seconds=hull_settings["hull_5m_max_entry_delay_seconds"],
        )
        if result.get("signal"):
            logging.info(
                "%s Hull+AlphaTrend 5m main PAPER | direction=%s status=%s | %s",
                symbol, signal["direction"], result.get("status"), result.get("reason", signal["reason"]),
            )


def _hull_scan_15m_symbol(symbol, raw15, cfg, stored_ts):
    key = strategy_forward.HULL_ALPHA_15M_KEY
    close_times = raw15["close_time"].astype("int64")
    latest_close_time = int(close_times.iloc[-1])
    if stored_ts:
        stored_close_time = int(datetime.fromisoformat(stored_ts).timestamp() * 1000)
        new_bars = raw15[close_times > stored_close_time]
    else:
        new_bars = raw15.tail(1)
    if new_bars.empty:
        return
    signal_rows = hull_alpha_strategy.indicator_signals(
        raw15,
        hma_length=cfg["hull_hma_length"],
        hma_multiplier=cfg["hull_hma_multiplier"],
        alpha_multiplier=cfg["hull_alpha_multiplier"],
        alpha_period=cfg["hull_alpha_period"],
    )
    for candle_index in new_bars.index:
        candle = raw15.loc[candle_index]
        close_time = int(candle["close_time"])
        indicator = signal_rows.loc[candle_index]
        atr_value = float(indicator["atr"]) if pd.notna(indicator["atr"]) else 0.0
        direction = (
            "LONG" if bool(indicator["confirmed_buy"])
            else "SHORT" if bool(indicator["confirmed_sell"])
            else None
        )
        hull_direction = (
            "LONG" if bool(indicator["hull_up"])
            else "SHORT" if bool(indicator["hull_down"])
            else None
        )
        passed = direction is not None and hull_direction == direction
        reason = (
            "AlphaTrend label and Hull direction aligned; no MTF gate."
            if passed else
            f"AlphaTrend {direction}; Hull direction {hull_direction or 'FLAT'} conflicts."
            if direction else
            "No confirmed AlphaTrend label on this closed 15m candle."
        )
        latest = close_time == latest_close_time
        age_seconds = max(0.0, time.time() - close_time / 1000.0)
        if not np.isfinite(atr_value) or atr_value <= 0:
            passed = False
            direction = None
            atr_value = max(
                float(candle["high"]) - float(candle["low"]),
                float(candle["close"]) * 1e-8,
            )
            reason = "15m AlphaTrend ATR warm-up is incomplete."
        elif passed and not latest:
            passed = False
            reason = "Historical 15m signal not entered; only the newest closed candle is eligible."
        elif passed and age_seconds > cfg["hull_15m_max_entry_delay_seconds"]:
            passed = False
            reason = (
                f"Closed 15m signal is stale ({age_seconds:.0f}s old; "
                f"limit {cfg['hull_15m_max_entry_delay_seconds']}s)."
            )

        entry_price = float(candle["close"])
        if passed:
            try:
                entry_price = live_price(symbol)
            except Exception as price_error:
                passed = False
                reason = f"Live PAPER entry price unavailable: {price_error}"
        result = process_hull_main_candle(
            key, symbol, datetime.fromtimestamp(
                close_time / 1000.0, tz=timezone.utc
            ).isoformat(),
            ohlc={
                "open": float(candle["open"]),
                "high": float(candle["high"]),
                "low": float(candle["low"]),
                "close": float(candle["close"]),
            },
            features={
                "atr": atr_value,
                "entry_price": entry_price,
            },
            signal={
                "direction": direction,
                "passed": passed,
                "reason": reason,
                "hull_direction": hull_direction,
                "live_indicators": hull_alpha_strategy.live_indicators(raw15, signal_rows, cfg)
                if latest else None,
            },
            max_entry_delay_seconds=cfg["hull_15m_max_entry_delay_seconds"],
        )
        if result.get("signal"):
            logging.info(
                "%s Hull+AlphaTrend 15m main PAPER | direction=%s status=%s | %s",
                symbol, direction, result.get("status"), result.get("reason", reason),
            )


def _hull_alpha_paper_monitor():
    """Route confirmed closed 5m HULL signals into the shared main PAPER account."""
    while True:
        started = time.monotonic()
        poll_seconds = 60
        scanned = 0
        try:
            cfg = strategy_forward.load_config()
            poll_seconds = cfg["hull_5m_poll_seconds"]
            _, candidates = configured_scan_universe()
            enabled = cfg["enabled"].get(strategy_forward.HULL_ALPHA_5M_KEY, True)
            scan_state = hull_main_scan_state(strategy_forward.HULL_ALPHA_5M_KEY)
            eligible = _hull_scan_symbols(
                candidates, cfg["hull_5m_symbol_limit"], scan_state["open_symbols"],
            ) if enabled else []
            scanned = _hull_scan_parallel(eligible, "5m", cfg, scan_state["latest"], scan_state.get("missing_st", ()))
        except Exception as scan_error:
            logging.exception("Hull+AlphaTrend 5m main PAPER monitor failed: %s", scan_error)
        elapsed = time.monotonic() - started
        cadence = _hull_scan_cadence_seconds(poll_seconds, 5 * 60)
        logging.info(
            "HULL 5m universe sweep | attempted=%d/%d | elapsed=%.1fs | cadence=%ds",
            scanned, len(SYMBOLS), elapsed, cadence,
        )
        time.sleep(_hull_monitor_sleep_seconds(started, cadence, 5 * 60))


def _hull_alpha_15m_paper_monitor():
    """Route confirmed closed 15m HULL signals into the shared main PAPER account."""
    key = strategy_forward.HULL_ALPHA_15M_KEY
    # Stagger the 15m scan by two minutes without waiting for the entire 5m universe.
    time.sleep(_hull_monitor_sleep_seconds(
        time.monotonic(), 0, 15 * 60, phase_offset_seconds=2 * 60,
    ))
    while True:
        started = time.monotonic()
        poll_seconds = 60
        scanned = 0
        try:
            _, candidates = configured_scan_universe()
            cfg = strategy_forward.load_config()
            poll_seconds = cfg["hull_15m_poll_seconds"]
            enabled = cfg["enabled"].get(key, True)
            scan_state = hull_main_scan_state(key)
            eligible = _hull_scan_symbols(
                candidates, cfg["hull_15m_symbol_limit"], scan_state["open_symbols"],
            ) if enabled else []
            scanned = _hull_scan_parallel(eligible, "15m", cfg, scan_state["latest"], scan_state.get("missing_st", ()))
        except Exception as scan_error:
            logging.exception("Hull+AlphaTrend 15m PAPER monitor failed: %s", scan_error)
        elapsed = time.monotonic() - started
        cadence = _hull_scan_cadence_seconds(poll_seconds, 15 * 60)
        logging.info(
            "HULL 15m universe sweep | attempted=%d/%d | elapsed=%.1fs | cadence=%ds",
            scanned, len(SYMBOLS), elapsed, cadence,
        )
        time.sleep(_hull_monitor_sleep_seconds(
            started, cadence, 15 * 60, phase_offset_seconds=2 * 60,
        ))


def _fetch_lens_open_interest_change(symbol, reference_close_time):
    """Fetch two closed 15m Bybit OI samples and return their percentage change."""
    cache_key = ("oi", symbol)
    with _lens_market_data_lock:
        cached = _lens_market_data_cache.get(cache_key)
        if cached and cached[0] == int(reference_close_time):
            return cached[1]
    result = _bybit_get("/v5/market/open-interest", {
        "category": "linear", "symbol": symbol, "intervalTime": "15min",
        "endTime": int(reference_close_time), "limit": 2,
    })
    rows = result.get("list") if isinstance(result, dict) else None
    if not isinstance(rows, list) or len(rows) < 2:
        raise RuntimeError("Bybit returned fewer than two OI samples")
    samples = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            timestamp = int(row.get("timestamp"))
            value = float(row.get("openInterest"))
        except (TypeError, ValueError, OverflowError):
            continue
        if timestamp <= int(reference_close_time) and np.isfinite(value) and value > 0:
            samples.append((timestamp, value))
    samples.sort()
    if len(samples) < 2:
        raise RuntimeError("Bybit OI samples are invalid or not aligned to the closed candle")
    change_pct = (samples[-1][1] / samples[-2][1] - 1.0) * 100.0
    if not np.isfinite(change_pct):
        raise RuntimeError("Bybit OI change is non-finite")
    with _lens_market_data_lock:
        _lens_market_data_cache[cache_key] = (int(reference_close_time), change_pct)
    return change_pct


def _fetch_lens_cvd_divergence(symbol, reference_close_time):
    """Detect a short-window price/CVD divergence from Bybit public trade side/size."""
    cache_key = ("cvd", symbol)
    with _lens_market_data_lock:
        cached = _lens_market_data_cache.get(cache_key)
        if cached and cached[0] == int(reference_close_time):
            return cached[1]
    result = _bybit_get("/v5/market/recent-trade", {
        "category": "linear", "symbol": symbol, "limit": 1000,
    })
    rows = result.get("list") if isinstance(result, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError("Bybit recent-trade response is missing a trade list")
    trades = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            timestamp = int(row.get("time"))
            price = float(row.get("price"))
            size = float(row.get("size"))
            side = str(row.get("side") or "").upper()
        except (TypeError, ValueError, OverflowError):
            continue
        if (timestamp > int(reference_close_time) or side not in {"BUY", "SELL"}
                or not np.isfinite(price) or not np.isfinite(size) or price <= 0 or size <= 0):
            continue
        trades.append((timestamp, price, size if side == "BUY" else -size))
    trades.sort()
    if len(trades) < 20 or trades[-1][0] - trades[0][0] < 5 * 60 * 1000:
        raise RuntimeError("insufficient recent trade history for CVD divergence")
    midpoint = len(trades) // 2
    first, second = trades[:midpoint], trades[midpoint:]
    first_delta = sum(item[2] for item in first)
    second_delta = sum(item[2] for item in second)
    first_low = min(item[1] for item in first)
    second_low = min(item[1] for item in second)
    first_high = max(item[1] for item in first)
    second_high = max(item[1] for item in second)
    price_threshold = 0.001
    if second_low < first_low * (1.0 - price_threshold) and second_delta > first_delta:
        divergence = "BULLISH"
    elif second_high > first_high * (1.0 + price_threshold) and second_delta < first_delta:
        divergence = "BEARISH"
    else:
        divergence = "NONE"
    with _lens_market_data_lock:
        _lens_market_data_cache[cache_key] = (int(reference_close_time), divergence)
    return divergence


def prepare_market_scan_parallel(symbols):
    """Prepare selected symbols concurrently; DB writes/trade execution stay serial."""
    symbols = list(dict.fromkeys(str(x).upper() for x in symbols if x))
    if not symbols:
        return {}
    workers = min(ANALYSIS_WORKERS, len(symbols))
    packets = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="market-scan") as pool:
        futures = {pool.submit(prepare_symbol_market_data, symbol): symbol for symbol in symbols}
        for future in as_completed(futures):
            symbol = futures[future]
            try:
                packets[symbol] = future.result()
            except Exception as exc:
                packets[symbol] = {"ok": False, "symbol": symbol, "error": str(exc)[:300]}
    ready = sum(1 for packet in packets.values() if packet.get("ok"))
    logging.info("PARALLEL MARKET SCAN | ready=%s/%s symbols | workers=%s | scope=selected markets + open positions",
                 ready, len(symbols), workers)
    return packets


def reserve_api_budget(estimated_cost):
    """Atomically reserve worst-case cost before an API call (safe across restarts/processes)."""
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    day = now.date().isoformat()
    reservation_id = uuid.uuid4().hex
    con = db_connection
    con.execute("BEGIN IMMEDIATE")
    try:
        # Abandoned reservations expire after 20 minutes; normal API calls time out much sooner.
        con.execute("DELETE FROM api_budget_reservations WHERE datetime(ts) < datetime('now','-20 minutes')")
        spent_total = float(con.execute("SELECT COALESCE(SUM(cost_usd),0) FROM api_usage").fetchone()[0] or 0)
        spent_day = float(con.execute("SELECT COALESCE(SUM(cost_usd),0) FROM api_usage WHERE date(ts)=?", (day,)).fetchone()[0] or 0)
        reserved_total = float(con.execute("SELECT COALESCE(SUM(reserved_usd),0) FROM api_budget_reservations").fetchone()[0] or 0)
        reserved_day = float(con.execute("SELECT COALESCE(SUM(reserved_usd),0) FROM api_budget_reservations WHERE day_utc=?", (day,)).fetchone()[0] or 0)
        calls_hour = int(con.execute("SELECT COUNT(*) FROM api_usage WHERE datetime(ts)>=datetime('now','-1 hour')").fetchone()[0] or 0)
        calls_reserved = int(con.execute("SELECT COUNT(*) FROM api_budget_reservations WHERE datetime(ts)>=datetime('now','-1 hour')").fetchone()[0] or 0)
        if calls_hour + calls_reserved >= MAX_API_CALLS_PER_HOUR:
            con.rollback()
            return None, f"Hourly AI request cap reached ({calls_hour + calls_reserved}/{MAX_API_CALLS_PER_HOUR})"
        if spent_total + reserved_total + estimated_cost > MAX_API_SPEND_USD + 1e-12:
            con.rollback()
            return None, f"Lifetime API budget cap reached (${spent_total + reserved_total:.4f}/${MAX_API_SPEND_USD:.2f})"
        if spent_day + reserved_day + estimated_cost > MAX_DAILY_API_SPEND_USD + 1e-12:
            con.rollback()
            return None, f"Daily API budget cap reached (${spent_day + reserved_day:.4f}/${MAX_DAILY_API_SPEND_USD:.2f} UTC)"
        con.execute("INSERT INTO api_budget_reservations(id,ts,day_utc,reserved_usd) VALUES(?,?,?,?)",
                    (reservation_id, now_iso, day, float(estimated_cost)))
        con.commit()
        return reservation_id, None
    except Exception:
        con.rollback()
        raise


def release_api_budget(reservation_id):
    if reservation_id:
        db_connection.execute("DELETE FROM api_budget_reservations WHERE id=?", (reservation_id,))
        db_connection.commit()


def safe_ai_hold(reason):
    return {
        "action": "HOLD",
        "confidence": 0.0,
        "stop_atr": 1.5,
        "target_r": 2.0,
        "update_action": "HOLD",
        "rationale": str(reason)[:900],
    }


def extract_ai_json_object(text_out):
    """Extract one JSON object from model text; reject arrays/scalars/malformed output."""
    if not isinstance(text_out, str) or not text_out.strip():
        return None
    cleaned = text_out.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    def reject_duplicate_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        candidate = json.loads(cleaned, object_pairs_hook=reject_duplicate_keys)
        if isinstance(candidate, dict):
            return candidate
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    decoder = json.JSONDecoder(object_pairs_hook=reject_duplicate_keys)
    for index, char in enumerate(cleaned):
        if char != "{":
            continue
        try:
            candidate, _end = decoder.raw_decode(cleaned[index:])
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
        if isinstance(candidate, dict):
            return candidate
    return None


def ask_ai(symbol, d, position, mtf, lens_reviews=None):

    try:
        x = d.tail(12)
        latest = x.iloc[-1]
        pos = None
        if position and float(position.get("qty") or 0) > 0:
            pos = {k: position.get(k) for k in ("direction", "entry", "stop", "target", "margin", "leverage", "qty", "initial_stop", "tp_activated")}
        snapshot = {
            "symbol": symbol, "timeframe": "15m", "higher_timeframes": mtf, "position": pos,
            "signal_confirmations": [
                {"filter": str(x.get("lens_key", "")), "direction": str(x.get("direction", "")),
                 "result": "PASS" if x.get("passed") else "REJECT", "score": x.get("score"),
                 "timeframes": (x.get("metrics") or {}).get("timeframes", {}),
                 "reason": str(x.get("reason", ""))[:240]}
                for x in (lens_reviews or [])
            ],
            "latest": {k: round(float(latest[k]), 8) for k in
                       ["open","high","low","close","volume","ema20","ema50","ema200","sma20","sma50","sma200","vwap","rsi","atr","adx","macd_hist","vol_sma20","support_20","resistance_20",
                        "stoch_rsi","cci","roc","bb_upper","bb_lower","mfi","cmf","ichimoku_tenkan","ichimoku_kijun","ichimoku_span_a","ichimoku_span_b","supertrend","psar_proxy",
                        "bullish_engulfing","bearish_engulfing","pin_bar_bull","pin_bar_bear","doji","inside_bar"]},
            "recent_candles": [{"o":round(float(r.open),8),"h":round(float(r.high),8),"l":round(float(r.low),8),"c":round(float(r.close),8),"v":round(float(r.volume),4)} for r in x.tail(5).itertuples()],
        }
    except Exception as input_error:
        logging.warning("%s: invalid/incomplete candle context for AI analysis (%s); safe HOLD",
                        symbol, input_error)
        return safe_ai_hold("Invalid/incomplete candle context; safe HOLD")

    instructions = (
         "You are a cautious crypto analyst for a PAPER-TRADING experiment using Bybit USDT linear perpetual market data. "
         "The simulator supports LONG and SHORT paper positions; no live orders. Analyze only supplied completed candles. "
         "Use a single multi-timeframe view: 15m for entry timing, the last CLOSED 1h candle for directional confirmation, and the last CLOSED 4h candle for the broader regime. 1D is optional broad context. "
        "A BUY requires 1h BULLISH; a SELL requires 1h BEARISH. If 4h is available and clearly opposes 1h, choose HOLD or materially reduce confidence. "
        "If 4h or 1D data is unavailable, state that explicitly and reduce confidence; never invent a timeframe value. "
        "Explicitly explain whether 15m, 1h and 4h are aligned, mixed or conflicting, and which timeframe is the main blocker. "
        "Avoid only exhausted entries: do not SELL when RSI<=25 or BUY when RSI>=75. "
        "Treat price within 0.25 ATR of the opposing 20-candle level as a caution, not a blanket 0.6 ATR ban. "
        "A 2-of-3 alignment across price-vs-EMA20, EMA20-vs-EMA50 and MACD is acceptable; do not require all three. "
        "ADX below 12 or volume below 0.20x reduces confidence substantially; it is not by itself a reason to ignore otherwise clear price action. "
        "For an open position, treat repeated reversal evidence as actionable: if price reclaims EMA20 against the position "
        "and MACD flips against it, seriously consider EXIT or a tighter protective stop. RSI extremes alone are warnings, not exits. "
        "In this SAME response (one API call), first form a provisional view, then CHALLENGE it: state the strongest opposing evidence, "
        "check late-entry risk, support/resistance, trend, momentum, volume and extension. Do not defend the first idea. "
        "Choose HOLD when the 1h direction is opposite, the move is clearly exhausted, or the counter-case is genuinely strong. "
        "Do not choose HOLD solely because one of the three 15m alignment indicators lags; weigh the full evidence and may choose a lower confidence. "
        "You are also given independent LONG/SHORT confirmation results from 15 LENS modules: liquidity sweep, failed breakout, breakout/retest, FVG/order block, VWAP, relative strength, BTC correlation, CVD divergence, open interest, volatility squeeze, mean reversion, trend pullback, market structure shift, liquidation cascade, and statistical momentum. "
        "Unavailable source data is explicitly rejected; never infer CVD, Open Interest, or liquidation flow from price candles. "
        "Use PASS/REJECT outcomes, timeframe summaries and reasons as secondary evidence in your analysis; several REJECT results are a caution, not an automatic veto, and PASS is not a profit guarantee. "
        "Explicitly mention the strongest confirmation and the most important blocker when relevant. "
        "Confidence measures evidence quality, NOT win probability. Never invent data or levels. "
        "Be concise: rationale max 2 short sentences; challenge, counter_case and invalidation max 1 short sentence each. "
        "Return one valid JSON object with keys action, confidence, rationale, challenge, counter_case, invalidation, "
        "stop_atr, target_r, update_action, new_stop, new_target. "
        "action must be BUY, SELL, HOLD, or UPDATE. BUY means bullish LONG opportunity; SELL means bearish SHORT opportunity. "
        "When flat, BUY/SELL may open a position. When holding LONG, SELL means reverse: close LONG then open SHORT; BUY is not an add-on. "
        "When holding SHORT, BUY means reverse: close SHORT then open LONG; SELL is not an add-on. "
        "HOLD means no change. UPDATE means review the existing position only; update_action must be HOLD, EXIT, ADJUST_SL, or ADJUST_TP. "
        "For ADJUST_SL/ADJUST_TP provide a price in new_stop/new_target; only recommend a protective change that does not widen risk. "
        "If position.tp_activated is 1, the original TP was reached: the stop is already at fee-adjusted breakeven. "
        "In this phase, evaluate trend continuation and, when justified, set update_action=ADJUST_TP with a farther target "
        "(LONG: above current price and above prior target if present; SHORT: below current price and below prior target if present). "
        "If continuation is weak, keep update_action=HOLD or EXIT; never move the protective stop away from breakeven. "
        "confidence is 0..1; stop_atr 1..3; target_r 1.5..4. Do not promise profit."
    )
    input_text = "Return the answer as a single valid JSON object.\n" + json.dumps(snapshot, separators=(",", ":"))
    estimated_input_tokens = max(600, len(instructions) + len(input_text))
    # Conservative preflight estimate assumes uncached input.
    rates = get_model_pricing(MODEL)
    estimated_cost = (estimated_input_tokens*rates["input"] + MAX_OUTPUT_TOKENS*rates["output"])/1_000_000
    if not AI_ENABLED:
        return {"action":"HOLD","confidence":0.0,"stop_atr":1.5,"target_r":2.0,"update_action":"HOLD","rationale":"OpenAI analysis disabled in AI settings; local PAPER safeguards remain active"}
    if client is None:
        return {"action":"HOLD","confidence":0.0,"stop_atr":1.5,"target_r":2.0,"update_action":"HOLD","rationale":"OpenAI SDK unavailable; local PAPER safeguards remain active"}
    if position and not AI_MANAGE_OPEN_POSITIONS:
        return {"action":"HOLD","confidence":0.0,"stop_atr":1.5,"target_r":2.0,"update_action":"HOLD","rationale":"AI position management disabled in AI settings"}
    reservation_id, budget_error = reserve_api_budget(estimated_cost)
    if not reservation_id:
        logging.warning("%s: %s; AI call skipped safely.", symbol, budget_error)
        return {"action":"HOLD","confidence":0.0,"stop_atr":1.5,"target_r":2.0,
                "update_action":"HOLD","rationale":budget_error + "; safe HOLD"}
    try:
        response = client.responses.create(model=MODEL,store=False,
            reasoning={"effort":os.getenv("OPENAI_REASONING_EFFORT","low")},
            max_output_tokens=MAX_OUTPUT_TOKENS,text={"format":{"type":"json_object"}},
            instructions=instructions,input=input_text)
        usage=getattr(response,"usage",None)
        input_tokens=int(getattr(usage,"input_tokens",estimated_input_tokens) or estimated_input_tokens)
        output_tokens=int(getattr(usage,"output_tokens",0) or 0)
        input_details=getattr(usage,"input_tokens_details",None)
        output_details=getattr(usage,"output_tokens_details",None)
        cached_input_tokens=int(getattr(input_details,"cached_tokens",0) or 0)
        reasoning_tokens=int(getattr(output_details,"reasoning_tokens",0) or 0)
        cost=calculate_api_cost(MODEL,input_tokens,output_tokens,cached_input_tokens)
        db_connection.execute("BEGIN IMMEDIATE")
        db_connection.execute(
            """INSERT INTO api_usage(ts,model,input_tokens,output_tokens,cost_usd,cached_input_tokens,reasoning_tokens)
               VALUES(?,?,?,?,?,?,?)""",
            (datetime.now(timezone.utc).isoformat(),MODEL,input_tokens,output_tokens,cost,cached_input_tokens,reasoning_tokens)
        )
        db_connection.execute("DELETE FROM api_budget_reservations WHERE id=?", (reservation_id,))
        db_connection.commit()
        reservation_id = None
        if cost > estimated_cost + 1e-9:
            logging.error("API call actual cost $%.6f exceeded reserved estimate $%.6f; future calls will be capped using actual spend.", cost, estimated_cost)
    except Exception:
        release_api_budget(reservation_id)
        raise
    text_out=(response.output_text or "").strip()
    response_status=str(getattr(response,"status","unknown"))
    if not text_out:
        details=getattr(response,"incomplete_details",None)
        reason=getattr(details,"reason",None) if details else None
        logging.warning("%s: empty AI response; status=%s incomplete_reason=%s; safe HOLD",
                        symbol,response_status,reason)
        return {"action":"HOLD","confidence":0.0,"stop_atr":1.5,"target_r":2.0,
                "update_action":"HOLD","rationale":f"AI response empty ({response_status}/{reason}); safe HOLD"}
    # Accept plain JSON, Markdown-fenced JSON, or a JSON object surrounded by prose.
    cleaned = text_out.strip()
    obj = extract_ai_json_object(text_out)
    if not isinstance(obj, dict):
        details = getattr(response, "incomplete_details", None)
        reason = getattr(details, "reason", None) if details else None
        logging.warning("%s: invalid AI JSON; status=%s incomplete_reason=%s output_tokens=%s preview=%r; safe HOLD",
                        symbol, response_status, reason, output_tokens, cleaned[:240])
        return safe_ai_hold(f"Invalid AI JSON ({response_status}/{reason}); safe HOLD")

    action = str(obj.get("action", "HOLD")).upper()
    if action not in {"BUY", "SELL", "HOLD", "UPDATE"}:
        action = "HOLD"
    obj["action"] = action

    try:
        raw_confidence = obj.get("confidence", 0)
        if isinstance(raw_confidence, bool):
            raise ValueError("boolean is not a confidence number")
        confidence = float(raw_confidence)
    except (TypeError, ValueError, OverflowError):
        confidence = float("nan")
    if not np.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        logging.warning("%s: non-finite/out-of-range AI confidence; safe HOLD", symbol)
        return safe_ai_hold("Invalid/out-of-range AI confidence; safe HOLD")
    obj["confidence"] = confidence

    def _validated_model_number(key, default, low, high):
        if key not in obj or obj.get(key) is None:
            return float(default)
        try:
            raw_number = obj.get(key)
            if isinstance(raw_number, bool):
                return None
            number = float(raw_number)
        except (TypeError, ValueError, OverflowError):
            return None
        if not np.isfinite(number) or not low <= number <= high:
            return None
        return number

    stop_atr = _validated_model_number("stop_atr", 1.5, 1.0, 3.0)
    target_r = _validated_model_number("target_r", 2.0, 1.5, 4.0)
    if stop_atr is None or target_r is None:
        logging.warning("%s: out-of-range AI stop/target parameter; safe HOLD", symbol)
        return safe_ai_hold("Invalid/out-of-range AI stop_atr or target_r; safe HOLD")
    obj["stop_atr"] = stop_atr
    obj["target_r"] = target_r
    ua = str(obj.get("update_action", "HOLD")).upper()
    obj["update_action"] = ua if ua in {"HOLD", "EXIT", "ADJUST_SL", "ADJUST_TP"} else "HOLD"
    for key in ("new_stop", "new_target"):
        value = obj.get(key)
        try:
            if isinstance(value, bool):
                raise ValueError("boolean is not a price")
            number = float(value) if value is not None else None
            obj[key] = number if number is not None and np.isfinite(number) and number > 0 else None
        except (TypeError, ValueError, OverflowError):
            obj[key] = None
    if action == "UPDATE" and ua == "ADJUST_SL" and obj["new_stop"] is None:
        obj["update_action"] = "HOLD"
    if action == "UPDATE" and ua == "ADJUST_TP" and obj["new_target"] is None:
        obj["update_action"] = "HOLD"
    rationale=str(obj.get("rationale","")).strip()
    challenge=str(obj.get("challenge","")).strip()
    counter_case=str(obj.get("counter_case","")).strip()
    invalidation=str(obj.get("invalidation","")).strip()
    audit_parts=[]
    if challenge: audit_parts.append("AI CHALLENGE: "+challenge)
    if counter_case: audit_parts.append("COUNTER-CASE: "+counter_case)
    if invalidation: audit_parts.append("INVALIDATION: "+invalidation)
    obj["challenge"]=challenge[:300]
    obj["counter_case"]=counter_case[:300]
    obj["invalidation"]=invalidation[:220]
    obj["rationale"]=(rationale + (" | " + " | ".join(audit_parts) if audit_parts else ""))[:900]
    return obj

def lens_confirmation_gate(direction, lens_reviews, min_passes=None, symbol=None):
    """Fail-closed direction-specific confirmation gate shared by every market."""
    direction = str(direction or "").upper()
    required = ENTRY_MIN_LENS_PASSES if min_passes is None else max(1, min(len(ENTRY_LENS_KEYS), int(min_passes)))
    if direction not in {"LONG", "SHORT"}:
        return False, f"LENS {symbol or ''}: unknown direction {direction!r}"
    by_key, invalid_keys = trade_intelligence.normalize_lens_reviews(direction, lens_reviews)
    missing = [key for key in ENTRY_LENS_KEYS if key not in by_key]
    label = f"{symbol} " if symbol else ""
    if missing or invalid_keys:
        details = []
        if missing:
            details.append("missing " + ", ".join(missing))
        if invalid_keys:
            details.append("duplicate/invalid " + ", ".join(sorted(invalid_keys)))
        valid_count = len(by_key)
        return False, f"LENS {label}{direction}: incomplete/ambiguous packet ({valid_count}/{len(ENTRY_LENS_KEYS)}); " + "; ".join(details)
    passed = sum(1 for key in ENTRY_LENS_KEYS if by_key[key]["passed"])
    if passed < required:
        rejects = [str(by_key[key].get("reason") or key) for key in ENTRY_LENS_KEYS if not by_key[key]["passed"]]
        detail = "; ".join(rejects[:2])
        return False, f"LENS {label}{direction}: {passed}/{len(ENTRY_LENS_KEYS)} PASS; required >= {required}/{len(ENTRY_LENS_KEYS)}" + (f" | {detail}" if detail else "")
    names = [key.replace("LENS_", "").replace("_", " ") for key in ENTRY_LENS_KEYS if by_key[key]["passed"]]
    return True, f"LENS {label}{direction}: {passed}/{len(ENTRY_LENS_KEYS)} PASS ({', '.join(names)})"


def entry_gate(direction, last, confidence, mtf=None, lens_reviews=None, symbol=None, require_lens=True):
    """Final PAPER entry safety gate; fresh entries require MTF + independent LENS confirmation."""
    direction = str(direction or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        return False, f"invalid direction: {direction!r}"
    try:
        confidence = float(confidence)
        fields = {
            "price": float(last.close),
            "atr": float(last.atr),
            "rsi": float(last.rsi),
            "adx": float(last.adx),
            "macd": float(last.macd_hist),
            "ema20": float(last.ema20),
            "ema50": float(last.ema50),
            "volume": float(last.volume),
            "vol_sma20": float(last.vol_sma20),
            "support": float(last.support_20),
            "resistance": float(last.resistance_20),
        }
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        return False, f"invalid/missing entry data: {exc}"
    if not np.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        return False, f"invalid confidence value: {confidence!r}"
    if not all(np.isfinite(value) for value in fields.values()):
        bad_fields = [key for key, value in fields.items() if not np.isfinite(value)]
        return False, "non-finite entry indicators: " + ", ".join(bad_fields)
    price, atr, rsi, adx = fields["price"], fields["atr"], fields["rsi"], fields["adx"]
    macd, ema20, ema50 = fields["macd"], fields["ema20"], fields["ema50"]
    support, resistance = fields["support"], fields["resistance"]
    if (price <= 0 or atr <= 0 or fields["vol_sma20"] <= 0 or fields["volume"] < 0
            or ema20 <= 0 or ema50 <= 0 or support <= 0 or resistance <= 0
            or support > resistance):
        return False, "invalid price/ATR/EMA/support/resistance/volume inputs"
    if not 0.0 <= rsi <= 100.0 or not 0.0 <= adx <= 100.0:
        return False, "RSI/ADX outside valid range"
    volume_ratio=fields["volume"]/fields["vol_sma20"]
    if not np.isfinite(volume_ratio) or volume_ratio < 0:
        return False, "invalid volume ratio"
    if confidence < 0.70: return False, f"confidence {confidence:.0%} < 70%"
    try:
        high_atr_pct = float(os.getenv("REGIME_HIGH_ATR_PCT", "0.035"))
        sideways_adx = float(os.getenv("REGIME_SIDEWAYS_ADX", "14"))
    except (TypeError, ValueError, OverflowError):
        return False, "invalid market-regime threshold configuration"
    if (not np.isfinite(high_atr_pct) or not 0.0 < high_atr_pct < 1.0
            or not np.isfinite(sideways_adx) or not 0.0 <= sideways_adx <= 100.0):
        return False, "non-finite/out-of-range market-regime threshold configuration"
    atr_pct = atr / price
    if not np.isfinite(atr_pct):
        return False, "invalid ATR/price ratio"
    if atr_pct >= high_atr_pct:
        return False, f"HIGH_VOLATILITY regime: ATR/price {atr_pct:.2%} >= {high_atr_pct:.2%}"
    if adx < sideways_adx:
        return False, f"SIDEWAYS regime: ADX {adx:.1f} < {sideways_adx:.1f}"
    if not isinstance(mtf, dict):
        return False, "missing/invalid multi-timeframe packet"
    tf_1h = mtf.get("1h")
    tf_4h = mtf.get("4h")
    if not isinstance(tf_1h, dict):
        return False, "1h confirmation unavailable; new entries blocked"
    if not isinstance(tf_4h, dict):
        return False, "4h confirmation unavailable; new entries blocked"
    expected = "BULLISH" if direction == "LONG" else "BEARISH"
    trend_1h = str(tf_1h.get("trend") or "MISSING").strip().upper()
    if trend_1h != expected:
        return False, f"1h trend is {trend_1h}, expected {expected}"
    trend_4h = str(tf_4h.get("trend") or "UNAVAILABLE").strip().upper()
    if trend_4h in ("UNAVAILABLE", "UNKNOWN", "MISSING"):
        return False, "4h confirmation unavailable; full 15m/1h/4h alignment required"
    if trend_4h == "MIXED":
        return False, "MIXED_TREND regime: 4h trend is MIXED; new entries paused"
    if trend_4h != expected:
        return False, f"4h trend is {trend_4h}, conflicts with 1h {expected}"
    if adx < 20:
        if trend_4h != expected:
            return False, f"WEAK_TREND regime: ADX {adx:.1f} < 20 and 4h trend is not aligned"
        if confidence < 0.88:
            return False, f"WEAK_TREND regime: confidence {confidence:.0%} < 88%"
    if volume_ratio < 0.20: return False, f"weak volume {volume_ratio:.2f}x average < 0.20x"

    if direction == "SHORT":
        if rsi <= 25: return False, f"late SHORT: RSI {rsi:.1f} deeply oversold"
        points=sum((price < ema20, ema20 < ema50, macd < 0))
        if points < 2: return False, f"SHORT alignment only {points}/3; need 2/3"
        support_gap=(price-support)/atr
        if 0 <= support_gap < 0.25:
            return False, f"too close to support ({support_gap:.2f} ATR)"
    else:
        if rsi >= 75: return False, f"late LONG: RSI {rsi:.1f} deeply overbought"
        points=sum((price > ema20, ema20 > ema50, macd > 0))
        if points < 2: return False, f"LONG alignment only {points}/3; need 2/3"
        resistance_gap=(resistance-price)/atr
        if 0 <= resistance_gap < 0.25:
            return False, f"too close to resistance ({resistance_gap:.2f} ATR)"
    if require_lens:
        entry_blocks = []
        if direction == "SHORT":
            try:
                rsi_1h = float(tf_1h.get("rsi"))
                rsi_4h = float(tf_4h.get("rsi"))
            except (TypeError, ValueError, OverflowError):
                entry_blocks.append("missing/invalid 1h/4h RSI for SHORT exhaustion guard")
            else:
                if (not np.isfinite(rsi_1h) or not np.isfinite(rsi_4h)
                        or not (0.0 <= rsi_1h <= 100.0 and 0.0 <= rsi_4h <= 100.0)):
                    entry_blocks.append("non-finite/out-of-range 1h/4h RSI for SHORT exhaustion guard")
                elif (rsi_1h < ENTRY_HTF_RSI_EXHAUSTION_LOW
                        and rsi_4h < ENTRY_HTF_RSI_EXHAUSTION_LOW):
                    entry_blocks.append(
                        f"late SHORT: 1h RSI {rsi_1h:.1f} and 4h RSI {rsi_4h:.1f} are both below "
                        f"{ENTRY_HTF_RSI_EXHAUSTION_LOW:.1f}"
                    )
        lens_ok, lens_reason = lens_confirmation_gate(direction, lens_reviews, symbol=symbol)
        if not lens_ok:
            if entry_blocks:
                return False, "entry blocked: " + " | ".join([*entry_blocks, lens_reason])
            return False, lens_reason
        by_key, _invalid_lens_keys = trade_intelligence.normalize_lens_reviews(direction, lens_reviews)
        timing_keys = (
            "LENS_TREND_PULLBACK", "LENS_BREAKOUT_RETEST",
            "LENS_MARKET_STRUCTURE_SHIFT",
        )
        timing_passes = [key for key in timing_keys if by_key[key]["passed"]]
        if direction == "SHORT":
            if not timing_passes:
                reasons = [str(by_key[key].get("reason") or key) for key in timing_keys]
                entry_blocks.append(
                    "entry location not confirmed: trend pullback, breakout retest, and structure shift failed"
                    + (" | " + "; ".join(reasons) if any(reasons) else "")
                )
        if entry_blocks:
            return False, "entry blocked: " + " | ".join(entry_blocks)
        confirmation_text = f" | {lens_reason}"
        if direction == "SHORT":
            timing_names = ", ".join(key.replace("LENS_", "").replace("_", " ") for key in timing_passes)
            confirmation_text += f" | entry setup={timing_names}"
    else:
        # Existing-position reversal can close risk; this path never authorizes
        # an opposite new entry. Fresh opens below always require LENS.
        confirmation_text = " | LENS bypassed for close-only reversal (no opposite entry)"
    return True, f"passed: ADX {adx:.1f}, volume {volume_ratio:.2f}x, RSI {rsi:.1f}, alignment {points}/3{confirmation_text}"



def local_entry_analysis_v22(direction, indicators, timeframes, lens_reviews):
    """Deterministic local entry verdict. WAIT/BLOCK never open a position.

    This is an execution-stage entry filter, not a probability estimator.
    The existing entry_gate remains the mandatory hard gate before this runs.
    """
    direction = str(direction or "").upper()
    expected = "BULLISH" if direction == "LONG" else "BEARISH"
    by_key, invalid_lens_keys = trade_intelligence.normalize_lens_reviews(direction, lens_reviews)
    lens_complete = set(by_key) == set(ENTRY_LENS_KEYS) and not invalid_lens_keys
    lens_passes = sum(1 for key in ENTRY_LENS_KEYS
                      if key in by_key and by_key[key]["passed"])
    quality = trade_intelligence.score_entry_quality(
        direction, indicators or {}, timeframes or {}, lens_reviews or []
    )
    try:
        quality_score = float(quality.get("score"))
        quality_score_valid = bool(np.isfinite(quality_score) and 0.0 <= quality_score <= 100.0)
    except (AttributeError, TypeError, ValueError, OverflowError):
        quality_score = 0.0
        quality_score_valid = False

    def ema200_aligned(frame):
        ctx = (timeframes or {}).get(frame) or {}
        try:
            close = float(ctx.get("close"))
            ema200 = float(ctx.get("ema200"))
            if not np.isfinite(close) or not np.isfinite(ema200) or ema200 <= 0:
                return None
            return close > ema200 if direction == "LONG" else close < ema200
        except (TypeError, ValueError):
            return None

    align_4h = ema200_aligned("4h")
    align_1d = ema200_aligned("1d")
    if direction not in ("LONG", "SHORT"):
        verdict, multiplier, reason = "BLOCK", 0.0, "unknown direction"
    elif not quality_score_valid:
        verdict, multiplier, reason = "BLOCK", 0.0, "invalid/non-finite entry quality score"
    elif not lens_complete or lens_passes < ENTRY_MIN_LENS_PASSES:
        detail = f"incomplete/insufficient direction-specific LENS packet ({lens_passes}/{len(ENTRY_LENS_KEYS)})"
        if invalid_lens_keys:
            detail += "; duplicate/invalid: " + ", ".join(sorted(invalid_lens_keys))
        verdict, multiplier, reason = "BLOCK", 0.0, detail
    elif quality_score < 55.0:
        verdict, multiplier, reason = "BLOCK", 0.0, (
            f"local quality {quality_score:.1f}/100 below minimum 55"
        )
    elif lens_passes == ENTRY_MIN_LENS_PASSES or quality_score < 65.0 or align_4h is not True:
        verdict, multiplier, reason = "WAIT", 0.0, (
            f"wait for stronger confirmation: LENS {lens_passes}/{len(ENTRY_LENS_KEYS)}, "
            f"quality {quality_score:.1f}/100, 4h EMA200 alignment={align_4h}; "
            "no position opened"
        )
    elif align_1d is True and lens_passes >= int(np.ceil(len(ENTRY_LENS_KEYS) * 2 / 3)) and quality_score >= 75.0:
        verdict, multiplier, reason = "APPROVE", 1.0, (
            f"full tier: 4h+1d EMA200 aligned, LENS {lens_passes}/{len(ENTRY_LENS_KEYS)}, "
            f"quality {quality_score:.1f}/100"
        )
    else:
        verdict, multiplier, reason = "APPROVE_REDUCED", 0.50, (
            f"reduced tier: 4h EMA200 aligned; 1d EMA200 alignment={align_1d}, "
            f"LENS {lens_passes}/{len(ENTRY_LENS_KEYS)}, quality {quality_score:.1f}/100"
        )

    return {
        "version": "LOCAL_ENTRY_ANALYSIS_V2.2",
        "decision": verdict,
        "size_multiplier": float(multiplier),
        "reason": reason,
        "quality_score": round(quality_score, 1),
        "quality_grade": quality.get("grade"),
        "lens_passes": int(lens_passes),
        "lens_complete": bool(lens_complete),
        "ema200_alignment": {"4h": align_4h, "1d": align_1d},
        "size_tiers": {"APPROVE": 1.0, "APPROVE_REDUCED": 0.5, "WAIT": 0.0, "BLOCK": 0.0},
        "note": "Sizing tiers are deterministic controls; quality_score is not a calibrated win probability.",
    }


def _decision_equity(con):
    """Chart telemetry only. Use one ticker snapshot for every open position."""
    quotes = _ticker_cache if time.time() - _ticker_cache_at <= 2 * TICKER_REFRESH_SECONDS else {}
    return portfolio_equity(con, quotes, require_quotes=True)


def portfolio_equity(con, price_map=None, *, require_quotes=False):
    """Mark PAPER equity conservatively; reject malformed live-position state."""
    portfolio_row = con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()
    if portfolio_row is None:
        raise RuntimeError("Portfolio equity unavailable: portfolio row missing")
    try:
        total = float(portfolio_row["cash"])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Portfolio equity unavailable: invalid cash: {exc}") from exc
    if not np.isfinite(total) or total < 0:
        raise ValueError("Portfolio equity unavailable: cash is non-finite or negative")

    quotes = price_map if isinstance(price_map, dict) else {}
    fee_rate = float(BYBIT_TAKER_FEE_RATE)
    if not np.isfinite(fee_rate) or not 0.0 <= fee_rate <= 0.05:
        raise ValueError("Portfolio equity unavailable: invalid taker fee configuration")

    hull_fee_rate = None
    rows = con.execute(
        "SELECT symbol,qty,entry,margin,entry_fee,direction,strategy_source FROM state WHERE qty>0"
    ).fetchall()
    for row in rows:
        symbol = str(row["symbol"] or "").strip().upper()
        try:
            qty = float(row["qty"])
            entry = float(row["entry"])
            margin = float(row["margin"] or 0.0)
            entry_fee = float(row["entry_fee"] or 0.0)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Portfolio equity unavailable: malformed open position {symbol}: {exc}") from exc
        direction = str(row["direction"] or "").strip().upper()
        if direction not in {"LONG", "SHORT"}:
            raise ValueError(f"Portfolio equity unavailable: invalid direction for {symbol}")
        if (not all(np.isfinite(v) for v in (qty, entry, margin, entry_fee))
                or qty <= 0 or entry <= 0 or margin < 0 or entry_fee < 0):
            raise ValueError(f"Portfolio equity unavailable: invalid qty/entry/margin/fee for {symbol}")

        if require_quotes and quotes.get(symbol) in (None, ""):
            return None  # The decision is valid, but no complete chart point is available.
        raw_mark = quotes.get(symbol, entry)
        if raw_mark in (None, ""):
            raw_mark = entry
        try:
            mark = float(raw_mark)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Portfolio equity unavailable: invalid mark price for {symbol}: {exc}") from exc
        if not np.isfinite(mark) or mark <= 0:
            raise ValueError(f"Portfolio equity unavailable: non-finite/non-positive mark price for {symbol}")

        sign = 1.0 if direction == "LONG" else -1.0
        gross = sign * qty * (mark-entry)
        position_fee_rate = fee_rate
        if str(row["strategy_source"] or "").upper() in strategy_forward.HULL_ALPHA_KEYS:
            if hull_fee_rate is None:
                hull_fee_rate = float(strategy_forward.load_config()["hull_fee_rate"])
            if not np.isfinite(hull_fee_rate) or not 0.0 <= hull_fee_rate <= 0.05:
                raise ValueError("Portfolio equity unavailable: invalid HULL taker fee configuration")
            position_fee_rate = hull_fee_rate
        estimated_exit_fee = qty * mark * position_fee_rate
        total += margin + gross - estimated_exit_fee
        if not np.isfinite(total):
            raise ValueError("Portfolio equity unavailable: calculated equity is non-finite")
    return total


def close_position(con, symbol, current_price, reason, fee_rate=None, slippage=None):
    """Atomically close one PAPER position and persist cash, trade, cooldown and state."""
    symbol = str(symbol or "").strip().upper()
    row = con.execute(
        "SELECT qty,entry,stop,target,margin,leverage,entry_fee,direction,initial_stop,tp_activated,entry_ts,"
        "entry_build_version,entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json,"
        "mfe_r,mae_r,mfe_pct,mae_pct,entry_quality_score,entry_quality_json,entry_regime,entry_rsi,portfolio_risk_pct_at_entry,"
        "exit_policy,exit_be_triggered,exit_trailing_active,exit_peak_price,exit_trough_price,"
        "strategy_source,strategy_timeframe,management_mode,initial_qty,initial_margin,partial_qty,"
        "partial_net_pnl_usdt,partial_entry_fee,partial_exit_fee,partial_exit_price,partial_exit_ts "
        "FROM state WHERE symbol=?", (symbol,)
    ).fetchone()
    if row is None:
        logging.warning("%s CLOSE IGNORED: state row missing (reason=%s)", symbol, reason)
        return 0.0
    strategy_source = str(row["strategy_source"] or "MAIN").strip().upper()
    hull_config = (
        strategy_forward.load_config()
        if strategy_source in strategy_forward.HULL_ALPHA_KEYS and (fee_rate is None or slippage is None)
        else None
    )
    fee_rate = float(
        fee_rate if fee_rate is not None else
        hull_config["hull_fee_rate"] if hull_config is not None else BYBIT_TAKER_FEE_RATE
    )
    slippage = float(
        slippage if slippage is not None else
        hull_config["hull_slippage"] if hull_config is not None else SLIPPAGE
    )

    try:
        qty = float(row["qty"] or 0.0)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid stored quantity: {exc}") from exc
    if not np.isfinite(qty) or qty < 0:
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid stored quantity")
    if qty == 0:
        logging.warning("%s CLOSE IGNORED: no active position (reason=%s)", symbol, reason)
        return 0.0

    risk_row = con.execute(
        "SELECT liquidation_price FROM position_risk WHERE symbol=?", (symbol,)
    ).fetchone()
    liquidation_price = None
    if risk_row is not None and risk_row["liquidation_price"] not in (None, ""):
        try:
            candidate_liq = float(risk_row["liquidation_price"])
            if np.isfinite(candidate_liq) and candidate_liq > 0:
                liquidation_price = candidate_liq
            else:
                logging.warning("%s CLOSE: ignoring invalid stored liquidation price", symbol)
        except (TypeError, ValueError, OverflowError):
            logging.warning("%s CLOSE: ignoring malformed stored liquidation price", symbol)

    try:
        entry = float(row["entry"])
        margin = float(row["margin"] or 0.0)
        lev = float(row["leverage"] or 1.0)
        entry_fee = float(row["entry_fee"] or 0.0)
        current_price = float(current_price)
        partial_qty = float(row["partial_qty"] or 0.0)
        partial_net = float(row["partial_net_pnl_usdt"] or 0.0)
        partial_entry_fee = float(row["partial_entry_fee"] or 0.0)
        partial_exit_fee = float(row["partial_exit_fee"] or 0.0)
        initial_qty = float(row["initial_qty"] or (qty + partial_qty))
        initial_margin = float(row["initial_margin"] or margin)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid position/price data: {exc}") from exc
    direction = str(row["direction"] or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid stored position direction {direction!r}")
    if (not all(np.isfinite(v) for v in (
                qty, entry, margin, lev, entry_fee, current_price, partial_qty, partial_net,
                partial_entry_fee, partial_exit_fee, initial_qty, initial_margin,
            ))
            or qty <= 0 or entry <= 0 or margin < 0 or lev <= 0
            or entry_fee < 0 or current_price <= 0 or partial_qty < 0
            or partial_entry_fee < 0 or partial_exit_fee < 0
            or initial_qty + max(1e-10, initial_qty * 1e-8) < qty + partial_qty
            or initial_margin + max(1e-10, initial_margin * 1e-8) < margin):
        raise ValueError(f"{symbol} CLOSE BLOCKED: non-finite/out-of-range position or exit price")
    if (not np.isfinite(slippage) or not 0.0 <= slippage <= 0.10
            or not np.isfinite(fee_rate) or not 0.0 <= fee_rate <= 0.05):
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid fee/slippage configuration")

    sign = 1 if direction == "LONG" else -1
    fill = current_price * (1-slippage if direction == "LONG" else 1+slippage)
    exit_fee = qty * fill * fee_rate
    gross = sign * qty * (fill-entry)
    pnl = partial_net + gross-entry_fee-exit_fee
    trade_qty = initial_qty
    trade_margin = initial_margin
    trade_entry_fee = entry_fee + partial_entry_fee
    trade_exit_fee = exit_fee + partial_exit_fee
    wallet_row = con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()
    if wallet_row is None:
        raise RuntimeError(f"{symbol} CLOSE BLOCKED: portfolio row missing")
    try:
        wallet = float(wallet_row["cash"])
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{symbol} CLOSE BLOCKED: invalid portfolio cash: {exc}") from exc
    wallet += margin + gross - exit_fee
    if not all(np.isfinite(v) for v in (fill, exit_fee, gross, pnl, wallet)):
        raise ValueError(f"{symbol} CLOSE BLOCKED: calculated exit accounting is non-finite")

    # Persist all closing effects together. A failure at any point must not leave
    # cash credited while the state remains open or the trade history is missing.
    savepoint = "paper_close_position_atomic"
    con.execute(f"SAVEPOINT {savepoint}")
    try:
        cash_update = con.execute("UPDATE portfolio SET cash=? WHERE id=1", (wallet,))
        if cash_update.rowcount != 1:
            raise RuntimeError("portfolio cash row missing during atomic close")

        def stored_flag(value, default=0):
            if value is None or value == "":
                return bool(default)
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, np.integer)) and int(value) in (0, 1):
                return bool(value)
            if isinstance(value, (float, np.floating)) and np.isfinite(value) and value in (0.0, 1.0):
                return bool(int(value))
            if isinstance(value, str) and value.strip().lower() in {"0", "1", "false", "true"}:
                return value.strip().lower() in {"1", "true"}
            return None

        tp_flag = stored_flag(row["tp_activated"])
        be_flag = stored_flag(row["exit_be_triggered"])
        trailing_flag = stored_flag(row["exit_trailing_active"])
        state_flags_valid = all(flag is not None for flag in (tp_flag, be_flag, trailing_flag))
        tp_activated = bool(tp_flag) if tp_flag is not None else False
        be_triggered = bool(be_flag) if be_flag is not None else False
        trailing_active = bool(trailing_flag) if trailing_flag is not None else False
        if not state_flags_valid:
            logging.warning("%s CLOSE: corrupt exit-state flags; recording exit_stage=UNKNOWN_STATE", symbol)
        exit_stage = (
            "UNKNOWN_STATE" if not state_flags_valid else
            "TRAILING" if trailing_active else
            "BREAKEVEN" if be_triggered else
            "INITIAL_SL" if row["exit_policy"] == EXIT_POLICY_THREE_STAGE else None
        )
        trade_columns = (
            "symbol,entry_ts,exit_ts,entry,exit,qty,pnl,reason,direction,entry_stop,initial_stop,"
            "target,margin,leverage,entry_fee,exit_fee,tp_activated,liquidation_price,"
            "entry_build_version,entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json,"
            "mfe_r,mae_r,mfe_pct,mae_pct,entry_quality_score,entry_quality_json,entry_regime,entry_rsi,"
            "portfolio_risk_pct_at_entry,exit_policy,exit_stage,exit_be_triggered,exit_trailing_active,"
            "exit_peak_price,exit_trough_price,strategy_source,strategy_timeframe,management_mode,"
            "initial_qty,initial_margin,partial_qty,partial_net_pnl_usdt,partial_entry_fee,"
            "partial_exit_fee,partial_exit_price,partial_exit_ts"
        )
        trade_values = (
            symbol,row["entry_ts"] or "",datetime.now(timezone.utc).isoformat(),entry,fill,trade_qty,pnl,reason,direction,
            row["stop"],row["initial_stop"],row["target"],trade_margin,lev,trade_entry_fee,trade_exit_fee,
            int(tp_activated),liquidation_price,row["entry_build_version"],row["entry_confidence"],
            row["entry_gate_reason"],row["entry_rationale"],row["entry_analysis_json"],row["mfe_r"],row["mae_r"],
            row["mfe_pct"],row["mae_pct"],row["entry_quality_score"],row["entry_quality_json"],row["entry_regime"],
            row["entry_rsi"],row["portfolio_risk_pct_at_entry"],row["exit_policy"],exit_stage,int(be_triggered),
            int(trailing_active),row["exit_peak_price"],row["exit_trough_price"],row["strategy_source"],
            row["strategy_timeframe"],row["management_mode"],trade_qty,trade_margin,partial_qty,partial_net,
            partial_entry_fee,partial_exit_fee,row["partial_exit_price"],row["partial_exit_ts"],
        )
        con.execute(
            f"INSERT INTO trades ({trade_columns}) VALUES ({','.join('?' for _ in trade_values)})",
            trade_values,
        )

        closed_at = datetime.now(timezone.utc)
        cooldown_until = closed_at + timedelta(minutes=30)
        con.execute("""INSERT INTO entry_cooldowns(symbol,closed_at,cooldown_until,close_reason,pnl)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(symbol) DO UPDATE SET
                       closed_at=excluded.closed_at,cooldown_until=excluded.cooldown_until,
                       close_reason=excluded.close_reason,pnl=excluded.pnl""",
                    (symbol, closed_at.isoformat(), cooldown_until.isoformat(), str(reason), float(pnl)))

        state_update = con.execute("""UPDATE state SET qty=0,entry=NULL,stop=NULL,target=NULL,margin=0,leverage=1,
            entry_fee=0,direction='LONG',initial_stop=NULL,tp_activated=0,entry_ts=NULL,entry_build_version=NULL,
            entry_confidence=NULL,entry_gate_reason=NULL,entry_rationale=NULL,entry_analysis_json=NULL,
            mfe_r=0,mae_r=0,mfe_pct=0,mae_pct=0,entry_quality_score=NULL,entry_quality_json=NULL,
            entry_regime=NULL,entry_rsi=NULL,portfolio_risk_pct_at_entry=NULL,exit_policy='LEGACY',
            exit_peak_price=NULL,exit_trough_price=NULL,exit_be_triggered=0,exit_trailing_active=0,
            exit_last_candle_open_ms=NULL,strategy_source='MAIN',strategy_timeframe=NULL,
            management_mode='LEGACY',initial_qty=NULL,initial_margin=NULL,partial_qty=0,
            partial_net_pnl_usdt=0,partial_entry_fee=0,partial_exit_fee=0,partial_exit_price=NULL,
            partial_exit_ts=NULL,strategy_atr=NULL WHERE symbol=? AND qty>0""", (symbol,))
        if state_update.rowcount != 1:
            raise RuntimeError("active state row missing during atomic close")
        con.execute("DELETE FROM position_risk WHERE symbol=?", (symbol,))
        con.execute(f"RELEASE SAVEPOINT {savepoint}")
        con.commit()
    except Exception:
        try:
            con.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            con.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            con.rollback()
        raise

    logging.info("%s CLOSE %s | net PnL=%+.4f USDT | wallet=%.2f",symbol,direction,pnl,wallet)
    return pnl


def calculate_post_tp_trailing_stop(direction, current_stop, reference_price, atr, multiplier=POST_TP_TRAIL_ATR):
    """Tighten a post-TP stop by ATR; never loosen the existing fee-adjusted breakeven stop."""
    direction = str(direction or "").strip().upper()
    try:
        current_stop = float(current_stop or 0.0)
        reference_price = float(reference_price)
        atr = float(atr)
        multiplier = float(multiplier)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid post-TP trailing-stop inputs: {exc}") from exc
    if (direction not in {"LONG", "SHORT"}
            or not all(np.isfinite(v) for v in (current_stop, reference_price, atr, multiplier))
            or current_stop < 0 or reference_price <= 0 or atr <= 0 or multiplier <= 0):
        raise ValueError("invalid/non-finite post-TP trailing-stop inputs")
    candidate = reference_price - multiplier * atr if direction == "LONG" else reference_price + multiplier * atr
    if current_stop <= 0:
        return candidate
    return max(current_stop, candidate) if direction == "LONG" else min(current_stop, candidate)

def calculate_three_stage_initial_stop(direction, entry_price):
    """Fixed 2% initial stop used by new three-stage PAPER positions."""
    direction = str(direction or "").strip().upper()
    entry_price = float(entry_price)
    if direction not in {"LONG", "SHORT"} or not np.isfinite(entry_price) or entry_price <= 0:
        raise ValueError("direction must be LONG/SHORT and entry price must be positive")
    return entry_price * (1.0 - EXIT_INITIAL_SL_PCT if direction == "LONG" else 1.0 + EXIT_INITIAL_SL_PCT)


def is_three_stage_exit_position(position):
    """Return True only for positions opened under the new 3-stage PAPER exit policy."""
    try:
        return str(position["exit_policy"] or "LEGACY").upper() == EXIT_POLICY_THREE_STAGE
    except (KeyError, TypeError, IndexError):
        return False


def three_stage_exit_step(direction, entry, current_stop, peak_price, trough_price,
                          be_triggered, trailing_active, candle):
    """Advance the 3-stage exit using one fully closed 15m candle.

    Crucial ordering: test the stop that was active BEFORE this candle first;
    only then update favorable extremes and ratchet BE/trailing for the next bar.
    If the newly tightened stop is already crossed by the candle close, close at
    that close (conservative closed-bar confirmation), never at a better stop fill.
    """
    direction = str(direction or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError("direction must be LONG or SHORT")
    entry = float(entry)
    stop = float(current_stop)
    op = float(candle["open"])
    high = float(candle["high"])
    low = float(candle["low"])
    close = float(candle["close"])
    if not all(np.isfinite(v) and v > 0 for v in (entry, stop, op, high, low, close)):
        raise ValueError("entry, stop and candle prices must be finite and positive")
    if high < low or high < max(op, close) or low > min(op, close):
        raise ValueError("invalid OHLC candle")

    try:
        peak = float(peak_price if peak_price not in (None, 0, "") else entry)
        trough = float(trough_price if trough_price not in (None, 0, "") else entry)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"invalid stored peak/trough state: {exc}") from exc
    if not all(np.isfinite(v) and v > 0 for v in (peak, trough)):
        raise ValueError("stored peak/trough must be finite and positive")

    def parse_exit_flag(value, name):
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, np.integer)) and int(value) in (0, 1):
            return bool(value)
        if isinstance(value, (float, np.floating)) and np.isfinite(value) and value in (0.0, 1.0):
            return bool(int(value))
        if isinstance(value, str) and value.strip().lower() in {"0", "1", "false", "true"}:
            return value.strip().lower() in {"1", "true"}
        raise ValueError(f"invalid stored {name} flag")

    be_done = parse_exit_flag(be_triggered, "breakeven")
    trail_on = parse_exit_flag(trailing_active, "trailing")
    if trail_on and not be_done:
        raise ValueError("trailing cannot be active before breakeven is armed")
    if direction == "LONG":
        if peak < entry or (not be_done and stop >= entry):
            raise ValueError("inconsistent LONG peak/stop/breakeven state")
    else:
        if trough > entry or (not be_done and stop <= entry):
            raise ValueError("inconsistent SHORT trough/stop/breakeven state")

    # 1) Existing SL is checked before any current-candle high/low can improve it.
    if direction == "LONG" and low <= stop:
        fill_ref = min(op, stop)  # gap-through gets the worse opening price
        stage = "TRAILING_STOP" if trail_on else "BREAKEVEN_STOP" if be_done else "INITIAL_STOP"
        return {"exit": True, "fill_reference": fill_ref, "reason": "THREE_STAGE_" + stage,
                "stage": stage, "stop": stop, "peak_price": peak, "trough_price": trough,
                "be_triggered": be_done, "trailing_active": trail_on, "changed": False}
    if direction == "SHORT" and high >= stop:
        fill_ref = max(op, stop)
        stage = "TRAILING_STOP" if trail_on else "BREAKEVEN_STOP" if be_done else "INITIAL_STOP"
        return {"exit": True, "fill_reference": fill_ref, "reason": "THREE_STAGE_" + stage,
                "stage": stage, "stop": stop, "peak_price": peak, "trough_price": trough,
                "be_triggered": be_done, "trailing_active": trail_on, "changed": False}

    # 2) Current fully closed candle may now update the favorable extreme.
    if direction == "LONG":
        peak = max(peak, high)
        favorable = (peak / entry) - 1.0
    else:
        trough = min(trough, low)
        favorable = (entry - trough) / entry

    old_stop = stop
    old_be = be_done
    old_trail = trail_on

    # 3) BE arms once at +1.0%; its fixed +0.15% buffer is never loosened.
    if not be_done and favorable + 1e-12 >= EXIT_BE_TRIGGER_PCT:
        be_stop = entry * (1.0 + EXIT_BE_BUFFER_PCT if direction == "LONG" else 1.0 - EXIT_BE_BUFFER_PCT)
        stop = max(stop, be_stop) if direction == "LONG" else min(stop, be_stop)
        be_done = True

    # 4) Trailing starts at +2.0%, follows peak/trough by 0.8%, only ratchets.
    if favorable + 1e-12 >= EXIT_TRAIL_TRIGGER_PCT:
        trail_on = True
    if trail_on:
        trail_stop = peak * (1.0 - EXIT_TRAIL_DISTANCE_PCT) if direction == "LONG" else trough * (1.0 + EXIT_TRAIL_DISTANCE_PCT)
        stop = max(stop, trail_stop) if direction == "LONG" else min(stop, trail_stop)

    changed = (abs(stop - old_stop) > max(abs(old_stop) * 1e-12, 1e-12)
               or be_done != old_be or trail_on != old_trail
               or peak != float(peak_price or entry) or trough != float(trough_price or entry))

    # 5) Closed-bar confirmation: if newly armed stop is already behind the close,
    # exit at the close (worse than the stop), avoiding same-bar optimistic fills.
    crossed_new_stop = (direction == "LONG" and close <= stop) or (direction == "SHORT" and close >= stop)
    if crossed_new_stop and changed:
        stage = "TRAILING_STOP" if trail_on else "BREAKEVEN_STOP" if be_done else "INITIAL_STOP"
        return {"exit": True, "fill_reference": close, "reason": "THREE_STAGE_CLOSED_BAR_" + stage,
                "stage": stage, "stop": stop, "peak_price": peak, "trough_price": trough,
                "be_triggered": be_done, "trailing_active": trail_on, "changed": True}

    stage = "TRAILING" if trail_on else "BREAKEVEN" if be_done else "INITIAL"
    return {"exit": False, "fill_reference": None, "reason": None, "stage": stage,
            "stop": stop, "peak_price": peak, "trough_price": trough,
            "be_triggered": be_done, "trailing_active": trail_on, "changed": changed}


def _candles_opened_at_or_after_entry(raw_candles, entry_ts):
    """Keep only candles that began no earlier than the position entry instant."""
    if raw_candles is None or raw_candles.empty:
        return raw_candles
    entry_time = pd.to_datetime(entry_ts, utc=True, errors="coerce")
    if pd.isna(entry_time):
        return raw_candles.iloc[0:0]
    open_time_ns = raw_candles["open_time"].astype("int64") * 1_000_000
    return raw_candles.loc[open_time_ns >= int(entry_time.value)]


def process_three_stage_exit_candles(con, symbol, position_row, raw_candles):
    """Process every unprocessed fully closed 15m candle for a managed position."""
    if not is_three_stage_exit_position(position_row) or float(position_row["qty"] or 0) <= 0:
        return {"closed": False, "processed": 0}
    last_open = position_row["exit_last_candle_open_ms"]
    if last_open is None:
        # Fail-safe: do not replay a possibly pre-entry candle. Begin from current latest bar.
        last_open = int(raw_candles.iloc[-1]["open_time"])
        con.execute("UPDATE state SET exit_last_candle_open_ms=? WHERE symbol=?", (last_open, symbol))
        con.commit()
        logging.warning("%s THREE-STAGE exit state lacked a candle watermark; initialized at latest closed candle", symbol)
        return {"closed": False, "processed": 0, "initialized": True}

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    post_entry = _candles_opened_at_or_after_entry(raw_candles, position_row["entry_ts"])
    eligible = post_entry[(post_entry["open_time"].astype("int64") > int(last_open)) &
                          (post_entry["close_time"].astype("int64") <= now_ms)].sort_values("open_time")
    processed = 0
    for candle in eligible.itertuples(index=False):
        c = {"open": float(candle.open), "high": float(candle.high),
             "low": float(candle.low), "close": float(candle.close)}
        row = load_position_state(con, symbol)
        if row is None or float(row["qty"] or 0) <= 0 or not is_three_stage_exit_position(row):
            break
        result = three_stage_exit_step(
            row["direction"], row["entry"], row["stop"], row["exit_peak_price"], row["exit_trough_price"],
            row["exit_be_triggered"], row["exit_trailing_active"], c
        )
        processed += 1
        candle_open_ms = int(candle.open_time)
        if result["exit"]:
            if result.get("changed"):
                con.execute("""UPDATE state SET stop=?,exit_peak_price=?,exit_trough_price=?,
                              exit_be_triggered=?,exit_trailing_active=?,exit_last_candle_open_ms=?
                              WHERE symbol=?""",
                            (result["stop"], result["peak_price"], result["trough_price"],
                             int(result["be_triggered"]), int(result["trailing_active"]), candle_open_ms, symbol))
                con.commit()
            close_position(con, symbol, float(result["fill_reference"]), result["reason"])
            logging.info("%s THREE-STAGE EXIT | %s | candle=%s | stop=%.10f | fill_reference=%.10f",
                         symbol, result["stage"], candle_open_ms, result["stop"], result["fill_reference"])
            return {"closed": True, "processed": processed, "result": result}

        con.execute("""UPDATE state SET stop=?,exit_peak_price=?,exit_trough_price=?,
                      exit_be_triggered=?,exit_trailing_active=?,exit_last_candle_open_ms=?
                      WHERE symbol=?""",
                    (result["stop"], result["peak_price"], result["trough_price"],
                     int(result["be_triggered"]), int(result["trailing_active"]), candle_open_ms, symbol))
        if result["changed"]:
            reason = (f"THREE-STAGE {result['stage']} | stop ratcheted to {result['stop']:.10f} | "
                      f"peak={result['peak_price']:.10f} trough={result['trough_price']:.10f}")
            eq = _decision_equity(con)
            con.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                        (datetime.now(timezone.utc).isoformat(), symbol, "UPDATE", 1.0, reason,
                         float(candle.close), float(result["stop"]), None, eq))
            logging.info("%s %s | new SL=%.10f | peak=%.10f trough=%.10f",
                         symbol, result["stage"], result["stop"], result["peak_price"], result["trough_price"])
        con.commit()
    return {"closed": False, "processed": processed}


def calculate_fixed_notional_sizing(position_notional, leverage, entry_price, fee_rate):
    """Keep market exposure fixed; leverage changes only initial margin and ROI base."""
    values = (float(position_notional), float(leverage), float(entry_price), float(fee_rate))
    notional, lev, entry, fee_pct = values
    if not all(np.isfinite(v) for v in values) or notional <= 0 or lev <= 0 or entry <= 0 or fee_pct < 0:
        raise ValueError("Invalid fixed-notional sizing inputs")
    margin = notional / lev
    qty = notional / entry
    entry_fee = notional * fee_pct
    return {"notional": notional, "margin": margin, "qty": qty, "entry_fee": entry_fee}


def calculate_equity_percentage_margin(equity, percentage):
    """Calculate the reserved MARGIN from the latest virtual account equity."""
    eq, pct = float(equity), float(percentage)
    if not np.isfinite(eq) or not np.isfinite(pct) or eq <= 0 or not (0.5 <= pct <= 100.0):
        raise ValueError("Invalid current equity / MARGIN percentage")
    return eq * pct / 100.0


def calculate_notional_from_margin(margin, leverage):
    """Position exposure equals reserved MARGIN multiplied by leverage."""
    m, lev = float(margin), float(leverage)
    if not np.isfinite(m) or not np.isfinite(lev) or m <= 0 or not (1.0 <= lev <= 10.0):
        raise ValueError("Invalid MARGIN / leverage inputs")
    return m * lev


def round_quantity_down_to_step(quantity, step):
    """Round quantity down to the Bybit linear contract qtyStep without float drift."""
    q, st = Decimal(str(quantity)), Decimal(str(step or 0))
    if st <= 0:
        return float(q)
    units = (q / st).to_integral_value(rounding=ROUND_DOWN)
    return float(units * st)


def _json_safe(value):
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "item"):
        try:
            return _json_safe(value.item())
        except Exception:
            pass
    return str(value)


def _mark_entry_block(decision, reason):
    """Attach the precise PAPER-entry rejection to the decision audit record."""
    reason = str(reason or "entry rejected")[:600]
    if isinstance(decision, dict):
        decision["_entry_block_reason"] = reason
        previous = str(decision.get("rationale") or "").strip()
        marker = "ENTRY BLOCK: " + reason
        if marker not in previous:
            decision["rationale"] = (previous + (" | " if previous else "") + marker)[:900]
    return False


def open_position(con, symbol, direction, price, last, decision, entry_gate_reason="", entry_context=None):
    entry_context = dict(entry_context or {})
    strategy_source = str(
        entry_context.get("strategy_source") or decision.get("strategy_source") or "MAIN"
    ).strip().upper()
    is_hull_entry = strategy_source in strategy_forward.HULL_ALPHA_KEYS
    entry_fee_rate = BYBIT_TAKER_FEE_RATE
    entry_slippage = SLIPPAGE
    if is_hull_entry:
        try:
            hull_config = strategy_forward.load_config()
            entry_fee_rate = float(hull_config["hull_fee_rate"])
            entry_slippage = float(hull_config["hull_slippage"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            return _mark_entry_block(decision, f"invalid HULL fee/slippage settings: {exc}")
    direction = str(direction or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        return _mark_entry_block(decision, f"invalid direction: {direction!r}")
    try:
        price = float(price)
    except (TypeError, ValueError, OverflowError):
        return _mark_entry_block(decision, "invalid entry price")
    if not np.isfinite(price) or price <= 0:
        return _mark_entry_block(decision, "entry price must be finite and positive")
    # Defence in depth: only symbols admitted by current Bybit crypto metadata may
    # create a fresh PAPER position. Existing positions are managed in the outer loop.
    if str(symbol or "").strip().upper() not in set(SYMBOLS):
        crypto_block_reason = "symbol is not in verified Bybit crypto-only universe"
        logging.info("%s ENTRY BLOCKED: %s", symbol, crypto_block_reason)
        return _mark_entry_block(decision, crypto_block_reason)
    wallet=float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"])
    if not np.isfinite(wallet) or wallet < 0:
        return _mark_entry_block(decision, "invalid/non-finite portfolio cash")
    existing_position = con.execute("SELECT qty FROM state WHERE symbol=?", (symbol,)).fetchone()
    if existing_position is None:
        return _mark_entry_block(decision, "missing state row for symbol; refusing to create incomplete position")
    try:
        existing_qty = float(existing_position["qty"] or 0.0)
    except (TypeError, ValueError, OverflowError):
        return _mark_entry_block(decision, "invalid existing position quantity")
    if not np.isfinite(existing_qty) or existing_qty < 0:
        return _mark_entry_block(decision, "non-finite/negative existing position quantity")
    if existing_qty > 0:
        return _mark_entry_block(decision, "symbol already has an open position; refusing to overwrite it")
    open_count=int(con.execute("SELECT COUNT(*) FROM state WHERE qty>0").fetchone()[0])
    if open_count >= MAX_OPEN_POSITIONS:
        reason = f"max open positions reached ({open_count}/{MAX_OPEN_POSITIONS})"
        logging.info("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    sign=1 if direction=="LONG" else -1
    if (not np.isfinite(entry_slippage) or not 0.0 <= entry_slippage < 1.0
            or not np.isfinite(entry_fee_rate) or not 0.0 <= entry_fee_rate <= 0.05):
        return _mark_entry_block(decision, "invalid configured fee/slippage")
    fill=price*(1+entry_slippage if sign==1 else 1-entry_slippage)
    if not np.isfinite(fill) or fill <= 0:
        return _mark_entry_block(decision, "calculated fill price is invalid")
    if NEW_ENTRY_EXIT_POLICY == EXIT_POLICY_THREE_STAGE:
        stop = calculate_three_stage_initial_stop(direction, fill)
        target = None  # This policy has no fixed take-profit.
    else:
        try:
            atr=float(getattr(last, "atr", None))
            stop_atr=float(decision.get("stop_atr") or 1.8)
            target_r=float(decision.get("target_r") or 2.0)
        except (TypeError, ValueError, OverflowError):
            return _mark_entry_block(decision, "invalid ATR/stop/target parameters")
        if not (np.isfinite(atr) and atr > 0 and np.isfinite(stop_atr) and stop_atr > 0
                and np.isfinite(target_r) and target_r > 0):
            return _mark_entry_block(decision, "non-finite or non-positive ATR/stop/target parameters")
        stop=fill-sign*stop_atr*atr
        target=fill+sign*abs(fill-stop)*target_r
    risk=abs(fill-stop)
    if not np.isfinite(stop) or stop <= 0 or not np.isfinite(risk) or risk <= 0:
        return _mark_entry_block(decision, "calculated stop/risk is invalid")
    if target is not None and (not np.isfinite(target) or target <= 0
            or (direction == "LONG" and target <= fill)
            or (direction == "SHORT" and target >= fill)):
        return _mark_entry_block(decision, "calculated target is invalid for trade direction")

    # Local specialist review and V2.2 entry decision are deterministic and make
    # no OpenAI/API calls. A main-bot entry_gate or a strategy-specific signal
    # filter has already passed at this point.
    indicators_for_quality = dict(entry_context.get("indicators") or {})
    timeframes_for_quality = dict(entry_context.get("timeframes") or {})
    lens_for_quality = list(entry_context.get("lens_reviews") or [])
    local_review = trade_intelligence.run_local_specialist_agents(
        direction, indicators_for_quality, timeframes_for_quality, lens_for_quality
    )
    quality = local_review.get("quality") or trade_intelligence.score_entry_quality(
        direction, indicators_for_quality, timeframes_for_quality, lens_for_quality
    )
    entry_regime = str(local_review.get("regime") or "UNKNOWN")
    entry_rsi = indicators_for_quality.get("rsi")
    if ENTRY_QUALITY_HARD_GATE and float(quality.get("score") or 0) < ENTRY_QUALITY_MIN_SCORE:
        reason = (f"Entry Quality {float(quality.get('score') or 0):.1f}/100 < configured "
                  f"{ENTRY_QUALITY_MIN_SCORE}; advisory score hard gate enabled")
        logging.info("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    entry_analysis = (
        {
            "version": "HULL_ALPHA_TREND",
            "decision": "APPROVE",
            "size_multiplier": 1.0,
            "reason": "HULL-specific signal filters passed; primary PAPER risk controls still apply.",
            "quality_score": round(float(quality.get("score") or 0.0), 1),
            "lens_passes": None,
        }
        if is_hull_entry
        else local_entry_analysis_v22(
            direction, indicators_for_quality, timeframes_for_quality, lens_for_quality
        )
    )
    execution_audit = dict(entry_context.get("execution") or {})
    execution_audit["paper_fill_price"] = float(fill)
    execution_audit["fee_rate"] = entry_fee_rate
    execution_audit["slippage"] = entry_slippage
    size_multiplier = float(entry_analysis.get("size_multiplier") or 0.0)
    analysis_decision = str(entry_analysis.get("decision") or "BLOCK").upper()
    if analysis_decision in {"WAIT", "BLOCK"} or not (0.0 < size_multiplier <= 1.0):
        analysis_reason = str(entry_analysis.get("reason") or "no valid entry approval")
        logging.info("%s ENTRY NOT OPENED by LOCAL ENTRY ANALYSIS V2.2 | decision=%s | %s",
                     symbol, analysis_decision, analysis_reason)
        audit_reason = (
            f"LOCAL_ENTRY_ANALYSIS_V2.2 {analysis_decision}: {analysis_reason}; "
            f"quality={entry_analysis.get('quality_score')}; "
            f"LENS={entry_analysis.get('lens_passes')}/{len(ENTRY_LENS_KEYS)}"
        )
        return _mark_entry_block(decision, audit_reason)

    try:
        base_margin_pct = float(decision.get("position_margin_pct", POSITION_MARGIN_PCT))
        position_leverage = float(decision.get("position_leverage", LEVERAGE))
    except (TypeError, ValueError, OverflowError):
        return _mark_entry_block(decision, "invalid position margin/leverage parameters")
    if (not np.isfinite(base_margin_pct) or not 0.5 <= base_margin_pct <= 100.0
            or not np.isfinite(position_leverage) or not 1.0 <= position_leverage <= 10.0):
        return _mark_entry_block(decision, "position margin/leverage parameters are out of range")

    # Main-bot entries retain their existing sizing; HULL entries use their
    # validated strategy margin while sharing the same PAPER wallet and risk gates.
    try:
        current_equity = portfolio_equity(con, _ticker_cache)
    except Exception as equity_error:
        return _mark_entry_block(decision, f"portfolio equity unavailable: {equity_error}")
    if not np.isfinite(current_equity) or current_equity <= 0:
        return _mark_entry_block(decision, "invalid/non-positive current portfolio equity")
    effective_margin_pct = base_margin_pct * size_multiplier
    target_margin = calculate_equity_percentage_margin(current_equity, effective_margin_pct)
    target_notional = calculate_notional_from_margin(target_margin, position_leverage)
    size_rules = _instrument_size_rules.get(symbol)
    if not isinstance(size_rules, dict):
        return _mark_entry_block(decision, "missing verified Bybit lot-size metadata")
    try:
        qty_step = float(size_rules.get("qty_step"))
        min_qty = float(size_rules.get("min_qty"))
        min_notional = float(size_rules.get("min_notional"))
        max_market_qty = float(size_rules.get("max_market_qty"))
    except (TypeError, ValueError, OverflowError):
        return _mark_entry_block(decision, "invalid verified Bybit lot-size metadata")
    if (not all(np.isfinite(v) for v in (qty_step, min_qty, min_notional, max_market_qty))
            or qty_step <= 0 or min_qty <= 0 or min_notional <= 0 or max_market_qty <= 0):
        return _mark_entry_block(decision, "non-finite/non-positive verified Bybit lot-size metadata")
    raw_qty = target_notional / fill
    qty = round_quantity_down_to_step(raw_qty, qty_step)
    notional = qty * fill
    if qty <= 0 or qty + 1e-12 < min_qty or notional + 1e-8 < min_notional:
        reason = (f"calculated qty/notional below Bybit minimum: qty={qty:.8f}, notional={notional:.4f}, "
                  f"min_notional={min_notional:.4f}, min_qty={min_qty:.8f}")
        logging.info("%s ENTRY BLOCKED: MARGIN %.2f%% of current equity %.2f = %.4f USDT; leverage %.1fx → target notional %.4f USDT; %s",
                     symbol, effective_margin_pct, current_equity, target_margin, position_leverage, target_notional, reason)
        return _mark_entry_block(decision, reason)
    if max_market_qty > 0 and qty > max_market_qty + 1e-12:
        reason = f"calculated qty {qty:.8f} exceeds Bybit max market qty {max_market_qty:.8f}"
        logging.info("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    sizing = calculate_fixed_notional_sizing(notional, position_leverage, fill, entry_fee_rate)
    notional, margin, qty, fee = sizing["notional"], sizing["margin"], sizing["qty"], sizing["entry_fee"]
    if qty<=0 or risk<=0 or margin+fee>wallet:
        reason = (f"insufficient free margin for notional {notional:.2f} USDT "
                  f"(margin {margin:.2f} + fee {fee:.4f}; free {wallet:.2f})")
        logging.info("%s: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    # Fail closed for new entries: require live Bybit Mark Price + public risk-limit tier.
    try:
        mark_for_risk = live_mark_price(symbol)
        risk_info = calculate_isolated_liquidation(
            symbol, direction, fill, qty, position_leverage, margin, mark_for_risk
        )
    except Exception as risk_error:
        reason = f"Bybit liquidation data unavailable: {risk_error}"
        logging.warning("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    if risk_info["liquidating"]:
        reason = "Mark Price is already at/past the calculated liquidation threshold"
        logging.warning("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    if risk_info["status"] == "TIER_ESTIMATE":
        reason = "liquidation tier could not be resolved exactly"
        logging.warning("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    if risk_info["max_leverage"] and position_leverage > risk_info["max_leverage"] + 1e-8:
        reason = f"{position_leverage:.1f}x exceeds Bybit tier max {risk_info['max_leverage']:.1f}x"
        logging.warning("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    if not liquidation_stop_is_safe(direction, stop, risk_info["liquidation_price"], fill):
        reason = (f"SL {stop:.10f} is too close to/beyond liquidation "
                  f"{risk_info['liquidation_price']:.10f} (required buffer {LIQUIDATION_STOP_BUFFER_PCT:.2f}%)")
        logging.warning("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    risk_allowed, risk_reason, risk_detail = trade_intelligence.portfolio_risk_gate(
        con, symbol, direction, qty, fill, stop, current_equity, MAX_PORTFOLIO_STOP_RISK_PCT
    )
    if not risk_allowed:
        logging.warning("%s ENTRY BLOCKED: %s", symbol, risk_reason)
        return _mark_entry_block(decision, risk_reason)
    # Finalize the local coordinator after the actual portfolio-risk calculation;
    # the persisted decision record reflects the real execution check.
    local_review.setdefault("agents", {})["Portfolio Risk"] = {
        "status": "PASS", "detail": risk_reason, "risk": risk_detail
    }
    local_review["coordinator"] = {
        "status": "APPROVED_FOR_PAPER_ENTRY",
        "note": "Local specialist reviews and deterministic entry/risk gates passed. No LLM/API call used."
    }
    savepoint = "paper_open_position_atomic"
    con.execute(f"SAVEPOINT {savepoint}")
    try:
        cash_update = con.execute("UPDATE portfolio SET cash=? WHERE id=1", (wallet-margin-fee,))
        if cash_update.rowcount != 1:
            raise RuntimeError("portfolio cash row missing during atomic entry")
        entry_ts = datetime.now(timezone.utc).isoformat()
        entry_confidence = float(decision.get("confidence", 0.0) or 0.0)
        entry_rationale = str(decision.get("rationale") or "")
        entry_payload = {
            "build_version": APP_VERSION,
            "strategy_source": strategy_source,
            "strategy_timeframe": entry_context.get("timeframe"),
            "symbol": symbol,
            "direction": direction,
            "confidence": entry_confidence,
            "rationale": entry_rationale,
            "entry_gate_reason": str(entry_gate_reason or ""),
            "execution": execution_audit,
            "timeframes": (entry_context or {}).get("timeframes", {}),
            "lens_reviews": (entry_context or {}).get("lens_reviews", []),
            "indicators": indicators_for_quality,
            "quality": quality,
            "local_entry_analysis": entry_analysis,
            "effective_margin_pct": effective_margin_pct,
            "regime": entry_regime,
            "local_agents": local_review.get("agents", {}),
            "coordinator": local_review.get("coordinator", {}),
            "portfolio_risk": risk_detail,
            "initial_stop": float(stop),
            "initial_target": float(target) if target is not None else None,
            "exit_policy": NEW_ENTRY_EXIT_POLICY,
            "exit_policy_parameters": ({"initial_sl_pct": EXIT_INITIAL_SL_PCT, "be_trigger_pct": EXIT_BE_TRIGGER_PCT,
                "be_buffer_pct": EXIT_BE_BUFFER_PCT, "trail_trigger_pct": EXIT_TRAIL_TRIGGER_PCT,
                "trail_distance_pct": EXIT_TRAIL_DISTANCE_PCT, "evaluation": "closed_15m_candles"}
                if NEW_ENTRY_EXIT_POLICY == EXIT_POLICY_THREE_STAGE else {"mode": "legacy"}),
            "target_r": float(decision.get("target_r") or 2.0),
            "stop_atr": float(decision.get("stop_atr") or 1.8),
            "analysis_mode": "LOCAL_RULES_NO_OPENAI_CALLS",
        }
        entry_analysis_json = json.dumps(_json_safe(entry_payload), ensure_ascii=False, separators=(",", ":"))
        quality_json = json.dumps(_json_safe(quality), ensure_ascii=False, separators=(",", ":"))
        state_update = con.execute(
            "UPDATE state SET qty=?,entry=?,stop=?,target=?,margin=?,leverage=?,entry_fee=?,direction=?,initial_stop=?,tp_activated=0,entry_ts=?,entry_build_version=?,entry_confidence=?,entry_gate_reason=?,entry_rationale=?,entry_analysis_json=?,mfe_r=0,mae_r=0,mfe_pct=0,mae_pct=0,entry_quality_score=?,entry_quality_json=?,entry_regime=?,entry_rsi=?,portfolio_risk_pct_at_entry=?,exit_policy=?,exit_peak_price=?,exit_trough_price=?,exit_be_triggered=0,exit_trailing_active=0,exit_last_candle_open_ms=?,strategy_source=?,strategy_timeframe=?,management_mode=?,initial_qty=?,initial_margin=?,partial_qty=0,partial_net_pnl_usdt=0,partial_entry_fee=0,partial_exit_fee=0,partial_exit_price=NULL,partial_exit_ts=NULL,strategy_atr=? WHERE symbol=? AND qty<=0",
            (qty,fill,stop,target,margin,position_leverage,fee,direction,stop,entry_ts,APP_VERSION,entry_confidence,
             str(entry_gate_reason or ""),entry_rationale,entry_analysis_json,float(quality.get("score") or 0),quality_json,
             entry_regime, float(entry_rsi) if entry_rsi is not None else None,
             float(risk_detail.get("risk_pct_equity") or 0), NEW_ENTRY_EXIT_POLICY, fill, fill,
             int((entry_context or {}).get("entry_candle_open_ms") or getattr(last, "open_time", 0) or 0) or None,
             strategy_source, str(entry_context.get("timeframe") or ""),
             str(decision.get("management_mode") or "LEGACY"), qty, margin,
             float(getattr(last, "atr", 0.0) or 0.0), symbol)
        )
        if state_update.rowcount != 1:
            raise RuntimeError("state row missing or position became active during atomic entry")
        # Keep portfolio, state, liquidation snapshot and specialist audit in one
        # transaction. A DB write error must not leave cash debited with no risk row.
        update_position_risk(con, symbol, risk_info, commit=False)
        for agent_name, review in (local_review.get("agents") or {}).items():
            con.execute(
                "INSERT INTO agent_reviews(ts,symbol,direction,agent_name,status,score,detail_json) VALUES(?,?,?,?,?,?,?)",
                (entry_ts, symbol, direction, agent_name, str(review.get("status") or "UNKNOWN"),
                 float(quality.get("score") or 0) if agent_name == "Entry Quality" else None,
                 json.dumps(_json_safe(review), ensure_ascii=False, separators=(",", ":")))
            )
        con.execute(f"RELEASE SAVEPOINT {savepoint}")
        con.commit()
    except Exception as persistence_error:
        try:
            con.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            con.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            con.rollback()
        reason = f"atomic PAPER entry persistence failed; no position committed: {type(persistence_error).__name__}: {persistence_error}"
        logging.exception("%s ENTRY BLOCKED: %s", symbol, reason)
        return _mark_entry_block(decision, reason)
    logging.info("%s OPEN %s | source=%s entry=%.8f qty=%.6f MARGIN=%.2f (%.2f%% current equity %.2f; analysis=%s x%.2f) notional=%.2f leverage=%.1fx SL=%.8f TP=%s EXIT=%s LIQ≈%.8f MARK=%.8f MMR=%.3f%% tier=%s",
        symbol,direction,strategy_source,fill,qty,margin,effective_margin_pct,current_equity,entry_analysis.get("decision"),size_multiplier,notional,position_leverage,stop,
        (f"{target:.8f}" if target is not None else "NONE"),NEW_ENTRY_EXIT_POLICY,
        risk_info["liquidation_price"],risk_info["mark_price"],risk_info["mmr"]*100,risk_info["risk_tier_id"])
    return True


HULL_MAIN_EXECUTION_LOCK = threading.RLock()


def _main_paper_connection():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=30000")
    return con


def hull_main_scan_state(strategy_key):
    strategy_key = str(strategy_key or "").strip().upper()
    if strategy_key not in strategy_forward.HULL_ALPHA_KEYS:
        raise ValueError(f"Unknown HULL strategy key: {strategy_key!r}")
    con = _main_paper_connection()
    try:
        latest = {
            str(row["symbol"]): str(row["candle_ts"])
            for row in con.execute(
                "SELECT symbol,MAX(candle_ts) candle_ts FROM hull_signal_log "
                "WHERE strategy_key=? GROUP BY symbol",
                (strategy_key,),
            )
        }
        open_symbols = [
            str(row["symbol"])
            for row in con.execute(
                "SELECT symbol FROM state WHERE strategy_source=? AND qty>0 ORDER BY symbol",
                (strategy_key,),
            )
        ]
        missing = {r[0] for r in con.execute(
            "SELECT symbol FROM hull_live_indicators WHERE strategy_key=? AND st_direction IS NULL",
            (strategy_key,))}
        return {"latest": latest, "open_symbols": open_symbols, "missing_st": missing}
    finally:
        con.close()


def restore_hull_time_stopped_main_position(symbol):
    """Undo a migrated HULL 15m time-stop close and restore its original PAPER state."""
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        raise ValueError("symbol is required")
    strategy_key = strategy_forward.HULL_ALPHA_15M_KEY
    cfg = strategy_forward.load_config()
    now = datetime.now(timezone.utc).isoformat()
    con = _main_paper_connection()
    with HULL_MAIN_EXECUTION_LOCK:
        try:
            trade = con.execute(
                "SELECT * FROM trades WHERE symbol=? AND reason='HULL_TIME_STOP' "
                "AND strategy_source=? ORDER BY id DESC LIMIT 1",
                (symbol, strategy_key),
            ).fetchone()
            if trade is None:
                previous = con.execute(
                    "SELECT closed_trade_id FROM hull_position_reopenings "
                    "WHERE symbol=? AND strategy_key=? ORDER BY reopened_at DESC LIMIT 1",
                    (symbol, strategy_key),
                ).fetchone()
                if previous is not None:
                    return {
                        "restored": False, "duplicate": True,
                        "trade_id": int(previous["closed_trade_id"]),
                    }
                raise RuntimeError(f"No closed HULL 15m time-stop trade exists for {symbol}.")
            trade = dict(trade)
            migration = con.execute(
                "SELECT * FROM hull_position_migrations WHERE symbol=? AND strategy_key=? "
                "AND main_entry_ts=? ORDER BY migrated_at DESC LIMIT 1",
                (symbol, strategy_key, trade["entry_ts"]),
            ).fetchone()
            if migration is None:
                raise RuntimeError(f"{symbol} HULL time-stop trade has no matching migration record.")
            closed_trade_id = int(trade["id"])
            if con.execute(
                "SELECT 1 FROM hull_position_reopenings WHERE closed_trade_id=?",
                (closed_trade_id,),
            ).fetchone():
                return {"restored": False, "duplicate": True, "trade_id": closed_trade_id}
            state = load_position_state(con, symbol)
            if state is None or float(state["qty"] or 0.0) > 0:
                raise RuntimeError(f"{symbol} already has an active PAPER position.")
            if trade["strategy_timeframe"] != "15m" or trade["direction"] not in {"LONG", "SHORT"}:
                raise ValueError(f"{symbol} closed trade is not a valid HULL 15m position.")
            if any(float(trade.get(key) or 0.0) != 0.0 for key in (
                "partial_qty", "partial_net_pnl_usdt", "partial_entry_fee", "partial_exit_fee",
            )):
                raise RuntimeError(f"{symbol} has partial-close accounting; refusing automatic restoration.")

            current_price = float(live_price(symbol))
            qty = float(trade["qty"])
            entry = float(trade["entry"])
            exit_price = float(trade["exit"])
            margin = float(trade["margin"])
            leverage = float(trade["leverage"])
            entry_fee = float(trade["entry_fee"] or 0.0)
            exit_fee = float(trade["exit_fee"] or 0.0)
            stop = float(trade["entry_stop"])
            sign = 1.0 if trade["direction"] == "LONG" else -1.0
            gross = sign * qty * (exit_price - entry)
            reversed_cash = margin + gross - exit_fee
            cash_row = con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()
            if cash_row is None:
                raise RuntimeError("Main PAPER portfolio cash row is missing.")
            new_cash = float(cash_row["cash"]) - reversed_cash
            if (not all(np.isfinite(value) for value in (
                qty, entry, exit_price, margin, leverage, entry_fee, exit_fee, stop,
                current_price, gross, reversed_cash, new_cash,
            )) or qty <= 0 or entry <= 0 or exit_price <= 0 or current_price <= 0 or margin <= 0
                    or leverage <= 0 or entry_fee < 0 or exit_fee < 0 or stop <= 0
                    or reversed_cash <= 0 or new_cash < 0):
                raise ValueError(f"{symbol} closed trade has invalid restoration accounting.")
            target = float(trade["target"])
            if not np.isfinite(target) or target <= 0:
                raise ValueError(f"{symbol} closed HULL position has no valid target.")
            stop_crossed = current_price <= stop if sign > 0 else current_price >= stop
            target_crossed = current_price >= target if sign > 0 else current_price <= target
            if stop_crossed or target_crossed:
                raise RuntimeError(
                    f"{symbol} cannot be restored: current price {current_price:.10g} "
                    f"has already crossed its original {'SL' if stop_crossed else 'TP'}."
                )

            migration = dict(migration)
            migration_snapshot = json.loads(migration["source_snapshot_json"])
            source_position = migration_snapshot.get("source_position") or {}
            signal_atr = (migration_snapshot.get("source_signal") or {}).get("atr")
            con.execute("BEGIN IMMEDIATE")
            if con.execute(
                "SELECT 1 FROM state WHERE symbol=? AND qty>0", (symbol,)
            ).fetchone():
                raise RuntimeError(f"{symbol} became active before restoration.")
            if _hull_main_capacity_reason(con, strategy_key, cfg):
                raise RuntimeError(f"HULL main PAPER capacity rejects restoration for {symbol}.")
            open_count = int(con.execute("SELECT COUNT(*) FROM state WHERE qty>0").fetchone()[0])
            if open_count >= MAX_OPEN_POSITIONS:
                raise RuntimeError("Main PAPER open-position limit rejects HULL restoration.")

            cash_update = con.execute("UPDATE portfolio SET cash=? WHERE id=1", (new_cash,))
            if cash_update.rowcount != 1:
                raise RuntimeError("Main PAPER wallet update failed during HULL restoration.")
            state_update = con.execute(
                """UPDATE state SET qty=?,entry=?,stop=?,target=?,margin=?,leverage=?,entry_fee=?,
                direction=?,initial_stop=?,tp_activated=?,entry_ts=?,entry_build_version=?,
                entry_confidence=?,entry_gate_reason=?,entry_rationale=?,entry_analysis_json=?,
                mfe_r=?,mae_r=?,mfe_pct=?,mae_pct=?,entry_quality_score=?,entry_quality_json=?,
                entry_regime=?,entry_rsi=?,portfolio_risk_pct_at_entry=?,exit_policy=?,
                exit_peak_price=?,exit_trough_price=?,exit_be_triggered=?,exit_trailing_active=?,
                exit_last_candle_open_ms=NULL,strategy_source=?,strategy_timeframe=?,management_mode=?,
                initial_qty=?,initial_margin=?,partial_qty=?,partial_net_pnl_usdt=?,
                partial_entry_fee=?,partial_exit_fee=?,partial_exit_price=?,partial_exit_ts=?,
                strategy_atr=? WHERE symbol=? AND qty<=0""",
                (qty, entry, stop, trade["target"], margin, leverage, entry_fee,
                 trade["direction"], trade["initial_stop"], trade["tp_activated"],
                 trade["entry_ts"], trade["entry_build_version"], trade["entry_confidence"],
                 trade["entry_gate_reason"], trade["entry_rationale"], trade["entry_analysis_json"],
                 trade["mfe_r"], trade["mae_r"], trade["mfe_pct"], trade["mae_pct"],
                 trade["entry_quality_score"], trade["entry_quality_json"], trade["entry_regime"],
                 trade["entry_rsi"], trade["portfolio_risk_pct_at_entry"], trade["exit_policy"],
                 trade["exit_peak_price"], trade["exit_trough_price"],
                 trade["exit_be_triggered"], trade["exit_trailing_active"], strategy_key, "15m",
                 trade["management_mode"], trade["initial_qty"] or qty,
                 trade["initial_margin"] or margin, trade["partial_qty"] or 0.0,
                 trade["partial_net_pnl_usdt"] or 0.0, trade["partial_entry_fee"] or 0.0,
                 trade["partial_exit_fee"] or 0.0, trade["partial_exit_price"],
                 trade["partial_exit_ts"], source_position.get("strategy_atr") or signal_atr,
                 symbol),
            )
            if state_update.rowcount != 1:
                raise RuntimeError(f"Main PAPER state restoration failed for {symbol}.")
            equity = portfolio_equity(con, {symbol: current_price})
            risk_allowed, risk_reason, _ = trade_intelligence.portfolio_risk_gate(
                con, symbol, trade["direction"], qty, entry, stop, equity,
                MAX_PORTFOLIO_STOP_RISK_PCT,
            )
            if not risk_allowed:
                raise RuntimeError(f"{symbol} restoration rejected by portfolio risk gate: {risk_reason}")
            snapshot = json.dumps(
                {"closed_trade": trade, "migration": migration_snapshot},
                ensure_ascii=False, separators=(",", ":"), default=str,
            )
            con.execute(
                "INSERT INTO hull_position_reopenings "
                "(closed_trade_id,strategy_key,symbol,reopened_at,reversed_cash,source_snapshot_json) "
                "VALUES(?,?,?,?,?,?)",
                (closed_trade_id, strategy_key, symbol, now, reversed_cash, snapshot),
            )
            deleted = con.execute(
                "DELETE FROM trades WHERE id=? AND reason='HULL_TIME_STOP'",
                (closed_trade_id,),
            )
            if deleted.rowcount != 1:
                raise RuntimeError(f"Could not reverse closed trade record {closed_trade_id}.")
            con.execute("DELETE FROM entry_cooldowns WHERE symbol=?", (symbol,))
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                (now, symbol, "HULL_RESTORED", 0.0,
                 f"Restored migrated HULL 15m position from HULL_TIME_STOP trade {closed_trade_id}; "
                 f"original entry {entry:.10g}, SL {stop:.10g}, TP {float(trade['target']):.10g}. "
                 "Close accounting reversed; no exchange order.",
                 entry, stop, trade["target"], _decision_equity(con)),
            )
            con.commit()
            logging.warning(
                "%s HULL 15m PAPER position restored from time-stop trade %d; reversed cash %.4f USDT",
                symbol, closed_trade_id, reversed_cash,
            )
            return {
                "restored": True, "duplicate": False, "trade_id": closed_trade_id,
                "symbol": symbol, "cash_reversed": reversed_cash,
            }
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def _hull_main_capacity_reason(con, strategy_key, config):
    equity = portfolio_equity(con)
    open_rows = con.execute(
        "SELECT COUNT(*) count,COALESCE(SUM(margin),0) margin "
        "FROM state WHERE qty>0 AND strategy_source IN (?,?)",
        tuple(strategy_forward.HULL_ALPHA_KEYS),
    ).fetchone()
    if int(open_rows["count"]) >= int(config["hull_max_open_positions"]):
        return "HULL main PAPER position limit reached."
    requested_margin_pct = float(
        config["hull_5m_margin_pct"]
        if strategy_key == strategy_forward.HULL_ALPHA_5M_KEY
        else config["hull_15m_margin_pct"]
    )
    requested_margin = equity * requested_margin_pct / 100.0
    margin_cap = equity * float(config["hull_max_total_margin_pct"]) / 100.0
    if float(open_rows["margin"]) + requested_margin > margin_cap + 1e-8:
        return "HULL main PAPER shared margin limit reached."
    return None


def _close_position_partial(con, symbol, trigger_price, fraction, reason, fee_rate, slippage):
    symbol = str(symbol or "").strip().upper()
    row = con.execute(
        "SELECT qty,entry,stop,target,margin,leverage,entry_fee,direction,tp_activated,"
        "partial_qty,partial_net_pnl_usdt,partial_entry_fee,partial_exit_fee "
        "FROM state WHERE symbol=?",
        (symbol,),
    ).fetchone()
    if row is None:
        raise RuntimeError(f"{symbol} partial close blocked: no active position")
    try:
        qty = float(row["qty"] or 0.0)
        entry = float(row["entry"])
        margin = float(row["margin"] or 0.0)
        entry_fee = float(row["entry_fee"] or 0.0)
        trigger_price = float(trigger_price)
        fraction = float(fraction)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{symbol} partial close blocked: invalid stored position/price: {exc}") from exc
    if (not all(np.isfinite(value) for value in (qty, entry, margin, entry_fee, trigger_price))
            or qty <= 0 or entry <= 0 or margin < 0 or entry_fee < 0 or trigger_price <= 0):
        raise ValueError(f"{symbol} partial close blocked: non-finite/out-of-range position or trigger price")
    if bool(row["tp_activated"]) or float(row["partial_qty"] or 0.0) > 0:
        return None
    if not np.isfinite(fraction) or not 0.0 < fraction < 1.0:
        raise ValueError("Partial close fraction must be between 0 and 1.")
    fee_rate = float(fee_rate)
    slippage = float(slippage)
    if (not np.isfinite(fee_rate) or not 0.0 <= fee_rate <= 0.05
            or not np.isfinite(slippage) or not 0.0 <= slippage <= 0.10):
        raise ValueError("Partial close fee/slippage settings are invalid.")
    direction = str(row["direction"] or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError(f"{symbol} partial close blocked: invalid direction {direction!r}")
    sign = 1 if direction == "LONG" else -1
    part_qty = qty * fraction
    fill = trigger_price * (1.0 - slippage if sign > 0 else 1.0 + slippage)
    gross = sign * part_qty * (fill - entry)
    exit_fee = part_qty * fill * fee_rate
    allocated_entry_fee = entry_fee * fraction
    partial_net = gross - allocated_entry_fee - exit_fee
    remaining_qty = qty - part_qty
    remaining_margin = margin * (1.0 - fraction)
    remaining_entry_fee = max(0.0, entry_fee - allocated_entry_fee)
    target = float(row["target"] or trigger_price)
    old_stop = float(row["stop"] or target)
    runner_stop = max(old_stop, target) if sign > 0 else min(old_stop, target)
    ts = datetime.now(timezone.utc).isoformat()
    wallet_row = con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()
    if wallet_row is None:
        raise RuntimeError("Partial close blocked: main PAPER portfolio row is missing.")
    wallet = float(wallet_row["cash"]) + margin * fraction + gross - exit_fee
    if not all(np.isfinite(v) for v in (
        fill, gross, exit_fee, partial_net, remaining_qty, remaining_margin, wallet
    )):
        raise ValueError(f"{symbol} partial close blocked: calculated values are non-finite.")
    savepoint = "paper_partial_close_atomic"
    con.execute(f"SAVEPOINT {savepoint}")
    try:
        cash_update = con.execute("UPDATE portfolio SET cash=? WHERE id=1", (wallet,))
        if cash_update.rowcount != 1:
            raise RuntimeError("Partial close blocked: main PAPER cash row is missing.")
        updated = con.execute(
            """UPDATE state SET qty=?,margin=?,entry_fee=?,partial_qty=partial_qty+?,
            partial_net_pnl_usdt=partial_net_pnl_usdt+?,partial_entry_fee=partial_entry_fee+?,
            partial_exit_fee=partial_exit_fee+?,partial_exit_price=?,partial_exit_ts=?,
            tp_activated=1,stop=? WHERE symbol=? AND qty>0 AND tp_activated=0""",
            (remaining_qty, remaining_margin, remaining_entry_fee, part_qty, partial_net,
             allocated_entry_fee, exit_fee, fill, ts, runner_stop, symbol),
        )
        if updated.rowcount != 1:
            raise RuntimeError("Position changed during atomic partial close.")
        equity = _decision_equity(con)
        con.execute(
            "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
            (ts, symbol, "UPDATE", 1.0, str(reason), float(trigger_price),
             runner_stop, row["target"], equity),
        )
        con.execute(f"RELEASE SAVEPOINT {savepoint}")
        con.commit()
    except Exception:
        try:
            con.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            con.execute(f"RELEASE SAVEPOINT {savepoint}")
        except Exception:
            con.rollback()
        raise
    logging.info(
        "%s HULL PARTIAL TP | qty=%.8f net=%+.4f remaining=%.8f stop=%.8f",
        symbol, part_qty, partial_net, remaining_qty, runner_stop,
    )
    return partial_net


def _manage_hull_main_position(con, strategy_key, symbol, candle_ts, ohlc, atr, config):
    row = load_position_state(con, symbol)
    if (row is None or float(row["qty"] or 0.0) <= 0
            or str(row["strategy_source"] or "") != strategy_key):
        return False
    direction = str(row["direction"] or "").strip().upper()
    if direction not in {"LONG", "SHORT"}:
        raise ValueError(f"{symbol} HULL position has invalid direction {direction!r}")
    sign = 1 if direction == "LONG" else -1
    high, low, close = (float(ohlc[name]) for name in ("high", "low", "close"))
    stop = float(row["stop"])
    target = float(row["target"]) if row["target"] is not None else None
    qty = float(row["qty"])
    tp_activated = bool(row["tp_activated"])
    stop_hit = low <= stop if sign > 0 else high >= stop
    if stop_hit:
        close_position(con, symbol, stop, "HULL_TRAILING_STOP" if tp_activated else "HULL_STOP_LOSS")
        return True

    target_hit = (
        not tp_activated and target is not None
        and (high >= target if sign > 0 else low <= target)
    )
    if target_hit:
        if (strategy_key == strategy_forward.HULL_ALPHA_15M_KEY
                and float(row["partial_qty"] or 0.0) <= 0.0):
            _close_position_partial(
                con, symbol, target, float(config["hull_15m_tp_fraction"]),
                f"HULL 15m TP120: closed {float(config['hull_15m_tp_fraction'])*100:.0f}% at target; runner stop locked.",
                float(config["hull_fee_rate"]), float(config["hull_slippage"]),
            )
            con.execute("UPDATE state SET exit_be_triggered=1 WHERE symbol=? AND qty>0", (symbol,))
            con.commit()
        else:
            entry = float(row["entry"])
            be_stop = _fee_adjusted_breakeven_stop(
                direction, entry, qty, float(row["entry_fee"] or 0.0),
                float(config["hull_fee_rate"]), float(config["hull_slippage"]),
            )
            new_stop = max(stop, be_stop) if sign > 0 else min(stop, be_stop)
            con.execute(
                "UPDATE state SET stop=?,tp_activated=1,exit_be_triggered=1 "
                "WHERE symbol=? AND qty>0 AND tp_activated=0",
                (new_stop, symbol),
            )
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), symbol, "UPDATE", 1.0,
                 f"HULL {row['strategy_timeframe']} target reached; fee-adjusted stop moved to breakeven.",
                 float(target), new_stop, target, _decision_equity(con)),
            )
            con.commit()
        return False

    if (strategy_key == strategy_forward.HULL_ALPHA_15M_KEY and not tp_activated
            and not bool(row["exit_be_triggered"])):
        breakeven_roi_pct = float(config["hull_15m_breakeven_roi_pct"])
        if breakeven_roi_pct > 0:
            leverage = float(row["leverage"])
            if not np.isfinite(leverage) or leverage <= 0:
                raise ValueError(f"{symbol} HULL 15m position has invalid leverage.")
            move_pct = breakeven_roi_pct / (100.0 * leverage)
            entry = float(row["entry"])
            trigger_price = entry * (1.0 + sign * move_pct)
            if not np.isfinite(trigger_price) or trigger_price <= 0:
                raise ValueError(f"{symbol} HULL 15m breakeven trigger price is invalid.")
            raw_favorable_extreme = row["exit_peak_price"] if sign > 0 else row["exit_trough_price"]
            favorable_extreme = entry if raw_favorable_extreme is None else float(raw_favorable_extreme)
            if not np.isfinite(favorable_extreme) or favorable_extreme <= 0:
                raise ValueError(f"{symbol} HULL 15m favorable extreme is invalid.")
            if sign > 0:
                trigger_hit = high >= trigger_price or favorable_extreme >= trigger_price
            else:
                trigger_hit = low <= trigger_price or favorable_extreme <= trigger_price
            if trigger_hit:
                be_stop = _fee_adjusted_breakeven_stop(
                    direction, float(row["entry"]), qty, float(row["entry_fee"] or 0.0),
                    float(config["hull_fee_rate"]), float(config["hull_slippage"]),
                )
                new_stop = max(stop, be_stop) if sign > 0 else min(stop, be_stop)
                con.execute(
                    "UPDATE state SET stop=?,exit_be_triggered=1 WHERE symbol=? AND qty>0",
                    (new_stop, symbol),
                )
                reason = (
                    f"HULL 15m +{breakeven_roi_pct:.1f}% MARGIN ROI reached; "
                    f"fee-adjusted breakeven stop moved to {new_stop:.10g}."
                )
                equity = _decision_equity(con)
                con.execute(
                    "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                    (datetime.now(timezone.utc).isoformat(), symbol, "UPDATE", 1.0,
                     reason, close, new_stop, target, equity),
                )
                con.commit()
                logging.info("%s %s", symbol, reason)
                close_through_new_stop = (
                    close <= new_stop if sign > 0 else close >= new_stop
                )
                if close_through_new_stop:
                    close_position(con, symbol, close, "HULL_BREAKEVEN_STOP")
                    return True
                stop = new_stop

    if tp_activated:
        trail_atr = float(config["hull_post_tp_trail_atr"])
        if strategy_key == strategy_forward.HULL_ALPHA_15M_KEY:
            extreme = (
                max(float(row["exit_peak_price"] or row["entry"]), high)
                if sign > 0
                else min(float(row["exit_trough_price"] or row["entry"]), low)
            )
            proposed = extreme - sign * trail_atr * atr
            if target is not None:
                proposed = max(target, proposed) if sign > 0 else min(target, proposed)
        else:
            proposed = close - sign * trail_atr * atr
        new_stop = max(stop, proposed) if sign > 0 else min(stop, proposed)
        step = max(atr * 0.05, abs(stop) * 1e-8)
        tightened = new_stop > stop + step if sign > 0 else new_stop < stop - step
        if tightened:
            con.execute(
                "UPDATE state SET stop=? WHERE symbol=? AND qty>0",
                (new_stop, symbol),
            )
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), symbol, "UPDATE", 1.0,
                 f"HULL post-TP ATR trail tightened to {new_stop:.10f} ({trail_atr:.2f} ATR).",
                 close, new_stop, target, _decision_equity(con)),
            )

    peak = max(float(row["exit_peak_price"] or row["entry"]), high)
    trough = min(float(row["exit_trough_price"] or row["entry"]), low)
    con.execute(
        "UPDATE state SET exit_peak_price=?,exit_trough_price=?,strategy_atr=? WHERE symbol=? AND qty>0",
        (peak, trough, atr, symbol),
    )
    max_hold_hours = float(
        config["hull_5m_max_hold_hours"]
        if strategy_key == strategy_forward.HULL_ALPHA_5M_KEY
        else config["hull_15m_max_hold_hours"]
    )
    entry_ts = datetime.fromisoformat(str(row["entry_ts"]).replace("Z", "+00:00"))
    current_ts = datetime.fromisoformat(str(candle_ts).replace("Z", "+00:00"))
    if max_hold_hours > 0 and (
        current_ts - entry_ts
    ).total_seconds() >= max_hold_hours * 3600.0:
        close_position(con, symbol, close, "HULL_TIME_STOP")
        return True
    return False


def _fee_adjusted_breakeven_stop(direction, entry, qty, entry_fee, fee_rate, slippage):
    if direction == "LONG":
        return (entry + entry_fee / qty) / ((1.0 - slippage) * (1.0 - fee_rate))
    if direction == "SHORT":
        return (entry - entry_fee / qty) / ((1.0 + slippage) * (1.0 + fee_rate))
    raise ValueError("direction must be LONG or SHORT.")


def process_hull_main_candle(strategy_key, symbol, candle_ts, ohlc, features, signal,
                             *, max_entry_delay_seconds=None):
    strategy_key = str(strategy_key or "").strip().upper()
    if strategy_key not in strategy_forward.HULL_ALPHA_KEYS:
        raise ValueError(f"Unknown HULL strategy key: {strategy_key!r}")
    timeframe = "5m" if strategy_key == strategy_forward.HULL_ALPHA_5M_KEY else "15m"
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        raise ValueError("symbol is required")
    ts = datetime.fromisoformat(str(candle_ts).replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
    clean_ohlc = {name: float(ohlc[name]) for name in ("open", "high", "low", "close")}
    atr = float(features["atr"])
    signal_close = clean_ohlc["close"]
    entry_price = float(features.get("entry_price") or signal_close)
    direction = str(signal.get("direction") or "").strip().upper()
    direction = direction if direction in {"LONG", "SHORT"} else ""
    if any(not np.isfinite(value) or value <= 0 for value in clean_ohlc.values()):
        raise ValueError(f"{timeframe} HULL OHLC must be finite and positive.")
    if not np.isfinite(atr) or atr <= 0 or not np.isfinite(entry_price) or entry_price <= 0:
        raise ValueError(f"{timeframe} HULL ATR and entry price must be finite and positive.")
    cfg = strategy_forward.load_config()
    strategy_cfg = strategy_forward._config_for_strategy(cfg, strategy_key)
    created_at = datetime.now(timezone.utc).isoformat()
    with HULL_MAIN_EXECUTION_LOCK:
        con = _main_paper_connection()
        try:
            inserted = con.execute(
                """INSERT OR IGNORE INTO hull_signal_log
                (strategy_key,timeframe,symbol,candle_ts,direction,passed,status,reason,
                 signal_close,entry_price,atr,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (strategy_key, timeframe, symbol, ts, direction or None,
                 int(bool(signal.get("passed"))), "PROCESSING",
                 str(signal.get("reason") or "")[:900], signal_close, entry_price, atr, created_at),
            )
            if inserted.rowcount != 1:
                con.rollback()
                return {"duplicate": True, "signal": bool(direction)}
            # Price retrieval and waiting for the portfolio/SQLite locks can
            # consume the remaining entry window after the initial age check.
            if direction and signal.get("passed") and max_entry_delay_seconds is not None:
                age = time.time() - datetime.fromisoformat(ts).timestamp()
                if age > max_entry_delay_seconds:
                    signal = dict(signal, passed=False, reason=(
                        f"Closed {timeframe} signal is stale ({age:.0f}s old; "
                        f"limit {max_entry_delay_seconds}s)."
                    ))
            live = signal.get("live_indicators")
            if live:
                con.execute(
                    """INSERT OR REPLACE INTO hull_live_indicators
                    (strategy_key,symbol,timeframe,candle_ts,hull_direction,hull,alpha_trend,
                     label,label_ts,confirmed,confirmed_ts,st_direction,st_value,st_label,st_label_ts)
                    VALUES(:strategy_key,:symbol,:timeframe,:candle_ts,:hull_direction,:hull,
                           :alpha_trend,:label,:label_ts,:confirmed,:confirmed_ts,
                           :st_direction,:st_value,:st_label,:st_label_ts)""",
                    {"st_direction": None, "st_value": None, "st_label": None, "st_label_ts": None,
                     **live, "strategy_key": strategy_key, "symbol": symbol, "timeframe": timeframe,
                     "candle_ts": ts},
                )
            con.execute(
                """INSERT OR REPLACE INTO hull_market_candles
                (strategy_key,symbol,candle_ts,open,high,low,close,atr)
                VALUES(?,?,?,?,?,?,?,?)""",
                (strategy_key, symbol, ts, clean_ohlc["open"], clean_ohlc["high"],
                 clean_ohlc["low"], signal_close, atr),
            )
            cutoff = (datetime.fromisoformat(ts) - timedelta(days=30)).isoformat()
            con.execute(
                "DELETE FROM hull_market_candles WHERE strategy_key=? AND symbol=? AND candle_ts<?",
                (strategy_key, symbol, cutoff),
            )
            state = load_position_state(con, symbol)
            had_hull_position = bool(
                state and float(state["qty"] or 0.0) > 0
                and str(state["strategy_source"] or "") == strategy_key
            )
            closed = _manage_hull_main_position(
                con, strategy_key, symbol, ts, clean_ohlc, atr, cfg
            ) if had_hull_position else False
            status = "NO_SIGNAL"
            reason = str(signal.get("reason") or "No confirmed HULL signal.")[:900]
            opened = False
            if direction and had_hull_position:
                status = "POSITION_CLOSED_NO_REENTRY" if closed else "POSITION_MANAGED"
                reason = "Existing HULL position managed; no same-symbol re-entry on this candle."
            elif direction and not bool(signal.get("passed")):
                status = "HULL_FILTERED"
            elif direction and bool(signal.get("passed")):
                status = "BLOCKED"
                if not cfg["enabled"].get(strategy_key, True):
                    reason = "HULL strategy is disabled."
                else:
                    blockers = entry_execution_block_reasons(con, symbol, now_utc=ts)
                    capacity_reason = _hull_main_capacity_reason(con, strategy_key, cfg)
                    if capacity_reason:
                        blockers.append(capacity_reason)
                    if blockers:
                        reason = " | ".join(blockers)
                    else:
                        sign = 1 if direction == "LONG" else -1
                        margin_pct = float(strategy_cfg["margin_pct"])
                        leverage = float(strategy_cfg["leverage"])
                        stop_atr = float(strategy_cfg["stop_atr"])
                        stop_move = stop_atr * atr
                        fill = entry_price * (
                            1.0 + float(cfg["hull_slippage"])
                            if sign > 0 else 1.0 - float(cfg["hull_slippage"])
                        )
                        stop_pct = stop_move / fill * 100.0
                        if stop_pct > float(cfg["hull_max_stop_price_pct"]):
                            reason = (
                                f"HULL stop width {stop_pct:.2f}% exceeds configured "
                                f"{float(cfg['hull_max_stop_price_pct']):.2f}% limit."
                            )
                        else:
                            if strategy_key == strategy_forward.HULL_ALPHA_15M_KEY:
                                target_price = strategy_forward._fixed_roi_target_price(
                                    fill, direction, leverage, float(cfg["hull_fee_rate"]),
                                    float(cfg["hull_slippage"]), float(cfg["hull_15m_tp_roi_pct"]),
                                )
                                target_r = abs(target_price - fill) / stop_move
                                management_mode = "TP_ROI_PARTIAL_TRAIL"
                            else:
                                target_r = float(cfg["hull_5m_target_r"])
                                management_mode = "FULL_TRAIL"
                            decision = {
                                "action": "BUY" if direction == "LONG" else "SELL",
                                "confidence": 0.0,
                                "rationale": f"HULL + AlphaTrend {timeframe}: {signal.get('reason') or 'confirmed signal'}",
                                "stop_atr": stop_atr,
                                "target_r": target_r,
                                "position_margin_pct": margin_pct,
                                "position_leverage": leverage,
                                "management_mode": management_mode,
                                "strategy_source": strategy_key,
                            }
                            indicators = {
                                "close": signal_close,
                                "atr": atr,
                                "rsi": features.get("rsi"),
                                "adx": features.get("adx"),
                                "volume_ratio": features.get("volume_ratio"),
                                "ema20_distance_pct": features.get("ema20_distance_pct"),
                                "hull_direction": signal.get("hull_direction"),
                            }
                            context = {
                                "strategy_source": strategy_key,
                                "timeframe": timeframe,
                                "timeframes": signal.get("timeframe_trends") or {},
                                "lens_reviews": [],
                                "indicators": indicators,
                                "execution": {
                                    "reference": "BYBIT_LAST_PRICE",
                                    "signal_close": signal_close,
                                    "reference_price": entry_price,
                                    "fee_rate": float(cfg["hull_fee_rate"]),
                                    "slippage": float(cfg["hull_slippage"]),
                                },
                            }
                            con.execute(
                                "INSERT OR IGNORE INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee) "
                                "VALUES (?,0,0,NULL,NULL,NULL,NULL,0,1,0)",
                                (symbol,),
                            )
                            opened = open_position(
                                con, symbol, direction, entry_price,
                                SimpleNamespace(atr=atr, open_time=0), decision,
                                entry_gate_reason=f"HULL {timeframe} filters passed: {signal.get('reason') or ''}",
                                entry_context=context,
                            )
                            if opened:
                                status = "OPENED"
                                reason = decision["rationale"]
                            else:
                                status = "BLOCKED"
                                reason = str(decision.get("_entry_block_reason") or "Main PAPER risk control blocked entry.")
            con.execute(
                "UPDATE hull_signal_log SET status=?,reason=?,passed=? WHERE id=?",
                (status, reason[:900], int(bool(signal.get("passed"))), inserted.lastrowid),
            )
            if direction:
                action = "BUY" if direction == "LONG" else "SELL"
                gate_passed = int(opened)
                rationale = f"HULL {timeframe} {status}: {reason}"[:900]
                equity = _decision_equity(con)
                con.execute(
                    """INSERT INTO market_snapshots
                    (ts,symbol,price,rsi,adx,atr,volume_ratio,action,confidence,gate_passed,
                     gate_reason,position_direction,rationale)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (created_at, symbol, entry_price, features.get("rsi"), features.get("adx"),
                     atr, features.get("volume_ratio"), action, 0.0, gate_passed,
                     reason[:600], direction if opened else None, rationale),
                )
                con.execute(
                    "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                    (created_at, symbol, action, 0.0, rationale, entry_price,
                     None, None, equity),
                )
            con.commit()
            return {
                "duplicate": False, "signal": bool(direction), "status": status,
                "opened": opened, "reason": reason,
            }
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def migrate_hull_forward_positions_to_main(con):
    """Move existing HULL Forward positions into the shared main PAPER wallet once."""
    forward_con = strategy_forward._db()
    migrated_ids = []
    now = datetime.now(timezone.utc).isoformat()
    try:
        source_rows = forward_con.execute(
            "SELECT * FROM strategy_positions WHERE strategy_key IN (?,?) AND status='OPEN' ORDER BY id",
            (strategy_forward.HULL_ALPHA_5M_KEY, strategy_forward.HULL_ALPHA_15M_KEY),
        ).fetchall()
        if not source_rows:
            return 0
        cfg = strategy_forward.load_config()
        already = {
            int(row["forward_position_id"])
            for row in con.execute("SELECT forward_position_id FROM hull_position_migrations")
        }
        already_open_ids = [int(row["id"]) for row in source_rows if int(row["id"]) in already]
        pending = [row for row in source_rows if int(row["id"]) not in already]
        if not pending:
            if already_open_ids:
                placeholders = ",".join("?" for _ in already_open_ids)
                forward_con.execute("BEGIN IMMEDIATE")
                forward_con.execute(
                    f"UPDATE strategy_positions SET status='MIGRATED_TO_MAIN' "
                    f"WHERE id IN ({placeholders}) AND status='OPEN'",
                    already_open_ids,
                )
                for row in source_rows:
                    if int(row["id"]) in already_open_ids:
                        forward_con.execute(
                            "INSERT INTO strategy_events(strategy_key,symbol,position_id,ts,event,detail,price) "
                            "VALUES(?,?,?,?,?,?,?)",
                            (row["strategy_key"], row["symbol"], int(row["id"]), now,
                             "MIGRATED_TO_MAIN", "Moved to the shared main PAPER portfolio; not a Forward position.",
                             float(row["entry_price"])),
                        )
                forward_con.commit()
            return 0
        current_open = int(con.execute("SELECT COUNT(*) FROM state WHERE qty>0").fetchone()[0])
        if current_open + len(pending) > MAX_OPEN_POSITIONS:
            raise RuntimeError(
                f"Cannot migrate HULL positions: main PAPER limit would be "
                f"{current_open + len(pending)}/{MAX_OPEN_POSITIONS}."
            )
        if len(pending) > int(cfg["hull_max_open_positions"]):
            raise RuntimeError(
                "Cannot migrate HULL positions: their count exceeds the configured HULL main PAPER limit."
            )
        main_equity = portfolio_equity(con)
        hull_usage = con.execute(
            "SELECT COUNT(*) count,COALESCE(SUM(margin),0) margin FROM state "
            "WHERE qty>0 AND strategy_source IN (?,?)",
            (strategy_forward.HULL_ALPHA_5M_KEY, strategy_forward.HULL_ALPHA_15M_KEY),
        ).fetchone()
        if int(hull_usage["count"]) + len(pending) > int(cfg["hull_max_open_positions"]):
            raise RuntimeError(
                "Cannot migrate HULL positions: existing and migrated positions would exceed the configured HULL limit."
            )
        used_hull_margin = float(hull_usage["margin"] or 0.0)
        added_margin = sum(float(row["margin"] or 0.0) for row in pending)
        margin_cap = main_equity * float(cfg["hull_max_total_margin_pct"]) / 100.0
        if used_hull_margin + added_margin > margin_cap + 1e-8:
            raise RuntimeError(
                f"Cannot migrate HULL positions: MARGIN {used_hull_margin + added_margin:.2f} "
                f"exceeds the configured {margin_cap:.2f} USDT HULL cap."
            )
        wallet = float(con.execute("SELECT cash FROM portfolio WHERE id=1").fetchone()["cash"])
        required_cash = sum(
            float(row["margin"] or 0.0) + float(row["entry_fee"] or 0.0)
            - float(row["partial_net_pnl_usdt"] or 0.0)
            for row in pending
        )
        if not np.isfinite(required_cash) or wallet + 1e-8 < required_cash:
            raise RuntimeError(
                f"Cannot migrate HULL positions: main PAPER free cash {wallet:.2f} "
                f"is below the required {required_cash:.2f} USDT."
            )
        con.execute("BEGIN EXCLUSIVE")
        for source in pending:
            strategy_key = str(source["strategy_key"])
            timeframe = "5m" if strategy_key == strategy_forward.HULL_ALPHA_5M_KEY else "15m"
            symbol = str(source["symbol"]).strip().upper()
            direction = str(source["direction"]).strip().upper()
            qty = float(source["qty"])
            entry = float(source["entry_price"])
            margin = float(source["margin"] or 0.0)
            leverage = float(source["leverage"])
            entry_fee = float(source["entry_fee"] or 0.0)
            stop = float(source["stop"])
            initial_stop = float(source["initial_stop"])
            target = float(source["target"]) if source["target"] is not None else None
            partial_qty = float(source["partial_qty"] or 0.0)
            partial_net = float(source["partial_net_pnl_usdt"] or 0.0)
            partial_exit_fee = float(source["partial_exit_fee"] or 0.0)
            initial_qty = float(source["initial_qty"] or (qty + partial_qty))
            initial_margin = float(source["initial_margin"] or margin)
            if (direction not in {"LONG", "SHORT"}
                    or not all(np.isfinite(value) for value in (
                        qty, entry, margin, leverage, entry_fee, stop, initial_stop,
                        partial_qty, partial_net, partial_exit_fee, initial_qty, initial_margin,
                    ))
                    or qty <= 0 or entry <= 0 or margin < 0 or leverage <= 0
                    or entry_fee < 0 or partial_qty < 0 or partial_exit_fee < 0
                    or initial_qty + max(1e-10, initial_qty * 1e-8) < qty + partial_qty
                    or initial_margin + max(1e-10, initial_margin * 1e-8) < margin):
                raise ValueError(f"Cannot migrate malformed HULL position {source['id']} ({symbol}).")
            if symbol not in set(SYMBOLS):
                raise RuntimeError(
                    f"Cannot migrate HULL position {source['id']}: {symbol} is not in the verified Bybit universe."
                )
            con.execute(
                "INSERT OR IGNORE INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee) "
                "VALUES (?,0,0,NULL,NULL,NULL,NULL,0,1,0)",
                (symbol,),
            )
            current_state = con.execute(
                "SELECT qty FROM state WHERE symbol=?",
                (symbol,),
            ).fetchone()
            if current_state is None or float(current_state["qty"] or 0.0) > 0:
                raise RuntimeError(
                    f"Cannot migrate HULL position {source['id']}: {symbol} already has a main PAPER position."
                )
            signal_row = forward_con.execute(
                "SELECT candle_ts,reason,rsi,adx,volume_ratio,atr,ema20_distance_pct "
                "FROM strategy_signals WHERE position_id=? ORDER BY id DESC LIMIT 1",
                (int(source["id"]),),
            ).fetchone()
            source_snapshot = {
                "origin": "Forward PAPER",
                "forward_position_id": int(source["id"]),
                "strategy_key": strategy_key,
                "timeframe": timeframe,
                "management_mode": str(source["management_mode"] or ""),
                "source_signal": dict(signal_row) if signal_row else None,
                "source_position": dict(source),
            }
            source_json = json.dumps(source_snapshot, ensure_ascii=False, separators=(",", ":"))
            reason = (
                f"Migrated from HULL {timeframe} Forward PAPER position "
                f"{int(source['id'])}; now managed by the shared main PAPER portfolio."
            )
            entry_ts = str(source["entry_ts"])
            entry_rationale = str(signal_row["reason"] if signal_row else reason)
            original_entry_fee = (
                entry_fee * initial_qty / qty if partial_qty > 0 and qty > 0 else entry_fee
            )
            partial_entry_fee = max(0.0, original_entry_fee - entry_fee)
            wallet -= margin + entry_fee
            wallet += partial_net
            wallet_update = con.execute("UPDATE portfolio SET cash=? WHERE id=1", (wallet,))
            if wallet_update.rowcount != 1:
                raise RuntimeError("Cannot migrate HULL position: main PAPER cash row is missing.")
            state_update = con.execute(
                """UPDATE state SET qty=?,entry=?,stop=?,target=?,margin=?,leverage=?,entry_fee=?,
                direction=?,initial_stop=?,tp_activated=?,entry_ts=?,entry_build_version=?,
                entry_confidence=0,entry_gate_reason=?,entry_rationale=?,entry_analysis_json=?,
                entry_regime='HULL_ALPHA_TREND',entry_rsi=?,portfolio_risk_pct_at_entry=?,
                exit_policy='LEGACY',exit_peak_price=?,exit_trough_price=?,exit_be_triggered=0,
                exit_trailing_active=?,strategy_source=?,strategy_timeframe=?,management_mode=?,
                initial_qty=?,initial_margin=?,partial_qty=?,partial_net_pnl_usdt=?,
                partial_entry_fee=?,partial_exit_fee=?,partial_exit_price=?,partial_exit_ts=?,
                strategy_atr=? WHERE symbol=? AND qty<=0""",
                (qty, entry, stop, target, margin, leverage, entry_fee, direction, initial_stop,
                 int(bool(source["tp_activated"])), entry_ts, APP_VERSION, reason,
                 entry_rationale[:900], source_json, signal_row["rsi"] if signal_row else None,
                 abs(entry - stop) * qty / max(main_equity, 1e-12) * 100.0,
                 float(source["highest_price"] or entry), float(source["lowest_price"] or entry),
                 int(bool(source["tp_activated"])), strategy_key, timeframe,
                 "TP_ROI_PARTIAL_TRAIL" if timeframe == "15m" else "FULL_TRAIL",
                 initial_qty, initial_margin, partial_qty, partial_net, partial_entry_fee,
                 partial_exit_fee, source["partial_exit_price"], source["partial_exit_ts"],
                 float(signal_row["atr"] or 0.0) if signal_row else None, symbol),
            )
            if state_update.rowcount != 1:
                raise RuntimeError(f"Main PAPER state update failed for {symbol}.")
            risk_allowed, risk_reason, risk_detail = trade_intelligence.portfolio_risk_gate(
                con, symbol, direction, qty, entry, stop,
                portfolio_equity(con), MAX_PORTFOLIO_STOP_RISK_PCT,
            )
            if not risk_allowed:
                raise RuntimeError(
                    f"Cannot migrate {symbol}: main portfolio risk gate rejected the position: {risk_reason}"
                )
            con.execute(
                "UPDATE state SET portfolio_risk_pct_at_entry=? WHERE symbol=?",
                (float(risk_detail.get("risk_pct_equity") or 0.0), symbol),
            )
            con.execute(
                "INSERT INTO hull_position_migrations "
                "(forward_position_id,strategy_key,symbol,main_entry_ts,migrated_at,source_snapshot_json) "
                "VALUES(?,?,?,?,?,?)",
                (int(source["id"]), strategy_key, symbol, entry_ts, now, source_json),
            )
            equity = _decision_equity(con)
            con.execute(
                "INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                (now, symbol, "HULL_MIGRATED", 0.0, reason, entry, stop, target, equity),
            )
            migrated_ids.append(int(source["id"]))
        con.commit()
        forward_ids_to_mark = already_open_ids + migrated_ids
        if forward_ids_to_mark:
            placeholders = ",".join("?" for _ in forward_ids_to_mark)
            forward_con.execute("BEGIN IMMEDIATE")
            forward_con.execute(
                f"UPDATE strategy_positions SET status='MIGRATED_TO_MAIN' "
                f"WHERE id IN ({placeholders}) AND status='OPEN'",
                forward_ids_to_mark,
            )
            for row in source_rows:
                if int(row["id"]) in forward_ids_to_mark:
                    forward_con.execute(
                        "INSERT INTO strategy_events(strategy_key,symbol,position_id,ts,event,detail,price) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (row["strategy_key"], row["symbol"], int(row["id"]), now,
                         "MIGRATED_TO_MAIN", "Moved to the shared main PAPER portfolio; not a Forward position.",
                         float(row["entry_price"])),
                    )
            forward_con.commit()
        return len(migrated_ids)
    except Exception:
        con.rollback()
        forward_con.rollback()
        raise
    finally:
        forward_con.close()


def should_call_ai(last, has_position):
    """Low-cost candidate filter. AI decides; this gate must not demand a perfect setup."""
    if has_position:
        return True, "open position requires AI management"
    price=float(last.close); atr=max(float(last.atr),1e-12)
    rsi=float(last.rsi); adx=float(last.adx); macd=float(last.macd_hist)
    ema20=float(last.ema20); ema50=float(last.ema50)
    volume_ratio=float(last.volume)/max(float(last.vol_sma20),1e-12)
    support_gap=(price-float(last.support_20))/atr
    resistance_gap=(float(last.resistance_20)-price)/atr

    # 2-of-3 allows early trend transitions where one indicator still lags.
    long_points = sum((price > ema20, ema20 > ema50, macd > 0))
    short_points = sum((price < ema20, ema20 < ema50, macd < 0))
    # Avoid only truly exhausted moves and the immediate vicinity of an opposing level.
    long_level_ok = resistance_gap < 0 or resistance_gap >= 0.25
    short_level_ok = support_gap < 0 or support_gap >= 0.25
    long_candidate = (long_points >= 2 and 25 < rsi < 75 and adx >= 10
                      and volume_ratio >= 0.20 and long_level_ok)
    short_candidate = (short_points >= 2 and 25 < rsi < 75 and adx >= 10
                       and volume_ratio >= 0.20 and short_level_ok)
    if long_candidate or short_candidate:
        side = "LONG" if long_candidate and not short_candidate else "SHORT" if short_candidate and not long_candidate else "BOTH-SIDES"
        return True, f"candidate {side}: 2-of-3 EMA/MACD alignment, ADX {adx:.1f}, volume {volume_ratio:.2f}x"
    reasons=[]
    if adx < 10: reasons.append(f"ADX {adx:.1f}<10")
    if volume_ratio < 0.20: reasons.append(f"volume {volume_ratio:.2f}x<0.20x")
    if not long_level_ok and not short_level_ok:
        reasons.append("price too close to nearby opposing levels (<0.25 ATR)")
    if long_points < 2 and short_points < 2:
        reasons.append("fewer than 2 of 3 directional EMA/MACD signals")
    if rsi <= 25 or rsi >= 75:
        reasons.append(f"RSI extreme {rsi:.1f}")
    return False, "; ".join(reasons) or "no directional candidate"



def symbols_for_scan_cycle(con):
    """Analyze every eligible market in rotating batches; open positions are included every batch."""
    global _scan_cursor, _scan_cycle_count, _scan_cycle_complete, _scan_pass_number, _scan_pass_started_at
    if not SYMBOLS:
        refresh_bybit_universe(force=True)

    opened = [r["symbol"] for r in con.execute(
        "SELECT symbol FROM state WHERE qty>0 ORDER BY symbol").fetchall()]
    mode, candidates = configured_scan_universe()
    candidate_set = set(candidates)
    candidates = sorted(candidate_set, key=lambda x: _ticker_turnover.get(x, 0.0), reverse=True)
    if not candidates:
        candidates = list(SYMBOLS)
        mode = "ALL"

    if _scan_cursor >= len(candidates):
        _scan_cursor = 0
    if _scan_cursor == 0:
        _scan_pass_number += 1
        _scan_pass_started_at = datetime.now(timezone.utc).isoformat()

    start = _scan_cursor
    end = min(start + SCAN_BATCH_SIZE, len(candidates))
    batch = candidates[start:end]
    _scan_cursor = 0 if end >= len(candidates) else end
    _scan_cycle_complete = end >= len(candidates)
    _scan_cycle_count += 1

    cycle_symbols = list(dict.fromkeys(opened + batch))
    for symbol in cycle_symbols:
        con.execute(
            "INSERT OR IGNORE INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee) "
            "VALUES (?,0,0,NULL,NULL,NULL,NULL,0,1,0)", (symbol,))
    con.commit()
    write_scan_progress(mode, len(candidates), start, len(batch), False, len(opened), 0)
    logging.info(
        "MARKET UNIVERSE SCAN | scope=%s | batch=%s-%s/%s | batch_size=%s | workers=%s | open_positions=%s/%s | entry_limit_is_execution_only",
        mode, start + 1, end, len(candidates), len(batch), min(ANALYSIS_WORKERS, len(cycle_symbols)),
        len(opened), MAX_OPEN_POSITIONS)
    return cycle_symbols


def max_open_trades_block_reason(con, max_positions=None):
    """Return an explicit execution-only blocker; analysis is never gated by this count."""
    limit = int(MAX_OPEN_POSITIONS if max_positions is None else max_positions)
    opened = int(con.execute("SELECT COUNT(*) FROM state WHERE qty>0").fetchone()[0])
    if opened >= limit:
        return f"Blocked: Max opened trades ({opened}/{limit})"
    return None


def entry_execution_block_reasons(con, symbol, now_utc=None, paused=None, max_positions=None):
    """Collect execution-only blockers after signal analysis and entry filters pass."""
    now_utc = str(now_utc or datetime.now(timezone.utc).isoformat())
    reasons = []
    capacity = max_open_trades_block_reason(con, max_positions=max_positions)
    if capacity:
        reasons.append(capacity)
    cooldown = con.execute(
        "SELECT cooldown_until,close_reason FROM entry_cooldowns WHERE symbol=?", (str(symbol).upper(),)
    ).fetchone()
    if cooldown and str(cooldown["cooldown_until"] or "") > now_utc:
        reasons.append(
            f"Blocked: 30m post-exit cooldown until {cooldown['cooldown_until']} (last exit: {cooldown['close_reason']})"
        )
    if trading_paused() if paused is None else bool(paused):
        reasons.append("Blocked: trading paused; existing position management remains active")
    return reasons


def trading_paused():
    """When paused, keep managing open positions but block new entries/reversals."""
    return Path(os.environ.get("TRADING_PAUSE_FILE", str(Path(__file__).resolve().parent / ".trading_paused"))).exists()

POSITION_STATE_COLUMNS = (
    "qty,entry,stop,target,last_candle,margin,leverage,entry_fee,"
    "direction,initial_stop,tp_activated,entry_ts,entry_build_version,"
    "entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json,"
    "mfe_r,mae_r,mfe_pct,mae_pct,entry_quality_score,entry_quality_json,entry_regime,entry_rsi,portfolio_risk_pct_at_entry,"
    "exit_policy,exit_peak_price,exit_trough_price,exit_be_triggered,exit_trailing_active,exit_last_candle_open_ms,"
    "strategy_source,strategy_timeframe,management_mode,initial_qty,initial_margin,partial_qty,"
    "partial_net_pnl_usdt,partial_entry_fee,partial_exit_fee,partial_exit_price,partial_exit_ts,strategy_atr"
)

def load_position_state(con, symbol):
    """Load a complete, stable position row for every management path."""
    return con.execute(
        f"SELECT {POSITION_STATE_COLUMNS} FROM state WHERE symbol=?",
        (symbol,),
    ).fetchone()


def _is_hull_main_position(position):
    return str(position["strategy_source"] or "").upper() in strategy_forward.HULL_ALPHA_KEYS


def main():
    global db_connection
    con = db()
    db_connection = con
    try:
        _warm_supertrend_15m(con)
    except Exception:
        con.rollback()
        logging.exception("Initial Supertrend display unavailable until the next scan")
    # Load all linear ticker snapshots first so an optional universe cap is
    # selected by real 24h turnover, not alphabetical fallback on first boot.
    refresh_ticker_cache(force=True)
    refresh_bybit_universe(force=True)
    migrated_hull_positions = migrate_hull_forward_positions_to_main(con)
    if migrated_hull_positions:
        logging.warning(
            "Migrated %d existing HULL position(s) from Forward PAPER into the shared main PAPER portfolio.",
            migrated_hull_positions,
        )
    threading.Thread(
        target=_hull_alpha_paper_monitor,
        name="hull-alpha-5m-paper",
        daemon=True,
    ).start()
    threading.Thread(
        target=_hull_alpha_15m_paper_monitor,
        name="hull-alpha-15m-paper",
        daemon=True,
    ).start()
    hull_cfg = strategy_forward.load_config()
    mtf_status = (
        "15m/1h/4h closed-trend confirmation"
        if hull_cfg["hull_5m_require_mtf_alignment"]
        else "MTF confirmation disabled"
    )
    hull_5m_scan_scope = (
        f"all {len(SYMBOLS)} verified Bybit USDT perpetuals"
        if hull_cfg["hull_5m_symbol_limit"] == 0
        else f"top {hull_cfg['hull_5m_symbol_limit']} turnover-ranked markets"
    )
    hull_15m_scan_scope = (
        f"all {len(SYMBOLS)} verified Bybit USDT perpetuals"
        if hull_cfg["hull_15m_symbol_limit"] == 0
        else f"top {hull_cfg['hull_15m_symbol_limit']} turnover-ranked markets"
    )
    logging.info(
        "Hull+AlphaTrend 5m MAIN PAPER monitor started | %s | "
        "HMA %sx%s + AlphaTrend %s/%s | %s | "
        "entry gap <=%.2f ATR | no live orders",
        hull_5m_scan_scope, hull_cfg["hull_hma_length"],
        hull_cfg["hull_hma_multiplier"], hull_cfg["hull_alpha_multiplier"],
        hull_cfg["hull_alpha_period"], mtf_status, hull_cfg["hull_5m_max_entry_gap_atr"],
    )
    hull_15m_timeout = (
        f"{hull_cfg['hull_15m_max_hold_hours']:.1f}h timeout"
        if hull_cfg["hull_15m_max_hold_hours"] > 0
        else "no time limit"
    )
    logging.info(
        "Hull+AlphaTrend 15m MAIN PAPER monitor started | %s | "
        "HMA %sx%s + AlphaTrend %s/%s | no MTF gate | %.2f ATR stop / %.2f%% max stop | "
        "%.0f%% close at %.0f%% margin ROI / runner with %.2f ATR trail / %s | "
        "%.2f%% of shared main PAPER equity / %.1fx | no live orders",
        hull_15m_scan_scope, hull_cfg["hull_hma_length"],
        hull_cfg["hull_hma_multiplier"], hull_cfg["hull_alpha_multiplier"],
        hull_cfg["hull_alpha_period"], hull_cfg["hull_stop_atr"],
        hull_cfg["hull_max_stop_price_pct"], hull_cfg["hull_15m_tp_fraction"] * 100,
        hull_cfg["hull_15m_tp_roi_pct"], hull_cfg["hull_post_tp_trail_atr"],
        hull_15m_timeout, hull_cfg["hull_15m_margin_pct"],
        hull_cfg["hull_15m_leverage"],
    )
    startup_equity = portfolio_equity(con, _ticker_cache)
    logging.info(
        "%s (LOCAL specialist agents + MAE/MFE + portfolio risk) %s MODE + DYNAMIC-EQUITY PAPER started | eligible crypto USDT perpetuals=%s | scan scope=ALL by default | batch size=%s | scan workers=%s | initial capital=%.2f USDT | current equity=%.2f USDT | MARGIN=%.2f%% of current equity (initial MARGIN %.2f USDT) | position notional=%.2f USDT at %.1fx | max open positions=%s | portfolio stop-risk cap=%.2f%% equity | daily AI cap=$%.2f lifetime cap=$%.2f | PAPER ONLY",
        APP_VERSION, TRADING_MODE, len(SYMBOLS), SCAN_BATCH_SIZE, ANALYSIS_WORKERS, START_BALANCE, startup_equity,
        POSITION_MARGIN_PCT, startup_equity * POSITION_MARGIN_PCT / 100.0,
        startup_equity * POSITION_MARGIN_PCT / 100.0 * LEVERAGE, LEVERAGE,
        MAX_OPEN_POSITIONS, MAX_PORTFOLIO_STOP_RISK_PCT, MAX_DAILY_API_SPEND_USD, MAX_API_SPEND_USD
    )
    while True:
        try:
            refresh_bybit_universe()
            refresh_ticker_cache()
            cycle_symbols = symbols_for_scan_cycle(con)
            pending_close_symbols = [r["symbol"] for r in con.execute(
                "SELECT DISTINCT symbol FROM manual_close_requests WHERE status='PENDING'"
            ).fetchall()]
            cycle_symbols = list(dict.fromkeys(cycle_symbols + pending_close_symbols))
        except Exception as market_error:
            logging.exception("Bybit universe/ticker refresh failed: %s", market_error)
            cycle_symbols = [r["symbol"] for r in con.execute(
                "SELECT symbol FROM state WHERE qty>0").fetchall()]
            pending_close_symbols = [r["symbol"] for r in con.execute(
                "SELECT DISTINCT symbol FROM manual_close_requests WHERE status='PENDING'"
            ).fetchall()]
            cycle_symbols = list(dict.fromkeys(cycle_symbols + pending_close_symbols))
        scan_packets = prepare_market_scan_parallel(cycle_symbols)
        # LENS + multi-timeframe technical preparation is complete for this batch.
        try:
            _scan_total = len(configured_scan_universe()[1])
            _scan_end = min(_scan_cursor if _scan_cursor else _scan_total, _scan_total)
            _scan_ready = sum(1 for packet in scan_packets.values() if packet.get("ok"))
            _scan_open = int(con.execute("SELECT COUNT(*) FROM state WHERE qty>0").fetchone()[0])
            _scan_mode_now = configured_scan_universe()[0]
            write_scan_progress(_scan_mode_now, _scan_total, _scan_end, len(cycle_symbols),
                                _scan_cycle_complete, _scan_open, _scan_ready)
        except Exception as scan_status_error:
            logging.debug("Could not update full-universe scan progress: %s", scan_status_error)
        for symbol in cycle_symbols:
            try:
                manual_closed = False
                row = load_position_state(con, symbol)
                if row is None:
                    con.execute("UPDATE manual_close_requests SET status='FAILED',result='State row not found' WHERE symbol=? AND status='PENDING'", (symbol,))
                    con.commit()
                    continue
                try:
                    stored_qty_check = float(row["qty"] or 0.0)
                except (TypeError, ValueError, OverflowError):
                    stored_qty_check = float("nan")
                if not np.isfinite(stored_qty_check) or stored_qty_check < 0:
                    logging.critical("%s POSITION MANAGEMENT PAUSED: invalid stored quantity; manual DB review required", symbol)
                    con.execute(
                        "UPDATE manual_close_requests SET status='FAILED',result='Invalid stored position quantity; manual review required' "
                        "WHERE symbol=? AND status='PENDING'", (symbol,)
                    )
                    con.commit()
                    continue
                if stored_qty_check > 0 and str(row["direction"] or "").strip().upper() not in {"LONG", "SHORT"}:
                    logging.critical("%s POSITION MANAGEMENT PAUSED: invalid stored direction %r; refusing to assume LONG/SHORT",
                                    symbol, row["direction"])
                    con.execute(
                        "UPDATE manual_close_requests SET status='FAILED',result='Invalid stored direction; manual DB review required' "
                        "WHERE symbol=? AND status='PENDING'", (symbol,)
                    )
                    con.commit()
                    continue
                close_request = con.execute(
                    "SELECT id FROM manual_close_requests WHERE symbol=? AND status='PENDING' ORDER BY id LIMIT 1",
                    (symbol,)
                ).fetchone()
                if close_request is not None:
                    if float(row["qty"] or 0) > 0:
                        manual_mark = live_price(symbol)
                        manual_pnl = close_position(con, symbol, manual_mark, "MANUAL_CLOSE")
                        con.execute(
                            "UPDATE manual_close_requests SET status='DONE',result=? WHERE id=?",
                            (f"Closed at {manual_mark:.10f}; net P/L {manual_pnl:+.4f} USDT", close_request["id"])
                        )
                        con.commit()
                        logging.info("%s MANUAL CLOSE completed | net P/L=%+.4f USDT", symbol, manual_pnl)
                        manual_closed = True
                    else:
                        con.execute(
                            "UPDATE manual_close_requests SET status='FAILED',result='Position was already closed' WHERE id=?",
                            (close_request["id"],)
                        )
                        con.commit()
                    row = load_position_state(con, symbol)
                qty, entry, stop, target, last_seen = row["qty"],row["entry"],row["stop"],row["target"],row["last_candle"]
                if qty > 0:
                    current_price = live_price(symbol)  # Last Price remains the PAPER fill/SL/TP reference.
                    direction = str(row["direction"] or "").strip().upper()
                    sign = 1 if direction == "LONG" else -1
                    direction_pnl = sign*float(qty)*(current_price-float(entry))
                    margin = float(row["margin"] or 0)
                    notional = float(qty)*current_price
                    liquidation_hit = False
                    try:
                        mark_price = live_mark_price(symbol)
                        risk_info = calculate_isolated_liquidation(
                            symbol, direction, float(entry), float(qty), float(row["leverage"] or 1), margin, mark_price
                        )
                        liquidation_hit = bool(risk_info["liquidating"])
                        if not liquidation_hit and stop is not None and not liquidation_stop_is_safe(
                            direction, float(stop), risk_info["liquidation_price"], float(entry)
                        ):
                            risk_info["status"] = "STOP_LIQUIDATION_CONFLICT"
                            risk_info["detail"] = (
                                f"Current SL {float(stop):.10f} is not at least "
                                f"{LIQUIDATION_STOP_BUFFER_PCT:.2f}% of entry ahead of liquidation."
                            )
                            logging.warning("%s SL / LIQUIDATION CONFLICT | SL=%.10f LIQ=%.10f | Mark=%.10f",
                                symbol, float(stop), risk_info["liquidation_price"], mark_price)
                        update_position_risk(con, symbol, risk_info)
                        if liquidation_hit:
                            logging.error("%s PAPER LIQUIDATION | %s | Mark Price %.10f reached liquidation %.10f | tier=%s MMR=%.3f%%",
                                symbol, direction, mark_price, risk_info["liquidation_price"],
                                risk_info["risk_tier_id"], risk_info["mmr"]*100)
                            close_position(con, symbol, mark_price, "LIQUIDATION")
                            qty=0
                    except Exception as risk_error:
                        update_position_risk(con, symbol, None, risk_error)
                        logging.warning("%s liquidation check unavailable; no guessed MMR/Last-Price fallback used: %s",
                                        symbol, risk_error)
                    if qty > 0 and _is_hull_main_position(row):
                        continue
                    if liquidation_hit:
                        pass
                    elif not is_three_stage_exit_position(row) and stop is not None and ((direction == "LONG" and current_price <= float(stop)) or (direction == "SHORT" and current_price >= float(stop))):
                        initial = float(row["initial_stop"] or stop)
                        stop_is_protective = (float(stop) > initial + abs(initial)*1e-10) if direction == "LONG" else (float(stop) < initial - abs(initial)*1e-10)
                        exit_reason = "TRAILING_STOP" if int(row["tp_activated"] or 0) == 1 or stop_is_protective else "HARD_STOP_LOSS"
                        close_position(con, symbol, current_price, exit_reason)
                        qty=0
                    elif not is_three_stage_exit_position(row) and target is not None and ((direction == "LONG" and current_price >= float(target)) or (direction == "SHORT" and current_price <= float(target))):
                        fee_rate=BYBIT_TAKER_FEE_RATE
                        slip=SLIPPAGE
                        entry_fee=float(row["entry_fee"] or 0)
                        qty_f=float(qty); entry_f=float(entry); old_stop=float(stop or entry_f)
                        if direction=="LONG":
                            be_stop=(entry_f+entry_fee/qty_f)/((1-slip)*(1-fee_rate))
                            be_stop=max(old_stop,be_stop)
                        else:
                            be_stop=(entry_f-entry_fee/qty_f)/((1+slip)*(1+fee_rate))
                            be_stop=min(old_stop,be_stop)
                        con.execute("UPDATE state SET stop=?,target=NULL,tp_activated=1 WHERE symbol=?",(be_stop,symbol))
                        con.commit()
                        eq=_decision_equity(con)
                        con.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                            (datetime.now(timezone.utc).isoformat(),symbol,"UPDATE",1.0,
                             "POSITION MANAGEMENT: TP reached; protective SL moved to fee-adjusted breakeven; position remains open",
                             current_price,be_stop,None,eq))
                        con.commit()
                        logging.info("%s UPDATE TP_REACHED | %s | SL moved to fee-adjusted breakeven %.8f; position remains open",
                            symbol,direction,be_stop)
                        target=None

                market_packet = scan_packets.get(symbol) or {}
                if not market_packet.get("ok"):
                    logging.warning("%s PARALLEL SCAN skipped: %s", symbol, market_packet.get("error", "no market packet"))
                    continue
                raw = market_packet["raw"]
                d = market_packet["frame"]
                if len(d) < 10:
                    continue
                last = d.iloc[-1]
                candle_id = int(market_packet.get("candle_id") or raw.iloc[-1].open_time)
                mtf = market_packet.get("mtf")
                if market_packet.get("mtf_error"):
                    logging.warning("%s higher-timeframe context unavailable in parallel scan: %s", symbol, market_packet["mtf_error"])
                row = load_position_state(con, symbol)
                qty, entry, stop, target, last_seen = row["qty"],row["entry"],row["stop"],row["target"],row["last_candle"]
                if qty > 0 and _is_hull_main_position(row):
                    continue
                if manual_closed:
                    # Do not let the same candle immediately reopen a manually closed symbol.
                    con.execute("UPDATE state SET last_candle=? WHERE symbol=?", (candle_id, symbol))
                    con.commit()
                    continue
                managed_exit_pending = False
                if qty > 0 and is_three_stage_exit_position(row):
                    if row["exit_last_candle_open_ms"] is None:
                        managed_exit_pending = True
                    else:
                        try:
                            now_check_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
                            post_entry_raw = _candles_opened_at_or_after_entry(raw, row["entry_ts"])
                            managed_exit_pending = bool(((post_entry_raw["open_time"].astype("int64") > int(row["exit_last_candle_open_ms"])) &
                                                         (post_entry_raw["close_time"].astype("int64") <= now_check_ms)).any())
                        except Exception:
                            managed_exit_pending = False
                if last_seen is not None and int(last_seen) == candle_id and not managed_exit_pending:
                    continue

                # Persist true closed 15m OHLC for trade excursion tracking and future replay.
                try:
                    trade_intelligence.persist_market_candles(con, symbol, raw, keep_per_symbol=400)
                    if qty > 0:
                        post_entry_raw = _candles_opened_at_or_after_entry(raw, row["entry_ts"])
                        if not post_entry_raw.empty:
                            latest_position_candle = post_entry_raw.iloc[-1]
                            candle_close_ms = int(latest_position_candle.close_time)
                            candle_ts = datetime.fromtimestamp(candle_close_ms / 1000.0, tz=timezone.utc).isoformat()
                            trade_intelligence.update_live_excursions(
                                con, symbol, candle_ts, float(latest_position_candle.high),
                                float(latest_position_candle.low), float(latest_position_candle.close)
                            )
                    con.commit()
                except Exception as capture_error:
                    logging.warning("%s OHLC/MAE-MFE capture skipped safely: %s", symbol, capture_error)

                # New positions use a closed-15m-candle 3-stage exit. Existing positions
                # remain on their LEGACY policy and continue through the old manager below.
                position_exit_closed = False
                if qty > 0 and is_three_stage_exit_position(row):
                    exit_result = process_three_stage_exit_candles(con, symbol, row, raw)
                    if exit_result.get("closed"):
                        position_exit_closed = True
                        row = load_position_state(con, symbol)
                        qty, entry, stop, target, last_seen = row["qty"],row["entry"],row["stop"],row["target"],row["last_candle"]
                    else:
                        row = load_position_state(con, symbol)
                        qty, entry, stop, target, last_seen = row["qty"],row["entry"],row["stop"],row["target"],row["last_candle"]

                # Legacy positions retain the old post-TP ATR trail unchanged.
                if qty > 0 and not is_three_stage_exit_position(row) and int(row["tp_activated"] or 0) == 1 and stop is not None:
                    trail_direction = str(row["direction"] or "").strip().upper()
                    trail_atr = float(last.atr)
                    trail_reference = float(current_price)
                    old_trail_stop = float(stop)
                    new_trail_stop = calculate_post_tp_trailing_stop(
                        trail_direction, old_trail_stop, trail_reference, trail_atr, POST_TP_TRAIL_ATR
                    )
                    min_step = max(trail_atr * 0.05, abs(old_trail_stop) * 1e-8)
                    tightened = (new_trail_stop > old_trail_stop + min_step) if trail_direction == "LONG" else (new_trail_stop < old_trail_stop - min_step)
                    if tightened:
                        con.execute("UPDATE state SET stop=? WHERE symbol=?", (new_trail_stop, symbol))
                        trail_ts = datetime.now(timezone.utc).isoformat()
                        trail_eq = _decision_equity(con)
                        trail_reason = (
                            f"POSITION MANAGEMENT: post-TP ATR trailing stop tightened to {new_trail_stop:.10f} "
                            f"({POST_TP_TRAIL_ATR:.2f} ATR); fee-adjusted breakeven floor preserved; full position remains open"
                        )
                        con.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                            (trail_ts, symbol, "UPDATE", 1.0, trail_reason, trail_reference, new_trail_stop, None, trail_eq))
                        con.commit()
                        logging.info("%s POST-TP TRAIL | %s | stop %.10f -> %.10f | %.2f ATR",
                                     symbol, trail_direction, old_trail_stop, new_trail_stop, POST_TP_TRAIL_ATR)
                        stop = new_trail_stop

                price = float(last.close)
                ts = datetime.now(timezone.utc).isoformat()
                has_position = qty > 0
                managed_exit_position = has_position and is_three_stage_exit_position(row)
                call_ai, prefilter_reason = should_call_ai(last, has_position and not managed_exit_position)
                # Every symbol gets the same deterministic LOCAL pre-analysis. The
                # resulting LENS review packet is also supplied to AI when an AI review runs.
                local_decision = local_strategy_engine.evaluate(
                    last, dict(row) if has_position else None, mtf
                )
                if TRADING_MODE == "LOCAL":
                    decision = local_decision
                    # AI is an exception-only reviewer for borderline/conflicting
                    # LOCAL cases, never the default decision-maker.
                    if (not managed_exit_position and local_decision.get("needs_ai_review")
                            and mtf is not None and AI_ENABLED):
                        try:
                            lens_preview = market_packet.get("lens_reviews", [])
                            ai_review = ask_ai(symbol, d, dict(row) if has_position else None, mtf, lens_preview)
                            if has_position:
                                # Position AI may supervise/update/exit, but cannot reverse.
                                # A confirmed LOCAL EXIT is never vetoed by an AI HOLD.
                                if ai_review.get("action") == "UPDATE":
                                    if local_decision.get("update_action") == "EXIT":
                                        if ai_review.get("update_action") == "EXIT":
                                            decision = ai_review
                                    else:
                                        decision = ai_review
                            elif ai_review.get("action") in {"BUY", "SELL"} and float(ai_review.get("confidence", 0)) >= 0.82:
                                decision = ai_review
                            logging.info("%s LOCAL exception review used AI | %s",
                                         symbol, ai_review.get("rationale", "no rationale"))
                        except Exception as ai_error:
                            logging.warning("%s LOCAL exception AI unavailable; LOCAL decision retained: %s",
                                            symbol, ai_error)
                else:
                    # On the full market universe, AI is reserved for candidate setups
                    # (and open-position supervision). Deterministic LOCAL + LENS
                    # analysis still runs for every scanned market in every mode.
                    should_review = bool(mtf is not None and (
                        (has_position and not managed_exit_position) or (call_ai and (
                            TRADING_MODE == "AI" or local_decision["action"] in {"BUY", "SELL"}
                        ))
                    ))
                    if should_review and mtf is not None:
                        try:
                            lens_preview = market_packet.get("lens_reviews", [])
                            decision = ask_ai(symbol, d, dict(row) if has_position else None, mtf, lens_preview)
                            reason_text = str(decision.get("rationale", ""))
                            # A blocked/disabled/failed AI call must never freeze LOCAL.
                            if ("cap reached" in reason_text.lower() or "budget" in reason_text.lower()
                                    or "disabled" in reason_text.lower() or decision.get("_ai_error")):
                                logging.warning("%s AI unavailable/limited; falling back to LOCAL.", symbol)
                                decision = local_decision
                        except Exception as ai_error:
                            logging.exception("%s AI request failed; LOCAL fallback active: %s", symbol, ai_error)
                            decision = local_decision
                    else:
                        decision = local_decision
                        if TRADING_MODE == "HYBRID":
                            logging.info("%s HYBRID: no selected LOCAL candidate; AI skipped | %s", symbol, prefilter_reason)
                        else:
                            logging.info("%s AI mode: missing completed 1h context; LOCAL fallback | %s", symbol, prefilter_reason)
                # The 3-stage policy owns all discretionary exits for its positions.
                # Manual close and liquidation remain emergency/safety exceptions.
                if position_exit_closed:
                    decision = {"action":"HOLD", "confidence":0.0, "rationale":"Three-stage stop closed position this candle; no same-candle re-entry"}
                elif qty > 0 and is_three_stage_exit_position(row):
                    decision = {"action":"HOLD", "confidence":0.0, "rationale":"Three-stage BE + trailing policy exclusively manages this open position; fixed TP and signal exits disabled"}
                # Deterministic risk controls (profit protection / confirmed reversal)
                # cannot be vetoed by an AI HOLD or an unavailable AI response.
                elif qty > 0 and local_decision.get("action") == "UPDATE" and local_decision.get("update_action") in {"EXIT", "ADJUST_SL"}:
                    decision = local_decision
                held_direction = str(row["direction"] or "").strip().upper() if qty > 0 else None
                action = decision["action"]
                allowed = False
                gate_reason = "not an entry signal"
                if action == "UPDATE" and qty > 0:
                    ua = decision["update_action"]
                    if ua == "EXIT":
                        exit_reason = "LOCAL_INVALIDATION_EXIT" if TRADING_MODE == "LOCAL" else "AI_UPDATE_EXIT"
                        close_position(con, symbol, price, exit_reason)
                    elif ua == "ADJUST_SL" and decision.get("new_stop"):
                        old=float(row["stop"] or 0)
                        entry_price=float(row["entry"] or 0)
                        original_stop=float(row["initial_stop"] or old)
                        one_r=abs(entry_price-original_stop)
                        favorable=(price-entry_price) if held_direction=="LONG" else (entry_price-price)
                        protect_arm_r = max(0.25, min(2.0, float(os.getenv("PROFIT_PROTECT_ARM_R", "1.0"))))
                        if one_r > 0 and favorable >= one_r * protect_arm_r:
                            ai_stop=float(decision["new_stop"])
                            qty_for_fee=max(float(row["qty"] or 0), 1e-12)
                            entry_fee_for_be=float(row["entry_fee"] or 0)
                            if held_direction=="LONG":
                                fee_be=(entry_price+entry_fee_for_be/qty_for_fee)/((1-SLIPPAGE)*(1-BYBIT_TAKER_FEE_RATE))
                                ns=max(fee_be,ai_stop)
                                valid=ns>old and ns<price
                            else:
                                fee_be=(entry_price-entry_fee_for_be/qty_for_fee)/((1+SLIPPAGE)*(1+BYBIT_TAKER_FEE_RATE))
                                ns=min(fee_be,ai_stop)
                                valid=(old==0 or ns<old) and ns>price
                            if valid:
                                con.execute("UPDATE state SET stop=? WHERE symbol=?",(ns,symbol)); con.commit()
                                protect_ts=datetime.now(timezone.utc).isoformat()
                                protect_eq=_decision_equity(con)
                                con.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                                    (protect_ts,symbol,"UPDATE",float(decision.get("confidence",0.86)),
                                     str(decision.get("rationale","PROFIT_PROTECTION"))+f" | fee-adjusted stop={ns:.10f}",
                                     price,ns,None,protect_eq))
                                con.commit()
                    elif ua == "ADJUST_TP" and decision.get("new_target"):
                        nt=float(decision["new_target"]); old=float(row["target"] or 0)
                        tp_phase=bool(row["tp_activated"])
                        if held_direction=="LONG":
                            valid=nt>price and (nt>old if tp_phase and old>0 else (old==0 or nt<old))
                        else:
                            valid=nt<price and (nt<old if tp_phase and old>0 else (old==0 or nt>old))
                        if valid:
                            con.execute("UPDATE state SET target=? WHERE symbol=?",(nt,symbol)); con.commit()
                elif action in {"BUY","SELL"}:
                    desired="LONG" if action=="BUY" else "SHORT"
                    allowed,gate_reason=entry_gate(
                        desired,last,decision["confidence"],mtf,
                        market_packet.get("lens_reviews"),symbol=symbol,
                        require_lens=(qty <= 0)
                    )
                    if not allowed:
                        logging.info("%s ENTRY/REVERSAL BLOCKED %s | %s",symbol,desired,gate_reason)
                    elif qty>0 and desired!=held_direction:
                        # A reverse signal may close risk even when the new-entry cap is full.
                        close_position(con,symbol,price,"REVERSAL_CLOSE_"+held_direction)
                        logging.info("%s REVERSAL deferred: 30m post-exit cooldown; no immediate opposite entry",symbol)
                    elif qty==0:
                        blockers = entry_execution_block_reasons(con, symbol)
                        capacity_block = next((x for x in blockers if x.startswith("Blocked: Max opened trades")), None)
                        if blockers:
                            allowed = False
                            gate_reason = " | ".join(blockers)
                            decision["rationale"] = (str(decision.get("rationale") or "Signalas išanalizuotas") +
                                                      " | " + gate_reason)[:900]
                            if capacity_block:
                                logging.info("%s Analizė valiutos. %s | signalas=%s | analizė išsaugota, nauja pozicija neatidaryta",
                                             symbol, capacity_block, desired)
                            else:
                                logging.info("%s Analizė valiutos. %s | signalas=%s | nauja pozicija neatidaryta",
                                             symbol, gate_reason, desired)
                        else:
                            execution_reason = None
                            execution_price = None
                            signal_close = float(last.close)
                            signal_atr = float(last.atr)
                            execution_gap_atr = None
                            try:
                                execution_price = float(live_price(symbol))
                                if (not np.isfinite(execution_price) or execution_price <= 0
                                        or not np.isfinite(signal_close) or signal_close <= 0
                                        or not np.isfinite(signal_atr) or signal_atr <= 0):
                                    execution_reason = "invalid live execution price or signal candle reference"
                                else:
                                    execution_gap_atr = abs(execution_price - signal_close) / signal_atr
                                    if not np.isfinite(execution_gap_atr):
                                        execution_reason = "non-finite live execution gap"
                                    elif execution_gap_atr > ENTRY_MAX_SIGNAL_GAP_ATR:
                                        execution_reason = (
                                            f"live price moved {execution_gap_atr:.2f} ATR from the closed 15m signal; "
                                            f"maximum is {ENTRY_MAX_SIGNAL_GAP_ATR:.2f} ATR"
                                        )
                            except Exception as execution_error:
                                execution_reason = (
                                    f"live Bybit price unavailable for PAPER fill: "
                                    f"{type(execution_error).__name__}: {str(execution_error)[:120]}"
                                )
                            if execution_reason:
                                allowed = False
                                gate_reason = "Blocked: " + execution_reason
                                logging.info("%s ENTRY BLOCKED by fresh-price execution guard | %s",
                                             symbol, execution_reason)
                            else:
                                gate_reason += (
                                    f" | execution=Bybit Last {execution_price:.8f}, "
                                    f"signal gap {execution_gap_atr:.2f} ATR"
                                )
                                entry_context = {
                                    "timeframes": mtf or {},
                                    "entry_candle_open_ms": int(raw.iloc[-1].open_time),
                                    "lens_reviews": market_packet.get("lens_reviews", []),
                                    "execution": {
                                        "reference": "BYBIT_LAST_PRICE",
                                        "signal_close": signal_close,
                                        "reference_price": execution_price,
                                        "signal_gap_atr": execution_gap_atr,
                                        "max_signal_gap_atr": ENTRY_MAX_SIGNAL_GAP_ATR,
                                    },
                                    "indicators": {
                                        "close": signal_close, "ema20": float(last.ema20),
                                        "ema50": float(last.ema50), "ema200": float(last.ema200),
                                        "rsi": float(last.rsi), "adx": float(last.adx),
                                        "macd_hist": float(last.macd_hist), "atr": signal_atr,
                                        "volume_ratio": float(last.volume) / max(float(last.vol_sma20), 1e-12),
                                        "support_20": float(last.support_20),
                                        "resistance_20": float(last.resistance_20),
                                    },
                                }
                                opened_ok = open_position(
                                    con,symbol,desired,execution_price,last,decision,
                                    entry_gate_reason=gate_reason,entry_context=entry_context
                                )
                                if not opened_ok:
                                    allowed = False
                                    specific_block = decision.pop("_entry_block_reason", None)
                                    gate_reason = (
                                        "Blocked: " + str(specific_block)
                                        if specific_block else
                                        "Blocked: PAPER execution pre-check prevented opening; see terminal reason."
                                    )
                                    if specific_block is None:
                                        decision["rationale"] = (str(decision.get("rationale") or "") + " | " + gate_reason)[:900]

                # V5.8.101: isolated Forward PAPER Strategy Manager + signal quality lenses.
                # This observer writes only to strategy_forward.sqlite3 and never
                # changes live decisions, orders, SL/TP, or the main trading DB.
                try:
                    forward_source = local_decision if TRADING_MODE == "LOCAL" else decision
                    forward_action = str((forward_source or {}).get("action") or "HOLD").upper()
                    forward_conf = float((forward_source or {}).get("confidence") or 0.0)
                    forward_gate_passed = False
                    forward_gate_reason = "no BUY/SELL candidate"
                    if forward_action in {"BUY", "SELL"}:
                        forward_direction = "LONG" if forward_action == "BUY" else "SHORT"
                        forward_gate_passed, forward_gate_reason = entry_gate(
                            forward_direction, last, forward_conf, mtf,
                            market_packet.get("lens_reviews"), symbol=symbol
                        )
                    forward_candle_ts = datetime.fromtimestamp(
                        int(raw.iloc[-1].close_time) / 1000.0, tz=timezone.utc
                    ).isoformat()
                    strategy_forward.process_candle(
                        symbol=symbol,
                        candle_ts=forward_candle_ts,
                        ohlc={
                            "open": float(last.open), "high": float(last.high),
                            "low": float(last.low), "close": float(last.close),
                        },
                        features=market_packet.get("lens_features", {
                            "ema20": float(last.ema20), "ema50": float(last.ema50),
                            "rsi": float(last.rsi), "adx": float(last.adx),
                            "macd_hist": float(last.macd_hist), "atr": float(last.atr),
                            "volume_ratio": float(last.volume) / max(float(last.vol_sma20), 1e-12),
                            "support_20": float(last.support_20),
                            "resistance_20": float(last.resistance_20),
                        }),
                        mtf=mtf or {},
                        base_action=forward_action,
                        base_gate_passed=forward_gate_passed,
                        base_gate_reason=forward_gate_reason,
                    )
                except Exception as forward_error:
                    # An experiment failure must never interrupt the real PAPER engine.
                    logging.exception("%s Forward PAPER observer error (live strategy unaffected): %s",
                                       symbol, forward_error)

                # Persist closed 1h/4h/1d raw history for every scanned symbol,
                # plus exact indicator snapshots only when LOCAL/AI produced a
                # BUY/SELL candidate. This is telemetry only; no entry or risk rule
                # reads these tables. A write failure never blocks trading.
                try:
                    con.execute("SAVEPOINT mtf_snapshot_capture")
                    mtf_capture_stats = mtf_snapshot_store.persist_decision_snapshot(
                        con,
                        symbol=symbol,
                        decision_candle_open_ms=int(raw.iloc[-1].open_time),
                        decision_candle_close_ms=int(raw.iloc[-1].close_time),
                        capture_by_timeframe=market_packet.get("mtf_capture") or {},
                        context_by_timeframe=mtf or {},
                        mtf_error=market_packet.get("mtf_error"),
                        app_version=APP_VERSION,
                        candidate_action=action if action in {"BUY", "SELL"} else None,
                        local_action=str(local_decision.get("action") or "HOLD"),
                        trading_mode=TRADING_MODE,
                        confidence=float(decision.get("confidence") or 0.0),
                        gate_passed=allowed if action in {"BUY", "SELL"} else None,
                        gate_reason=gate_reason if action in {"BUY", "SELL"} else None,
                        decision_price=price,
                        held_position_direction=held_direction,
                        record_decision_snapshots=(
                            action in {"BUY", "SELL"}
                            or str(local_decision.get("action") or "").upper() in {"BUY", "SELL"}
                        ),
                    )
                    con.execute("RELEASE SAVEPOINT mtf_snapshot_capture")
                    con.commit()
                    if mtf_capture_stats.get("raw_candles_inserted") or mtf_capture_stats.get("decision_snapshots_inserted"):
                        logging.info(
                            "%s MTF DATA CAPTURE | raw_added=%s candidate_snapshots=%s",
                            symbol, mtf_capture_stats.get("raw_candles_inserted", 0),
                            mtf_capture_stats.get("decision_snapshots_inserted", 0),
                        )
                except Exception as mtf_capture_error:
                    try:
                        con.execute("ROLLBACK TO SAVEPOINT mtf_snapshot_capture")
                        con.execute("RELEASE SAVEPOINT mtf_snapshot_capture")
                        con.commit()
                    except Exception:
                        pass
                    logging.warning("%s MTF data capture failed safely; trading logic unchanged: %s",
                                    symbol, mtf_capture_error)

                con.execute("""INSERT INTO market_snapshots
                    (ts,symbol,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,
                     support_20,resistance_20,action,confidence,gate_passed,gate_reason,position_direction,rationale)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (ts,symbol,price,float(last.ema20),float(last.ema50),float(last.ema200),
                     float(last.rsi),float(last.adx),float(last.macd_hist),float(last.atr),
                     float(last.volume)/max(float(last.vol_sma20),1e-12),
                     float(last.support_20),float(last.resistance_20),action,float(decision["confidence"]),
                     int(allowed),gate_reason,held_direction,decision["rationale"]))
                eq = _decision_equity(con)
                con.execute("UPDATE state SET last_candle=? WHERE symbol=?",(candle_id,symbol))
                saved_reason=decision["rationale"]
                if action in {"BUY","SELL"} and not allowed:
                    saved_reason=(saved_reason+" | ENTRY FILTER: "+gate_reason)[:700]
                con.execute("INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)",
                    (ts,symbol,decision["action"],decision["confidence"],saved_reason,price,stop,target,eq))
                con.commit()
                logging.info("%s Bybit 15m CLOSED | price=%.8f AI=%s conf=%.2f | equity=%s | %s",
                             symbol,price,decision["action"],decision["confidence"],
                             f"{eq:.2f}" if eq is not None else "N/A",decision["rationale"])
            except Exception as e:
                logging.exception("%s cycle failed: %s",symbol,e)
            if SCAN_BATCH_PAUSE_SECONDS > 0:
                time.sleep(SCAN_BATCH_PAUSE_SECONDS)
        # Continue directly to the next batch during a full-universe pass. Only
        # pause after all eligible markets have been analyzed once.
        time.sleep(POLL_SECONDS if _scan_cycle_complete else 0.1)

def run_self_tests():
    from types import SimpleNamespace
    global db_connection, MAX_DAILY_API_SPEND_USD, ENTRY_MIN_LENS_PASSES
    checks = []
    assert abs(calculate_equity_percentage_margin(247.77, 5.0) - 12.3885) < 1e-9
    assert abs(calculate_notional_from_margin(12.3885, 10.0) - 123.885) < 1e-9
    assert abs(calculate_notional_from_margin(calculate_equity_percentage_margin(247.77, 5.0), 10.0) / 247.77 * 100 - 50.0) < 1e-9
    assert abs(round_quantity_down_to_step(123.456789, 0.01) - 123.45) < 1e-9
    checks.append("MARGIN is 5% of current equity; notional = MARGIN x leverage; Bybit qtyStep rounds down")

    # Bybit linear can contain TradFi perpetuals as well as crypto perpetuals.
    # These fixtures are local, deterministic, and make no Bybit API requests.
    crypto_fixture_base = {
        "status": "Trading", "quoteCoin": "USDT", "settleCoin": "USDT",
        "contractType": "LinearPerpetual", "symbolType": "",
        "marketRegion": "", "underlyingTicker": "", "tags": [],
    }
    crypto_fixtures = [
        ({**crypto_fixture_base, "symbol": "BTCUSDT", "baseCoin": "BTC"}, True),
        ({**crypto_fixture_base, "symbol": "ETHUSDT", "baseCoin": "ETH"}, True),
        ({**crypto_fixture_base, "symbol": "INNOVUSDT", "baseCoin": "INNOV", "symbolType": "innovation"}, True),
        ({**crypto_fixture_base, "symbol": "XAUTUSDT", "baseCoin": "XAUT"}, False),
        ({**crypto_fixture_base, "symbol": "PAXGUSDT", "baseCoin": "PAXG"}, False),
        ({**crypto_fixture_base, "symbol": "OILUSDT", "baseCoin": "OIL", "symbolType": "commodity"}, False),
        ({**crypto_fixture_base, "symbol": "XAGUSDT", "baseCoin": "XAG", "underlyingTicker": "XAG"}, False),
        ({**crypto_fixture_base, "symbol": "XAUUSDT", "baseCoin": "XAU", "underlyingTicker": "XAU"}, False),
        ({**crypto_fixture_base, "symbol": "TSLAUSDT", "baseCoin": "TSLA", "symbolType": "US",
          "marketRegion": "US", "underlyingTicker": "TSLA"}, False),
        ({**crypto_fixture_base, "symbol": "SPYUSDT", "baseCoin": "SPY", "symbolType": "xstocks"}, False),
        ({**crypto_fixture_base, "symbol": "FUTURETRADFIUSDT", "baseCoin": "FUTURETRADFI",
          "marketRegion": "US", "underlyingTicker": "FT"}, False),
        ({k:v for k,v in {**crypto_fixture_base, "symbol":"UNKNOWNUSDT","baseCoin":"UNKNOWN"}.items()
          if k != "underlyingTicker"}, False),
        ({**crypto_fixture_base, "symbol": "BTCUSDT", "baseCoin": "BTC", "status": "Settling"}, False),
        ({**crypto_fixture_base, "symbol": "BTCUSDC", "baseCoin": "BTC", "quoteCoin": "USDC"}, False),
    ]
    for instrument, expected_crypto in crypto_fixtures:
        actual_crypto = is_bybit_crypto_linear_instrument(instrument)
        assert actual_crypto is expected_crypto, (instrument, actual_crypto, expected_crypto)
    checks.append("Bybit crypto-only classifier: BTC/ETH/innovation allowed; gold-backed commodity tokens/TradFi/stock/oil/unknown/non-trading rejected")
    long_trail = calculate_post_tp_trailing_stop("LONG", 100.0, 110.0, 2.0, 1.5)
    short_trail = calculate_post_tp_trailing_stop("SHORT", 100.0, 90.0, 2.0, 1.5)
    assert long_trail == 107.0 and long_trail >= 100.0, long_trail
    assert short_trail == 93.0 and short_trail <= 100.0, short_trail
    assert calculate_post_tp_trailing_stop("LONG", 100.0, 101.0, 2.0, 1.5) == 100.0
    checks.append("post-TP ATR trailing stop tightens and never loosens")
    assert abs(calculate_three_stage_initial_stop("LONG", 100.0) - 98.0) < 1e-12
    assert abs(calculate_three_stage_initial_stop("SHORT", 100.0) - 102.0) < 1e-12
    long_be = three_stage_exit_step("LONG", 100.0, 98.0, 100.0, 100.0, 0, 0,
        {"open":100.0,"high":101.1,"low":99.8,"close":100.8})
    assert not long_be["exit"] and long_be["be_triggered"] and not long_be["trailing_active"]
    assert abs(long_be["stop"] - 100.15) < 1e-9
    long_trail = three_stage_exit_step("LONG", 100.0, long_be["stop"], long_be["peak_price"], long_be["trough_price"],
        long_be["be_triggered"], long_be["trailing_active"],
        {"open":100.8,"high":102.3,"low":100.5,"close":101.9})
    assert not long_trail["exit"] and long_trail["trailing_active"]
    assert abs(long_trail["stop"] - 102.3 * 0.992) < 1e-9
    long_ratchet = three_stage_exit_step("LONG",100.0,long_trail["stop"],long_trail["peak_price"],long_trail["trough_price"],
        long_trail["be_triggered"],long_trail["trailing_active"],
        {"open":101.9,"high":102.0,"low":101.7,"close":101.8})
    assert not long_ratchet["exit"] and long_ratchet["stop"] == long_trail["stop"]
    long_stop_hit = three_stage_exit_step("LONG",100.0,long_ratchet["stop"],long_ratchet["peak_price"],long_ratchet["trough_price"],
        long_ratchet["be_triggered"],long_ratchet["trailing_active"],
        {"open":101.8,"high":101.9,"low":101.0,"close":101.2})
    assert long_stop_hit["exit"] and long_stop_hit["stage"] == "TRAILING_STOP"
    # Existing SL must be tested before a new same-candle +2% peak can arm trailing.
    conservative_order = three_stage_exit_step("LONG",100.0,98.0,100.0,100.0,0,0,
        {"open":100.0,"high":103.0,"low":97.5,"close":101.0})
    assert conservative_order["exit"] and conservative_order["stage"] == "INITIAL_STOP" and not conservative_order["be_triggered"]
    short_be = three_stage_exit_step("SHORT",100.0,102.0,100.0,100.0,0,0,
        {"open":100.0,"high":100.2,"low":98.9,"close":99.2})
    assert not short_be["exit"] and short_be["be_triggered"] and not short_be["trailing_active"]
    assert abs(short_be["stop"] - 99.85) < 1e-9
    short_trail = three_stage_exit_step("SHORT",100.0,short_be["stop"],short_be["peak_price"],short_be["trough_price"],
        short_be["be_triggered"],short_be["trailing_active"],
        {"open":99.2,"high":99.5,"low":97.7,"close":98.1})
    assert not short_trail["exit"] and short_trail["trailing_active"]
    assert abs(short_trail["stop"] - 97.7 * 1.008) < 1e-9
    short_stop_hit = three_stage_exit_step("SHORT",100.0,short_trail["stop"],short_trail["peak_price"],short_trail["trough_price"],
        short_trail["be_triggered"],short_trail["trailing_active"],
        {"open":98.1,"high":98.6,"low":97.9,"close":98.4})
    assert short_stop_hit["exit"] and short_stop_hit["stage"] == "TRAILING_STOP"
    same_bar_close = three_stage_exit_step("LONG",100.0,98.0,100.0,100.0,0,0,
        {"open":100.0,"high":102.0,"low":99.9,"close":100.5})
    assert same_bar_close["exit"] and same_bar_close["reason"].startswith("THREE_STAGE_CLOSED_BAR_TRAILING_STOP")
    checks.append("three-stage LONG/SHORT initial SL, +1% BE, +2% trailing, ratchet-only and conservative same-candle ordering")
    long_bar = SimpleNamespace(close=105.0, atr=1.0, rsi=60.0, adx=22.0, macd_hist=0.2,
        ema20=104.0, ema50=106.0, volume=40.0, vol_sma20=100.0, support_20=100.0, resistance_20=106.0)
    short_bar = SimpleNamespace(close=95.0, atr=1.0, rsi=40.0, adx=22.0, macd_hist=-0.2,
        ema20=96.0, ema50=94.0, volume=40.0, vol_sma20=100.0, support_20=94.0, resistance_20=100.0)
    assert should_call_ai(long_bar, False)[0], "broadened LONG prefilter rejected a valid 2-of-3 candidate"
    checks.append("LONG 2-of-3 prefilter")
    assert should_call_ai(short_bar, False)[0], "broadened SHORT prefilter rejected a valid 2-of-3 candidate"
    checks.append("SHORT 2-of-3 prefilter")
    mtf_long = {"1h":{"trend":"BULLISH","rsi":55.0},"4h":{"trend":"BULLISH","rsi":58.0}}
    mtf_short = {"1h":{"trend":"BEARISH","rsi":45.0},"4h":{"trend":"BEARISH","rsi":48.0}}
    def test_lenses(direction, passed_keys):
        return [{"direction":direction,"lens_key":key,"passed":key in passed_keys,"reason":"test"}
                for key in ENTRY_LENS_KEYS]
    long_lenses = test_lenses("LONG", set(ENTRY_LENS_KEYS[:ENTRY_MIN_LENS_PASSES]))
    short_lenses = test_lenses("SHORT", set(ENTRY_LENS_KEYS[:ENTRY_MIN_LENS_PASSES + 1]))
    # V2.2 deterministic tiers: full only with strong LENS + quality + aligned 4h/1d EMA200.
    original_quality_scorer = trade_intelligence.score_entry_quality
    original_min_lens_passes = ENTRY_MIN_LENS_PASSES
    try:
        ENTRY_MIN_LENS_PASSES = 2
        trade_intelligence.score_entry_quality = lambda *args, **kwargs: {"score": 80.0, "grade": "A"}
        aligned_context = {
            "4h": {"close": 110.0, "ema200": 100.0},
            "1d": {"close": 110.0, "ema200": 100.0},
        }
        full = local_entry_analysis_v22("LONG", {}, aligned_context,
                                        test_lenses("LONG", set(ENTRY_LENS_KEYS[:10])))
        assert full["decision"] == "APPROVE" and full["size_multiplier"] == 1.0, full
        reduced_context = {**aligned_context, "1d": {"close": 90.0, "ema200": 100.0}}
        reduced = local_entry_analysis_v22("LONG", {}, reduced_context,
                                           test_lenses("LONG", set(ENTRY_LENS_KEYS[:8])))
        assert reduced["decision"] == "APPROVE_REDUCED" and reduced["size_multiplier"] == 0.5, reduced
        probe = local_entry_analysis_v22(
            "LONG", {}, aligned_context,
            test_lenses("LONG", set(ENTRY_LENS_KEYS[:ENTRY_MIN_LENS_PASSES]))
        )
        assert probe["decision"] == "WAIT" and probe["size_multiplier"] == 0.0, probe
        blocked = local_entry_analysis_v22("LONG", {}, aligned_context,
                                           test_lenses("LONG", set(ENTRY_LENS_KEYS[:1])))
        assert blocked["decision"] == "BLOCK" and blocked["size_multiplier"] == 0.0, blocked
        checks.append("LOCAL ENTRY ANALYSIS V2.2: full/reduced/wait/block entry tiers")
    finally:
        trade_intelligence.score_entry_quality = original_quality_scorer
        ENTRY_MIN_LENS_PASSES = original_min_lens_passes
    assert entry_gate("LONG", long_bar, 0.72, mtf_long, long_lenses, "TESTUSDT")[0], "LONG final gate rejected a valid LENS packet"
    checks.append("LONG entry gate with direction-specific LENS confirmations")
    assert entry_gate("SHORT", short_bar, 0.72, mtf_short, short_lenses, "TESTUSDT")[0], "SHORT final gate rejected a valid LENS packet"
    checks.append("SHORT entry gate with pullback and anti-exhaustion confirmation")
    for regression_symbol in ("XRPUSDT", "SHKYNIUSDT"):
        no_lens = test_lenses("SHORT", set())
        blocked, reason = entry_gate("SHORT", short_bar, 0.95, mtf_short, no_lens, regression_symbol)
        assert not blocked and "0/15 PASS" in reason, f"{regression_symbol} 0/15 regression was not blocked: {reason}"
    checks.append("XRPUSDT + SHKYNIUSDT regression: 0/15 LENS is BLOCKED despite 95% AI confidence")
    blocked, missing_reason = entry_gate("SHORT", short_bar, 0.95, mtf_short, [], "MISSING-LENS-TEST")
    assert not blocked and "incomplete/ambiguous packet" in missing_reason
    close_ok, close_reason = entry_gate("SHORT", short_bar, 0.95, mtf_short, [], "OPEN-POSITION-TEST", require_lens=False)
    assert close_ok and "close-only reversal" in close_reason
    checks.append("missing/failed LENS preview fails closed for new entries; close-only reversal risk exit remains available")
    sideways_bar = SimpleNamespace(**{**vars(long_bar), "adx": 10.0})
    assert not entry_gate("LONG", sideways_bar, 0.95, mtf_long)[0], "SIDEWAYS regime must block entries"
    high_vol_bar = SimpleNamespace(**{**vars(long_bar), "atr": 4.0})
    assert not entry_gate("LONG", high_vol_bar, 0.95, mtf_long)[0], "HIGH_VOLATILITY regime must block entries"
    weak_bar = SimpleNamespace(**{**vars(long_bar), "adx": 18.0})
    assert not entry_gate("LONG", weak_bar, 0.95, {"1h":{"trend":"BULLISH"},"4h":{"trend":"MIXED"}})[0]
    mixed_bar = SimpleNamespace(**{**vars(long_bar), "adx": 25.0})
    assert not entry_gate("LONG", mixed_bar, 0.95, {"1h":{"trend":"BULLISH"},"4h":{"trend":"MIXED"}})[0]
    unavailable_4h_ok, unavailable_4h_reason = entry_gate(
        "LONG", long_bar, 0.95, {"1h":{"trend":"BULLISH"},"4h":{"trend":"UNAVAILABLE"}}
    )
    assert not unavailable_4h_ok and "4h confirmation unavailable" in unavailable_4h_reason
    checks.append("SIDEWAYS/HIGH_VOLATILITY/WEAK_TREND/MIXED_TREND/4h-unavailable entry blocks")

    # Regression for the 2026-12-22 IndexError: a position-management query
    # must always select the fee field used by fee-adjusted breakeven logic.
    position_test_con = sqlite3.connect(":memory:")
    position_test_con.row_factory = sqlite3.Row
    position_test_con.execute("""CREATE TABLE state (
        symbol TEXT PRIMARY KEY, qty REAL, entry REAL, stop REAL, target REAL,
        last_candle INTEGER, margin REAL, leverage REAL, entry_fee REAL,
        direction TEXT, initial_stop REAL, tp_activated INTEGER, entry_ts TEXT,
        entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
        entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL DEFAULT 0, mae_r REAL DEFAULT 0,
        mfe_pct REAL DEFAULT 0, mae_pct REAL DEFAULT 0, entry_quality_score REAL,
        entry_quality_json TEXT, entry_regime TEXT, entry_rsi REAL, portfolio_risk_pct_at_entry REAL,
        exit_policy TEXT DEFAULT 'LEGACY', exit_peak_price REAL, exit_trough_price REAL,
        exit_be_triggered INTEGER DEFAULT 0, exit_trailing_active INTEGER DEFAULT 0, exit_last_candle_open_ms INTEGER
    )""")
    position_test_con.execute(
        "INSERT INTO state(symbol,qty,entry,stop,target,last_candle,margin,leverage,entry_fee,direction,initial_stop,tp_activated,entry_ts,entry_build_version,entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("TESTUSDT", 2.0, 100.0, 102.0, 96.0, 123, 10.0, 10.0,
         0.11, "SHORT", 102.0, 0, "2026-12-22T00:00:00+00:00",
         "5.10.3", 0.91, "passed: test", "test rationale", "{}")
    )
    position_row = load_position_state(position_test_con, "TESTUSDT")
    assert position_row is not None
    assert "entry_fee" in position_row.keys() and abs(float(position_row["entry_fee"]) - 0.11) < 1e-12
    assert "entry_ts" in position_row.keys() and position_row["entry_ts"]
    assert position_row["entry_build_version"] == "5.10.3"
    assert position_row["entry_confidence"] == 0.91
    assert position_row["entry_gate_reason"] == "passed: test"
    assert position_row["entry_analysis_json"] == "{}"
    # Exercise the exact field read that previously failed in ADJUST_SL.
    entry_fee_for_be = float(position_row["entry_fee"] or 0)
    assert entry_fee_for_be == 0.11
    position_test_con.close()

    # Verify that entry provenance is copied to the closed-trade record.
    close_test_con = sqlite3.connect(":memory:")
    close_test_con.row_factory = sqlite3.Row
    close_test_con.execute("""CREATE TABLE state (
        symbol TEXT PRIMARY KEY, cash REAL DEFAULT 0, qty REAL, entry REAL, stop REAL,
        target REAL, last_candle INTEGER, margin REAL, leverage REAL, entry_fee REAL,
        direction TEXT, initial_stop REAL, tp_activated INTEGER, entry_ts TEXT,
        entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
        entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL DEFAULT 0, mae_r REAL DEFAULT 0,
        mfe_pct REAL DEFAULT 0, mae_pct REAL DEFAULT 0, entry_quality_score REAL,
        entry_quality_json TEXT, entry_regime TEXT, entry_rsi REAL, portfolio_risk_pct_at_entry REAL,
        exit_policy TEXT DEFAULT 'LEGACY', exit_peak_price REAL, exit_trough_price REAL,
        exit_be_triggered INTEGER DEFAULT 0, exit_trailing_active INTEGER DEFAULT 0, exit_last_candle_open_ms INTEGER
    )""")
    close_test_con.execute("""CREATE TABLE portfolio (
        id INTEGER PRIMARY KEY, cash REAL, starting_capital REAL
    )""")
    close_test_con.execute("""CREATE TABLE position_risk (
        symbol TEXT PRIMARY KEY, liquidation_price REAL
    )""")
    close_test_con.execute("""CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, entry_ts TEXT, exit_ts TEXT,
        entry REAL, exit REAL, qty REAL, pnl REAL, reason TEXT, direction TEXT,
        entry_stop REAL, initial_stop REAL, target REAL, margin REAL, leverage REAL,
        entry_fee REAL, exit_fee REAL, tp_activated INTEGER, liquidation_price REAL,
        entry_build_version TEXT, entry_confidence REAL, entry_gate_reason TEXT,
        entry_rationale TEXT, entry_analysis_json TEXT, mfe_r REAL DEFAULT 0, mae_r REAL DEFAULT 0,
        mfe_pct REAL DEFAULT 0, mae_pct REAL DEFAULT 0, entry_quality_score REAL,
        entry_quality_json TEXT, entry_regime TEXT, entry_rsi REAL, portfolio_risk_pct_at_entry REAL,
        exit_policy TEXT, exit_stage TEXT, exit_be_triggered INTEGER, exit_trailing_active INTEGER,
        exit_peak_price REAL, exit_trough_price REAL
    )""")
    close_test_con.execute("""CREATE TABLE entry_cooldowns (
        symbol TEXT PRIMARY KEY, closed_at TEXT, cooldown_until TEXT, close_reason TEXT, pnl REAL
    )""")
    close_test_con.execute("INSERT INTO portfolio VALUES(1,190.0,200.0)")
    close_test_con.execute(
        "INSERT INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee,direction,initial_stop,tp_activated,entry_ts,entry_build_version,entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json,mfe_r,mae_r,mfe_pct,mae_pct,entry_quality_score,entry_quality_json,entry_regime,entry_rsi,portfolio_risk_pct_at_entry) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("TESTUSDT",0.0,2.0,100.0,102.0,96.0,123,10.0,10.0,0.11,"SHORT",102.0,0,
         "2026-12-22T00:00:00+00:00","5.10.3",0.91,"passed: test","test rationale",'{"lens":[]}',0,0,0,0,78.0,'{"score":78}','STRONG_TREND',42.0,1.2))
    close_test_con.execute("UPDATE state SET exit_policy=?,exit_be_triggered=1,exit_trailing_active=1,exit_peak_price=110.0,exit_trough_price=90.0 WHERE symbol='TESTUSDT'", (EXIT_POLICY_THREE_STAGE,))
    close_test_con.commit()
    close_position(close_test_con, "TESTUSDT", 102.0, "HARD_STOP_LOSS")
    closed_audit = close_test_con.execute(
        "SELECT entry_build_version,entry_confidence,entry_gate_reason,entry_rationale,entry_analysis_json FROM trades WHERE symbol='TESTUSDT'"
    ).fetchone()
    assert closed_audit is not None and closed_audit["entry_build_version"] == "5.10.3"
    assert abs(float(closed_audit["entry_confidence"]) - 0.91) < 1e-12
    assert closed_audit["entry_gate_reason"] == "passed: test" and closed_audit["entry_analysis_json"] == '{"lens":[]}'
    exit_audit = close_test_con.execute("SELECT exit_policy,exit_stage,exit_be_triggered,exit_trailing_active,exit_peak_price,exit_trough_price FROM trades WHERE symbol='TESTUSDT'").fetchone()
    assert exit_audit["exit_policy"] == EXIT_POLICY_THREE_STAGE and exit_audit["exit_stage"] == "TRAILING"
    assert exit_audit["exit_be_triggered"] == 1 and exit_audit["exit_trailing_active"] == 1
    assert abs(exit_audit["exit_peak_price"] - 110.0) < 1e-12
    assert close_test_con.execute("SELECT exit_policy,exit_be_triggered,exit_trailing_active FROM state WHERE symbol='TESTUSDT'").fetchone()[0] == "LEGACY"
    checks.append("closed trades persist 3-stage exit policy, stage and peak/trough audit fields")

    # End-to-end closed-15m processing: BE arms, trailing ratchets, then SL closes.
    close_test_con.execute("CREATE TABLE decisions(ts TEXT,symbol TEXT,action TEXT,confidence REAL,reason TEXT,price REAL,stop REAL,target REAL,equity REAL)")
    close_test_con.execute("INSERT INTO state(symbol,cash,qty,entry,stop,target,last_candle,margin,leverage,entry_fee,direction,initial_stop,tp_activated,entry_ts,exit_policy,exit_peak_price,exit_trough_price,exit_be_triggered,exit_trailing_active,exit_last_candle_open_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("TEST2USDT",0,1.0,100.0,98.0,None,1000,10.0,10.0,0.055,"LONG",98.0,0,"2026-12-24T00:00:00+00:00",EXIT_POLICY_THREE_STAGE,100.0,100.0,0,0,1000))
    close_test_con.commit()
    import pandas as _pd
    bars = _pd.DataFrame([
        {"open_time":1001,"close_time":900000,"open":100.0,"high":101.1,"low":99.8,"close":100.8},
        {"open_time":900001,"close_time":1800000,"open":100.8,"high":102.3,"low":100.5,"close":101.9},
        {"open_time":1800001,"close_time":2700000,"open":101.9,"high":102.0,"low":101.0,"close":101.2},
    ])
    first_step = process_three_stage_exit_candles(close_test_con,"TEST2USDT",load_position_state(close_test_con,"TEST2USDT"),bars.iloc[:1])
    after_be = load_position_state(close_test_con,"TEST2USDT")
    assert first_step["processed"] == 1 and abs(after_be["stop"]-100.15)<1e-9 and after_be["exit_be_triggered"] == 1
    second_step = process_three_stage_exit_candles(close_test_con,"TEST2USDT",load_position_state(close_test_con,"TEST2USDT"),bars.iloc[:2])
    after_trail = load_position_state(close_test_con,"TEST2USDT")
    assert second_step["processed"] == 1 and after_trail["exit_trailing_active"] == 1
    assert abs(after_trail["stop"]-102.3*0.992)<1e-9
    third_step = process_three_stage_exit_candles(close_test_con,"TEST2USDT",load_position_state(close_test_con,"TEST2USDT"),bars)
    assert third_step["closed"] and close_test_con.execute("SELECT COUNT(*) FROM trades WHERE symbol='TEST2USDT'").fetchone()[0] == 1
    checks.append("end-to-end closed-15m LONG: initial SL -> BE -> trailing -> SL exit")
    close_test_con.close()
    checks.append("closed trades retain entry build, confidence, gate reason, rationale and full entry analysis")

    checks.append("position-management state query always includes entry_fee and entry_ts (IndexError regression)")

    # Local trade-intelligence regression tests; these never call OpenAI or Bybit.
    short_rsi_good = trade_intelligence.score_entry_quality("SHORT", {"close": 96, "ema20": 97, "ema50": 98,
        "macd_hist": -0.5, "rsi": 42, "adx": 28, "atr": 1.0, "volume_ratio": 1.3},
        {"1h":{"trend":"BEARISH"},"4h":{"trend":"BEARISH"}}, long_lenses)
    short_rsi_oversold = trade_intelligence.score_entry_quality("SHORT", {"close": 96, "ema20": 97, "ema50": 98,
        "macd_hist": -0.5, "rsi": 24, "adx": 28, "atr": 1.0, "volume_ratio": 1.3},
        {"1h":{"trend":"BEARISH"},"4h":{"trend":"BEARISH"}}, long_lenses)
    assert short_rsi_good["score"] > short_rsi_oversold["score"]
    assert short_rsi_good["short_rsi_preferred_35_50"] is True
    assert short_rsi_good["mode"] == "ADVISORY_ONLY"
    short_high_adx = trade_intelligence.score_entry_quality("SHORT", {"close":96,"ema20":97,"ema50":98,
        "macd_hist":-0.5,"rsi":42,"adx":48,"atr":1.0,"volume_ratio":1.3},
        {"1h":{"trend":"BEARISH"},"4h":{"trend":"BEARISH"}}, long_lenses)
    assert short_high_adx["score"] < short_rsi_good["score"]
    checks.append("SHORT RSI 35-50 adds advisory score; ADX >40 adds late-trend caution; neither is a hard gate")
    long_exc = trade_intelligence.excursion_from_bar("LONG",100,98,104,97)
    short_exc = trade_intelligence.excursion_from_bar("SHORT",100,102,103,96)
    assert abs(long_exc["mfe_r"]-2.0)<1e-9 and abs(long_exc["mae_r"]-1.5)<1e-9
    assert abs(short_exc["mfe_r"]-2.0)<1e-9 and abs(short_exc["mae_r"]-1.5)<1e-9
    checks.append("MAE/MFE excursion calculation for LONG and SHORT")

    # Verify local specialist agents are deterministic and explicitly no-API.
    specialists = trade_intelligence.run_local_specialist_agents("SHORT", {"close":96,"ema20":97,"ema50":98,
        "macd_hist":-0.5,"rsi":42,"adx":28,"atr":1.0,"volume_ratio":1.3},
        {"1h":{"trend":"BEARISH"},"4h":{"trend":"BEARISH"}}, short_lenses)
    assert specialists["mode"] == "LOCAL_RULES_NO_API" and "Entry Quality" in specialists["agents"]
    checks.append("local specialist agents + coordinator run without paid API calls")

    # Portfolio risk budget is a separate control from the per-symbol max-position count.
    risk_test = sqlite3.connect(":memory:")
    risk_test.row_factory = sqlite3.Row
    risk_test.execute("CREATE TABLE state(symbol TEXT PRIMARY KEY,direction TEXT,qty REAL,entry REAL,stop REAL)")
    risk_test.execute("CREATE TABLE market_candles(symbol TEXT,candle_ts TEXT,close REAL,PRIMARY KEY(symbol,candle_ts))")
    risk_test.execute("INSERT INTO state VALUES('OPEN1USDT','SHORT',2,100,98)")
    allowed_risk, reason_risk, detail_risk = trade_intelligence.portfolio_risk_gate(
        risk_test, "NEWUSDT", "SHORT", 2, 100, 98, 100, 5.0
    )
    assert not allowed_risk and "Portfolio risk limit" in reason_risk and detail_risk["risk_pct_equity"] > 5.0
    allowed_small, reason_small, _ = trade_intelligence.portfolio_risk_gate(
        risk_test, "NEWUSDT", "SHORT", 0.25, 100, 98, 100, 5.0
    )
    assert allowed_small, reason_small
    risk_test.execute("UPDATE state SET stop=NULL WHERE symbol='OPEN1USDT'")
    missing_stop_allowed, missing_stop_reason, _ = trade_intelligence.portfolio_risk_gate(
        risk_test, "NEWUSDT", "SHORT", 0.25, 100, 98, 100, 5.0
    )
    assert not missing_stop_allowed and "missing a valid stop" in missing_stop_reason
    risk_test.close()
    checks.append("portfolio stop-risk budget blocks excess aggregate risk, allows in-budget candidates and fails closed on missing existing stops")

    # OHLC persistence uses candle close timestamps and creates the source bars for
    # later MFE/MAE updates and conservative replay.
    import pandas as pd
    candle_test = sqlite3.connect(":memory:")
    candle_test.row_factory = sqlite3.Row
    candle_test.execute("CREATE TABLE market_candles(symbol TEXT,candle_ts TEXT,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,candle_ts))")
    candle_test.execute("CREATE TABLE trade_ohlc_bars(symbol TEXT,candle_ts TEXT,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,candle_ts))")
    candle_test.execute("CREATE TABLE state(symbol TEXT,qty REAL,entry REAL,initial_stop REAL,direction TEXT,mfe_r REAL,mae_r REAL,mfe_pct REAL,mae_pct REAL)")
    candle_test.execute("INSERT INTO state VALUES('OHLCUSDT',1,100,98,'LONG',0,0,0,0)")
    frame = pd.DataFrame([{"open_time":1766400000000,"close_time":1766400899999,"open":100.0,"high":104.0,"low":99.0,"close":103.0,"volume":50.0}])
    stored = trade_intelligence.persist_market_candles(candle_test, "OHLCUSDT", frame)
    ts_value = candle_test.execute("SELECT candle_ts FROM market_candles").fetchone()[0]
    updated = trade_intelligence.update_live_excursions(candle_test, "OHLCUSDT", ts_value, 104.0, 99.0, 103.0)
    candle_test.commit()
    ex_row = candle_test.execute("SELECT mfe_r,mae_r FROM state WHERE symbol='OHLCUSDT'").fetchone()
    ohlc_saved = candle_test.execute("SELECT COUNT(*) FROM trade_ohlc_bars").fetchone()[0]
    assert stored == 1 and updated and ex_row[0] == 2.0 and ex_row[1] == 0.5 and ohlc_saved == 1
    candle_test.close()
    checks.append("closed 15m OHLC stored by close-time; MAE/MFE updated and replay bar copied")

    # Test atomic budget reservations against an isolated in-memory DB; no API call is made.
    original_con = db_connection
    test_con = sqlite3.connect(":memory:")
    test_con.row_factory = sqlite3.Row
    test_con.execute("CREATE TABLE api_usage(id INTEGER PRIMARY KEY,ts TEXT,model TEXT,input_tokens INTEGER,output_tokens INTEGER,cost_usd REAL,cached_input_tokens INTEGER,reasoning_tokens INTEGER)")
    test_con.execute("CREATE TABLE api_budget_reservations(id TEXT PRIMARY KEY,ts TEXT,day_utc TEXT,reserved_usd REAL)")
    db_connection = test_con
    try:
        rid, err = reserve_api_budget(0.001)
        assert rid and err is None, f"budget reservation failed unexpectedly: {err}"
        rid2, err2 = reserve_api_budget(0.001)
        assert rid2 and err2 is None, f"second budget reservation failed unexpectedly: {err2}"
        release_api_budget(rid)
        release_api_budget(rid2)
        assert test_con.execute("SELECT COUNT(*) FROM api_budget_reservations").fetchone()[0] == 0
        checks.append("atomic API budget reserve/release")

        global SYMBOLS, REQUESTED_SYMBOLS, _ticker_turnover, TOP_LIQUID_SYMBOLS
        global SCAN_BATCH_SIZE, _scan_cursor, _scan_cycle_complete, _scan_pass_number, _scan_pass_started_at
        global _scan_progress_file, _market_selection_file
        old_symbols, old_requested, old_turnover, old_top = SYMBOLS, REQUESTED_SYMBOLS, _ticker_turnover, TOP_LIQUID_SYMBOLS
        old_batch, old_cursor, old_complete = SCAN_BATCH_SIZE, _scan_cursor, _scan_cycle_complete
        old_pass, old_started = _scan_pass_number, _scan_pass_started_at
        old_progress_file, old_selection_file = _scan_progress_file, _market_selection_file
        SYMBOLS = [f"COIN{i:02d}USDT" for i in range(30)]
        REQUESTED_SYMBOLS = []
        _ticker_turnover = {sym: float(i) for i, sym in enumerate(SYMBOLS)}
        SCAN_BATCH_SIZE = 20
        _scan_cursor = 0
        _scan_pass_number = 0
        _scan_cycle_complete = True
        _scan_progress_file = Path("/tmp/autotrading_v597_scan_status_test.json")
        _market_selection_file = Path("/tmp/autotrading_v597_no_market_selection.json")
        try: _market_selection_file.unlink()
        except FileNotFoundError: pass
        test_con.execute("CREATE TABLE state(symbol TEXT PRIMARY KEY,qty REAL DEFAULT 0,cash REAL DEFAULT 0,entry REAL,stop REAL,target REAL,last_candle INTEGER,margin REAL DEFAULT 0,leverage REAL DEFAULT 1,entry_fee REAL DEFAULT 0)")
        test_con.execute("CREATE TABLE entry_cooldowns(symbol TEXT PRIMARY KEY,cooldown_until TEXT,close_reason TEXT)")
        cycle1 = symbols_for_scan_cycle(test_con)
        assert len(cycle1) == 20 and cycle1[0] == "COIN29USDT" and cycle1[-1] == "COIN10USDT", cycle1
        assert not _scan_cycle_complete and _scan_cursor == 20
        cycle2 = symbols_for_scan_cycle(test_con)
        assert len(cycle2) == 10 and _scan_cycle_complete and _scan_cursor == 0, cycle2
        assert test_con.execute("SELECT COUNT(*) FROM state").fetchone()[0] == 30
        REQUESTED_SYMBOLS = ["COIN01USDT", "COIN02USDT", "COIN03USDT"]
        _market_selection_file.write_text(json.dumps({"scan_mode":"ALL"}), encoding="utf-8")
        assert configured_scan_universe()[0] == "ALL" and len(configured_scan_universe()[1]) == 30
        _market_selection_file.write_text(json.dumps({"scan_mode":"TOP_LIQUID"}), encoding="utf-8")
        legacy_mode, legacy_symbols = configured_scan_universe()
        assert legacy_mode == "ALL" and len(legacy_symbols) == 30, (legacy_mode, len(legacy_symbols))
        _market_selection_file.unlink()
        _scan_cursor = 0
        selected_cycle = symbols_for_scan_cycle(test_con)
        assert set(selected_cycle) == set(REQUESTED_SYMBOLS), selected_cycle
        test_con.execute("UPDATE state SET qty=1 WHERE symbol='COIN29USDT'")
        reason = max_open_trades_block_reason(test_con, 1)
        assert reason == "Blocked: Max opened trades (1/1)", reason
        blockers = entry_execution_block_reasons(
            test_con, "COIN01USDT", now_utc="2026-01-01T00:00:00+00:00", paused=False, max_positions=1
        )
        assert blockers == ["Blocked: Max opened trades (1/1)"], blockers
        test_con.execute(
            "INSERT OR REPLACE INTO entry_cooldowns(symbol,cooldown_until,close_reason) VALUES(?,?,?)",
            ("COIN01USDT", "2026-01-01T00:30:00+00:00", "TEST_EXIT")
        )
        combined = entry_execution_block_reasons(
            test_con, "COIN01USDT", now_utc="2026-01-01T00:00:00+00:00", paused=True, max_positions=1
        )
        assert len(combined) == 3 and combined[0] == "Blocked: Max opened trades (1/1)", combined
        test_con.commit()
        SYMBOLS, REQUESTED_SYMBOLS, _ticker_turnover, TOP_LIQUID_SYMBOLS = old_symbols, old_requested, old_turnover, old_top
        SCAN_BATCH_SIZE, _scan_cursor, _scan_cycle_complete = old_batch, old_cursor, old_complete
        _scan_pass_number, _scan_pass_started_at = old_pass, old_started
        _scan_progress_file, _market_selection_file = old_progress_file, old_selection_file
        try: Path("/tmp/autotrading_v597_scan_status_test.json").unlink()
        except FileNotFoundError: pass
        checks.append("full-universe rotating batches + explicit selected markets + execution-only cap/cooldown/pause reasons")

        old_daily = MAX_DAILY_API_SPEND_USD
        MAX_DAILY_API_SPEND_USD = 0.0015
        rid3, err3 = reserve_api_budget(0.001)
        assert rid3 and err3 is None, f"first hard-cap reservation failed: {err3}"
        rid4, err4 = reserve_api_budget(0.001)
        assert rid4 is None and "Daily API budget cap" in err4, f"daily hard cap not enforced: {err4}"
        release_api_budget(rid3)
        MAX_DAILY_API_SPEND_USD = old_daily
        checks.append("daily hard-cap rejection")
    finally:
        test_con.close()
        db_connection = original_con

    print("SELF-TEST PASSED: " + ", ".join(checks))
    print("No exchange orders and no API calls were made.")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        run_self_tests()
    else:
        main()
