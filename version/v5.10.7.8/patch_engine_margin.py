#!/usr/bin/env python3
"""Safely migrate current ai_paper_trader.py to MARGIN%-of-equity sizing."""
from pathlib import Path
import sys

path = Path(sys.argv[1] if len(sys.argv) > 1 else 'ai_paper_trader.py')
text = path.read_text(encoding='utf-8')


def replace_once(old, new, label):
    global text
    count = text.count(old)
    if count != 1:
        raise SystemExit(f'PATCH ABORTED ({label}): expected one match, found {count}. No engine file written.')
    text = text.replace(old, new, 1)


old_config = """# Position notional is a percentage of the CURRENT portfolio equity, not the
# initial deposit. Equity is re-marked before each new entry; leverage only sets
# the required initial margin and ROI denominator.
POSITION_NOTIONAL_PCT = float(os.getenv("POSITION_NOTIONAL_PCT", os.getenv("TRADE_MARGIN_PCT", "10")))
LEVERAGE = float(os.getenv("LEVERAGE", "3"))
MAX_OPEN_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "8"))
if not np.isfinite(POSITION_NOTIONAL_PCT) or not (0.5 <= POSITION_NOTIONAL_PCT <= 100.0):
    raise ValueError("POSITION_NOTIONAL_PCT must be between 0.5 and 100 percent of current equity.")
"""
new_config = """# MARGIN is a percentage of CURRENT marked-to-market virtual equity.
# Position notional = MARGIN * LEVERAGE; leverage scales exposure, not the MARGIN amount.
POSITION_MARGIN_PCT = float(os.getenv("POSITION_MARGIN_PCT", os.getenv("POSITION_NOTIONAL_PCT", os.getenv("TRADE_MARGIN_PCT", "5"))))
LEVERAGE = float(os.getenv("LEVERAGE", "10"))
MAX_OPEN_POSITIONS = int(os.getenv("MAX_OPEN_POSITIONS", "8"))
if not np.isfinite(POSITION_MARGIN_PCT) or not (0.5 <= POSITION_MARGIN_PCT <= 100.0):
    raise ValueError("POSITION_MARGIN_PCT must be between 0.5 and 100 percent of current equity.")
"""
replace_once(old_config, new_config, 'engine margin config')

old_func = """def calculate_equity_percentage_notional(equity, percentage):
    \"\"\"Calculate the target position exposure from the latest virtual account equity.\"\"\"
    eq, pct = float(equity), float(percentage)
    if not np.isfinite(eq) or not np.isfinite(pct) or eq <= 0 or not (0.5 <= pct <= 100.0):
        raise ValueError("Invalid current equity / position notional percentage")
    return eq * pct / 100.0
"""
new_func = """def calculate_equity_percentage_margin(equity, percentage):
    \"\"\"Calculate the reserved MARGIN from the latest virtual account equity.\"\"\"
    eq, pct = float(equity), float(percentage)
    if not np.isfinite(eq) or not np.isfinite(pct) or eq <= 0 or not (0.5 <= pct <= 100.0):
        raise ValueError("Invalid current equity / MARGIN percentage")
    return eq * pct / 100.0


def calculate_notional_from_margin(margin, leverage):
    \"\"\"Position exposure equals reserved MARGIN multiplied by leverage.\"\"\"
    m, lev = float(margin), float(leverage)
    if not np.isfinite(m) or not np.isfinite(lev) or m <= 0 or not (1.0 <= lev <= 10.0):
        raise ValueError("Invalid MARGIN / leverage inputs")
    return m * lev
"""
replace_once(old_func, new_func, 'engine MARGIN helper')

replace_once("""    # Position notional is sized from current marked-to-market equity, not initial deposit.
    current_equity = portfolio_equity(con, _ticker_cache)
    target_notional = calculate_equity_percentage_notional(current_equity, POSITION_NOTIONAL_PCT)
""",
"""    # New PAPER position MARGIN is a share of current marked-to-market equity.
    # The Bybit position notional is that MARGIN multiplied by selected leverage.
    current_equity = portfolio_equity(con, _ticker_cache)
    target_margin = calculate_equity_percentage_margin(current_equity, POSITION_MARGIN_PCT)
    target_notional = calculate_notional_from_margin(target_margin, LEVERAGE)
""", 'new-entry sizing formula')

replace_once("""        logging.info("%s ENTRY BLOCKED: %.4f%% of current equity %.2f = %.4f USDT; Bybit min order is %.4f USDT / %.8f qty",
                     symbol, POSITION_NOTIONAL_PCT, current_equity, target_notional, min_notional, min_qty)""",
"""        logging.info("%s ENTRY BLOCKED: MARGIN %.2f%% of current equity %.2f = %.4f USDT; leverage %.1fx → target notional %.4f USDT; Bybit min order is %.4f USDT / %.8f qty",
                     symbol, POSITION_MARGIN_PCT, current_equity, target_margin, LEVERAGE, target_notional, min_notional, min_qty)""", 'entry blocked sizing log')

replace_once("""    logging.info("%s OPEN %s | entry=%.8f qty=%.6f margin=%.2f notional=%.2f (%.2f%% current equity %.2f) leverage=%.1fx SL=%.8f TP=%.8f LIQ≈%.8f MARK=%.8f MMR=%.3f%% tier=%s",
        symbol,direction,fill,qty,margin,notional,POSITION_NOTIONAL_PCT,current_equity,LEVERAGE,stop,target,
        risk_info["liquidation_price"],risk_info["mark_price"],risk_info["mmr"]*100,risk_info["risk_tier_id"])""",
"""    logging.info("%s OPEN %s | entry=%.8f qty=%.6f MARGIN=%.2f (%.2f%% current equity %.2f) notional=%.2f leverage=%.1fx SL=%.8f TP=%.8f LIQ≈%.8f MARK=%.8f MMR=%.3f%% tier=%s",
        symbol,direction,fill,qty,margin,POSITION_MARGIN_PCT,current_equity,notional,LEVERAGE,stop,target,
        risk_info["liquidation_price"],risk_info["mark_price"],risk_info["mmr"]*100,risk_info["risk_tier_id"])""", 'open position log')

replace_once("""        "V5.8.71 %s MODE + DYNAMIC-EQUITY PAPER started | eligible contracts=%s | top liquid=%s | initial capital=%.2f USDT | current equity=%.2f USDT | position notional=%.2f%% of current equity (initial target %.2f USDT) | leverage=%.1fx | max open positions=%s | daily AI cap=$%.2f lifetime cap=$%.2f | PAPER ONLY",
        TRADING_MODE, len(SYMBOLS), TOP_LIQUID_SYMBOLS, START_BALANCE, startup_equity,
        POSITION_NOTIONAL_PCT, startup_equity * POSITION_NOTIONAL_PCT / 100.0,
        LEVERAGE, MAX_OPEN_POSITIONS, MAX_DAILY_API_SPEND_USD, MAX_API_SPEND_USD""",
"""        "V5.8.94 %s MODE + DYNAMIC-EQUITY PAPER started | eligible contracts=%s | top liquid=%s | initial capital=%.2f USDT | current equity=%.2f USDT | MARGIN=%.2f%% of current equity (initial MARGIN %.2f USDT) | position notional=%.2f USDT at %.1fx | max open positions=%s | daily AI cap=$%.2f lifetime cap=$%.2f | PAPER ONLY",
        TRADING_MODE, len(SYMBOLS), TOP_LIQUID_SYMBOLS, START_BALANCE, startup_equity,
        POSITION_MARGIN_PCT, startup_equity * POSITION_MARGIN_PCT / 100.0,
        startup_equity * POSITION_MARGIN_PCT / 100.0 * LEVERAGE, LEVERAGE,
        MAX_OPEN_POSITIONS, MAX_DAILY_API_SPEND_USD, MAX_API_SPEND_USD""", 'engine startup log')

replace_once("""    assert abs(calculate_equity_percentage_notional(247.77, 10.0) - 24.777) < 1e-9
    assert abs(calculate_equity_percentage_notional(247.77, 5.0) - 12.3885) < 1e-9
    assert abs(round_quantity_down_to_step(123.456789, 0.01) - 123.45) < 1e-9
    checks.append("dynamic notional percentage uses current equity; Bybit qtyStep rounds down")""",
"""    assert abs(calculate_equity_percentage_margin(247.77, 5.0) - 12.3885) < 1e-9
    assert abs(calculate_notional_from_margin(12.3885, 10.0) - 123.885) < 1e-9
    assert abs(calculate_notional_from_margin(calculate_equity_percentage_margin(247.77, 5.0), 10.0) / 247.77 * 100 - 50.0) < 1e-9
    assert abs(round_quantity_down_to_step(123.456789, 0.01) - 123.45) < 1e-9
    checks.append("MARGIN is 5% of current equity; notional = MARGIN x leverage; Bybit qtyStep rounds down")""", 'engine sizing self-tests')

text = text.replace('V5.8.71 three-mode OpenAI/local PAPER trader.', 'V5.8.94 three-mode OpenAI/local PAPER trader with Equity-based MARGIN sizing.', 1)

if 'POSITION_NOTIONAL_PCT' in text and text.count('POSITION_NOTIONAL_PCT') > 1:
    raise SystemExit('PATCH ABORTED: unexpected old POSITION_NOTIONAL_PCT references remain.')
if 'calculate_equity_percentage_notional' in text:
    raise SystemExit('PATCH ABORTED: legacy notional sizing helper remains.')
compile(text, str(path), 'exec')
path.write_text(text, encoding='utf-8')
print('ENGINE MARGIN PATCH OK:', path)
