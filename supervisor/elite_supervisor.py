#!/usr/bin/env python3
"""Read-only health and evidence report for the PAPER trading project.

This process never imports the trading application, calls an exchange, changes
SQLite data, edits a strategy, or starts/stops a trading process. It reads the
configured PAPER database, the Forward PAPER database, scan status, and the
existing resource monitor, then writes only supervisor/reports/latest.*.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_ROOT = Path(__file__).resolve().parents[1]


def _iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _age_seconds(value: Any, now: datetime) -> float | None:
    parsed = _iso_dt(value)
    return max(0.0, (now - parsed).total_seconds()) if parsed else None


def _active_version(root: Path) -> tuple[str, Path]:
    active = root / "current"
    try:
        resolved = active.resolve(strict=True)
    except OSError:
        resolved = active
    version = resolved.name
    if not re.fullmatch(r"v?\d+(?:\.\d+)+", version, flags=re.IGNORECASE):
        try:
            version = (resolved / "VERSION").read_text(encoding="utf-8").strip()
        except OSError:
            version = "UNKNOWN"
    return version.upper().lstrip("V") if version != "UNKNOWN" else version, resolved


def _configured_db_path(root: Path, active_dir: Path) -> Path:
    """Read only DB_PATH from the root .env; never load or print other values."""
    value = os.environ.get("DB_PATH")
    if not value:
        env_file = root / ".env"
        try:
            for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if stripped.startswith("export "):
                    stripped = stripped[7:].lstrip()
                if not stripped.startswith("DB_PATH="):
                    continue
                value = stripped.split("=", 1)[1].strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                break
        except OSError:
            value = None
    path = Path(value or "paper_trading.sqlite3").expanduser()
    return path if path.is_absolute() else active_dir / path


def _readonly_db(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"DB nerasta: {path}")
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    con.execute("PRAGMA busy_timeout=2000")
    return con


def _table_exists(con: sqlite3.Connection, table: str) -> bool:
    row = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return row is not None


def _open_position_metrics(con: sqlite3.Connection, now: datetime) -> list[dict[str, Any]]:
    """Read open PAPER positions, mark-price risk and the latest 15m snapshot."""
    if not _table_exists(con, "state"):
        return []
    state_columns = {row[1] for row in con.execute("PRAGMA table_info(state)")}
    required = {"symbol", "qty", "entry", "stop", "direction"}
    if not required.issubset(state_columns):
        return []

    optional = (
        "target", "margin", "leverage", "entry_fee", "entry_ts", "entry_build_version", "last_candle",
        "entry_confidence", "mfe_pct", "mae_pct", "exit_policy", "tp_activated",
        "exit_be_triggered", "exit_trailing_active",
    )
    selected = ["symbol", "qty", "entry", "stop", "direction"] + [c for c in optional if c in state_columns]
    rows = con.execute(
        f"SELECT {','.join(selected)} FROM state WHERE ABS(COALESCE(qty,0))>0 ORDER BY symbol"
    ).fetchall()
    result: list[dict[str, Any]] = []
    has_risk = _table_exists(con, "position_risk")
    has_snapshots = _table_exists(con, "market_snapshots")
    has_bars = _table_exists(con, "trade_ohlc_bars")
    has_market_candles = _table_exists(con, "market_candles")
    has_mtf = _table_exists(con, "market_mtf_candles")

    for row in rows:
        symbol = str(row["symbol"] or "").upper()
        item: dict[str, Any] = {
            "symbol": symbol,
            "direction": str(row["direction"] or "").upper(),
            "quantity": row["qty"],
            "entry": row["entry"],
            "stop": row["stop"],
        }
        for key in optional:
            if key in row.keys():
                item[key] = row[key]

        risk = None
        if has_risk:
            risk_columns = {r[1] for r in con.execute("PRAGMA table_info(position_risk)")}
            risk_fields = [c for c in ("updated_at", "mark_price", "liquidation_price", "distance_pct", "status") if c in risk_columns]
            if "symbol" in risk_columns and risk_fields:
                risk_row = con.execute(
                    f"SELECT {','.join(risk_fields)} FROM position_risk WHERE symbol=?", (symbol,)
                ).fetchone()
                risk = dict(risk_row) if risk_row else None
        item["risk"] = risk
        mark = None
        if risk and risk.get("mark_price") not in (None, ""):
            try:
                candidate = float(risk["mark_price"])
                if candidate > 0:
                    mark = candidate
            except (TypeError, ValueError, OverflowError):
                pass
        if risk:
            item["mark_age_seconds"] = round(_age_seconds(risk.get("updated_at"), now), 1) if _iso_dt(risk.get("updated_at")) else None
        item["mark_price"] = mark

        try:
            last_candle = int(item.get("last_candle") or 0)
            if last_candle > 0:
                # state.last_candle stores the 15m candle open time, so add one interval
                # before comparing it with wall time to measure management lag.
                close_ms = last_candle + 15 * 60 * 1000 - 1
                item["position_candle_close_age_seconds"] = round(max(0.0, now.timestamp() - close_ms / 1000), 1)
            else:
                item["position_candle_close_age_seconds"] = None
        except (TypeError, ValueError, OverflowError):
            item["position_candle_close_age_seconds"] = None

        if has_snapshots:
            snapshot = con.execute(
                "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,action,gate_passed "
                "FROM market_snapshots WHERE symbol=? ORDER BY ts DESC LIMIT 1", (symbol,)
            ).fetchone()
            if snapshot:
                snap = dict(snapshot)
                item["snapshot"] = snap
                item["snapshot_age_seconds"] = round(_age_seconds(snap.get("ts"), now), 1) if _iso_dt(snap.get("ts")) else None
                side = item["direction"]
                try:
                    price = float(snap.get("price"))
                    ema20 = float(snap.get("ema20"))
                    ema50 = float(snap.get("ema50"))
                    macd = float(snap.get("macd_hist"))
                    item["short_term_countertrend"] = (
                        price > ema20 and price > ema50 and macd > 0 if side == "SHORT" else
                        price < ema20 and price < ema50 and macd < 0 if side == "LONG" else None
                    )
                except (TypeError, ValueError, OverflowError):
                    item["short_term_countertrend"] = None

        candidate_bars: list[dict[str, Any]] = []
        if has_bars:
            bar = con.execute(
                "SELECT candle_ts,open,high,low,close FROM trade_ohlc_bars WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",
                (symbol,),
            ).fetchone()
            if bar:
                candidate_bars.append({**dict(bar), "source": "trade_ohlc_bars"})
        if has_market_candles:
            bar = con.execute(
                "SELECT candle_ts,open,high,low,close FROM market_candles WHERE symbol=? ORDER BY candle_ts DESC LIMIT 1",
                (symbol,),
            ).fetchone()
            if bar:
                candidate_bars.append({**dict(bar), "source": "market_candles"})
        item["latest_15m_bar"] = max(candidate_bars, key=lambda x: str(x.get("candle_ts") or "")) if candidate_bars else None

        if has_mtf:
            latest_mtf: dict[str, Any] = {}
            now_ms = int(now.timestamp() * 1000)
            for timeframe in ("1h", "4h", "1d"):
                candle = con.execute(
                    "SELECT candle_open_ms,candle_close_ms,open,high,low,close,volume,first_seen_ts "
                    "FROM market_mtf_candles WHERE symbol=? AND timeframe=? AND candle_close_ms<=? "
                    "ORDER BY candle_close_ms DESC LIMIT 1",
                    (symbol, timeframe, now_ms),
                ).fetchone()
                if not candle:
                    continue
                candle_item = dict(candle)
                close_ms = candle_item.get("candle_close_ms")
                try:
                    close_dt = datetime.fromtimestamp(float(close_ms) / 1000, tz=timezone.utc)
                    candle_item["closed_at"] = close_dt.isoformat()
                    candle_item["age_seconds"] = round(max(0.0, (now - close_dt).total_seconds()), 1)
                    open_price, close_price = float(candle_item["open"]), float(candle_item["close"])
                    candle_item["change_pct"] = round((close_price / open_price - 1) * 100, 4) if open_price > 0 else None
                except (TypeError, ValueError, OverflowError, OSError):
                    candle_item["closed_at"] = None
                    candle_item["age_seconds"] = None
                    candle_item["change_pct"] = None
                latest_mtf[timeframe] = candle_item
            item["latest_mtf_closed"] = latest_mtf

        try:
            qty, entry = float(row["qty"]), float(row["entry"])
            fee_in = float(row["entry_fee"] or 0) if "entry_fee" in row.keys() else 0.0
            margin = float(row["margin"] or 0) if "margin" in row.keys() else 0.0
            stop = float(row["stop"])
            side = item["direction"]
            if mark is not None and qty > 0 and entry > 0 and side in {"LONG", "SHORT"}:
                sign = 1.0 if side == "LONG" else -1.0
                gross = sign * qty * (mark - entry)
                exit_fee_est = qty * mark * 0.00055
                net_est = gross - fee_in - exit_fee_est
                item["gross_unrealized_usdt"] = round(gross, 6)
                item["estimated_net_usdt"] = round(net_est, 6)
                item["estimated_net_margin_roi_pct"] = round(100 * net_est / margin, 3) if margin > 0 else None
                stop_crossed = mark <= stop if side == "LONG" else mark >= stop
                stop_gap = (mark - stop) / mark * 100 if side == "LONG" else (stop - mark) / mark * 100
                item["stop_crossed_by_mark"] = bool(stop_crossed)
                item["stop_gap_pct"] = round(stop_gap, 3)
        except (TypeError, ValueError, OverflowError):
            item["calculation_error"] = "invalid stored position or price"
        result.append(item)
    return result


def _paper_metrics(path: Path, active_version: str, now: datetime) -> dict[str, Any]:
    result: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    con = _readonly_db(path)
    try:
        result["size_bytes"] = path.stat().st_size
        if _table_exists(con, "trades"):
            columns = {row[1] for row in con.execute("PRAGMA table_info(trades)")}
            version_col = "entry_build_version" if "entry_build_version" in columns else None
            pnl_col = "pnl" if "pnl" in columns else None
            exit_col = "exit_ts" if "exit_ts" in columns else None
            if pnl_col and exit_col:
                row = con.execute(
                    "SELECT COUNT(*) AS n, COALESCE(SUM(pnl),0) AS pnl, "
                    "SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END) AS wins, "
                    "SUM(CASE WHEN pnl>0 THEN pnl ELSE 0 END) AS gp, "
                    "SUM(CASE WHEN pnl<0 THEN -pnl ELSE 0 END) AS gl "
                    "FROM trades WHERE exit_ts IS NOT NULL AND " +
                    ("entry_build_version IN (?,?)" if version_col else "1=1"),
                    (active_version, "V" + active_version) if version_col else (),
                ).fetchone()
                n = int(row["n"] or 0)
                result["active_version_closed_trades"] = n
                result["active_version_realized_pnl_usdt"] = round(float(row["pnl"] or 0), 6)
                result["active_version_win_rate_pct"] = round(100 * int(row["wins"] or 0) / n, 2) if n else None
                result["active_version_profit_factor"] = round(float(row["gp"]) / float(row["gl"]), 4) if row["gl"] else None
            else:
                result["trade_metrics"] = "schema_missing_required_columns"
        if _table_exists(con, "state"):
            columns = {row[1] for row in con.execute("PRAGMA table_info(state)")}
            if "qty" in columns:
                result["open_positions"] = int(con.execute("SELECT COUNT(*) FROM state WHERE COALESCE(qty,0)<>0").fetchone()[0])
                result["open_position_details"] = _open_position_metrics(con, now)
        if _table_exists(con, "market_mtf_decision_snapshots"):
            cutoff = (now.timestamp() - 86400) * 1000
            rows = con.execute(
                "SELECT timeframe, MAX(recorded_at) AS last_at, COUNT(*) AS n, "
                "SUM(CASE WHEN status!='OK' THEN 1 ELSE 0 END) AS non_ok, "
                "MAX(source_lag_minutes) AS max_lag, "
                "SUM(CASE WHEN source_candle_close_ms>decision_candle_close_ms THEN 1 ELSE 0 END) AS future_source "
                "FROM market_mtf_decision_snapshots WHERE app_version IN (?,?) "
                "AND decision_candle_close_ms >= ? GROUP BY timeframe",
                (active_version, "V" + active_version, cutoff),
            ).fetchall()
            durations = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}
            by_timeframe = {}
            for row in rows:
                max_lag = float(row["max_lag"]) if row["max_lag"] is not None else None
                expected_max = durations.get(str(row["timeframe"]), 15) + 15
                by_timeframe[str(row["timeframe"])] = {
                    "snapshots": int(row["n"] or 0), "non_ok": int(row["non_ok"] or 0),
                    "max_source_lag_minutes": round(max_lag, 2) if max_lag is not None else None,
                    "expected_max_lag_minutes": expected_max,
                    "over_expected_lag": bool(max_lag is not None and max_lag > expected_max),
                    "future_source_rows": int(row["future_source"] or 0),
                    "latest_recorded_at": row["last_at"],
                }
            latest_at = max((x["latest_recorded_at"] for x in by_timeframe.values() if x["latest_recorded_at"]), default=None)
            result["active_version_mtf_24h"] = {
                "snapshots": sum(x["snapshots"] for x in by_timeframe.values()),
                "non_ok": sum(x["non_ok"] for x in by_timeframe.values()),
                "future_source_rows": sum(x["future_source_rows"] for x in by_timeframe.values()),
                "over_expected_lag_frames": sum(x["over_expected_lag"] for x in by_timeframe.values()),
                "latest_recorded_at": latest_at,
                "latest_age_seconds": round(_age_seconds(latest_at, now), 1) if latest_at else None,
                "by_timeframe": by_timeframe,
            }
        return result
    finally:
        con.close()


def _forward_metrics(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    con = _readonly_db(path)
    try:
        if not _table_exists(con, "strategy_positions"):
            result["error"] = "strategy_positions table missing"
            return result
        rows = con.execute(
            "SELECT strategy_key, COUNT(*) AS n, "
            "SUM(CASE WHEN pnl_usdt>0 THEN 1 ELSE 0 END) AS wins, "
            "SUM(CASE WHEN pnl_usdt>0 THEN pnl_usdt ELSE 0 END) AS gp, "
            "SUM(CASE WHEN pnl_usdt<0 THEN -pnl_usdt ELSE 0 END) AS gl, "
            "COALESCE(SUM(pnl_usdt),0) AS pnl, MAX(exit_ts) AS last_exit "
            "FROM strategy_positions WHERE status='CLOSED' GROUP BY strategy_key"
        ).fetchall()
        strategies = []
        for row in rows:
            n = int(row["n"] or 0)
            gl = float(row["gl"] or 0)
            strategies.append({
                "key": row["strategy_key"], "closed_trades": n,
                "realized_pnl_usdt": round(float(row["pnl"] or 0), 4),
                "win_rate_pct": round(100 * int(row["wins"] or 0) / n, 2) if n else None,
                "profit_factor": round(float(row["gp"] or 0) / gl, 4) if gl else None,
                "last_exit": row["last_exit"],
            })
        result["strategies"] = sorted(strategies, key=lambda x: x["realized_pnl_usdt"], reverse=True)
        result["open_positions"] = int(con.execute("SELECT COUNT(*) FROM strategy_positions WHERE status='OPEN'").fetchone()[0])
        result["closed_positions"] = int(con.execute("SELECT COUNT(*) FROM strategy_positions WHERE status='CLOSED'").fetchone()[0])
        return result
    finally:
        con.close()


def _monitor_metrics(path: Path, now: datetime) -> dict[str, Any]:
    result: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    con = _readonly_db(path)
    try:
        row = con.execute("SELECT * FROM monitor_samples ORDER BY ts DESC LIMIT 1").fetchone()
        if not row:
            result["error"] = "monitor_samples is empty"
            return result
        result.update({
            "age_seconds": round(max(0.0, now.timestamp() - float(row["ts"])), 1),
            "dashboard_pid": row["dashboard_pid"], "bot_pid": row["bot_pid"],
            "scan_at": row["scan_last_at"], "scan_symbols": row["scan_scanned"],
            "scan_universe": row["scan_universe"], "scan_api_errors": row["scan_api_errors"],
            "monitor_error": row["monitor_error"],
        })
        return result
    finally:
        con.close()


def _scanner_metrics(path: Path, now: datetime) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        updated = data.get("updated_at") or data.get("last_cycle_completed_at")
        return {
            "path": str(path), "updated_at": updated,
            "age_seconds": round(_age_seconds(updated, now), 1) if _age_seconds(updated, now) is not None else None,
            "scanned_symbols": data.get("scanned_symbols"), "total_symbols": data.get("total_symbols"),
            "cycle_complete": data.get("cycle_complete"), "scan_mode": data.get("scan_mode"),
        }
    except (OSError, ValueError, TypeError) as exc:
        return {"path": str(path), "error": f"{type(exc).__name__}: {exc}"}


def _service_state() -> str:
    try:
        proc = subprocess.run(
            ["systemctl", "--user", "is-active", "autotrading.service"],
            capture_output=True, text=True, timeout=2, check=False,
        )
        if proc.returncode != 0:
            return "unavailable"
        state = proc.stdout.strip().splitlines()
        return state[0][:40] if state else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unavailable"


def collect_report(root: Path = DEFAULT_ROOT, now: datetime | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    now = now or datetime.now(timezone.utc)
    active_version, active_dir = _active_version(root)
    db_path = _configured_db_path(root, active_dir)
    report: dict[str, Any] = {
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "active_version": active_version,
        "active_directory": str(active_dir),
        "paper_db": {"path": str(db_path), "configured": db_path.exists()},
        "service_state": _service_state(),
        "checks": [],
    }
    checks: list[dict[str, str]] = report["checks"]
    try:
        report["paper"] = _paper_metrics(db_path, active_version, now)
    except (OSError, sqlite3.Error) as exc:
        report["paper"] = {"path": str(db_path), "error": f"{type(exc).__name__}: {exc}"}
        checks.append({"level": "ERROR", "message": "PAPER DB nepavyko perskaityti tik skaitymo režimu."})

    # A DB stored under an older build can be intentional shared history. Never rebind it here.
    if db_path.parent.name.lower().startswith("v") and db_path.parent.resolve() != active_dir.resolve():
        checks.append({
            "level": "WARN",
            "message": f"Aktyvus kodas V{active_version}, o PAPER DB yra {db_path.parent.name} aplanke. Patikrinti, ar bendrinama istorija numatyta.",
        })
    paper_mtf = report.get("paper", {}).get("active_version_mtf_24h", {})
    for position in report.get("paper", {}).get("open_position_details", []):
        age = position.get("mark_age_seconds")
        if position.get("mark_price") is None:
            checks.append({"level": "WARN", "message": f"{position['symbol']} atvirai PAPER pozicijai nėra Mark Price įrašo."})
        elif age is not None and age > 300:
            checks.append({"level": "WARN", "message": f"{position['symbol']} Mark Price įrašas senesnis nei 5 min. ({age:.0f} s)."})
        if position.get("stop_crossed_by_mark"):
            checks.append({"level": "WARN", "message": f"{position['symbol']} Mark Price peržengė saugomą PAPER stopą; patikrinti boto 15m uždarymo būseną."})
        gap = position.get("stop_gap_pct")
        if gap is not None and 0 <= gap < 0.5:
            checks.append({"level": "WARN", "message": f"{position['symbol']} PAPER stopas nuo Mark Price nutolęs tik {gap:.3f}%; artėja prie apsauginės ribos."})
        candle_age = position.get("position_candle_close_age_seconds")
        if candle_age is not None and candle_age > 1200:
            checks.append({"level": "WARN", "message": f"{position['symbol']} boto pozicijos 15m valdymo žvakė atsilieka {candle_age/60:.1f} min. nuo paskutinio uždarymo."})
        if position.get("short_term_countertrend"):
            checks.append({"level": "INFO", "message": f"{position['symbol']} paskutinis 15m snapshotas rodo momentą prieš atviros pozicijos kryptį; tai nėra savarankiškas uždarymo signalas."})
    if paper_mtf.get("non_ok", 0):
        checks.append({"level": "WARN", "message": f"Aktyvios versijos MTF įrašų su ne-OK būsena per 24 h: {paper_mtf['non_ok']}."})
    if paper_mtf.get("future_source_rows", 0):
        checks.append({"level": "ERROR", "message": f"MTF sprendimuose rasti {paper_mtf['future_source_rows']} šaltinio žvakių timestampai vėlesni už sprendimo žvakę."})
    if paper_mtf.get("over_expected_lag_frames", 0):
        checks.append({"level": "WARN", "message": f"MTF source lag viršijo bent vieno timeframe uždaros žvakės amžiaus ribą ({paper_mtf['over_expected_lag_frames']} timeframe)."})
    if paper_mtf.get("snapshots", 0) and (paper_mtf.get("latest_age_seconds") or 0) > 3600:
        checks.append({"level": "WARN", "message": "Aktyvios versijos MTF sprendimų įrašai senesni nei 1 val.; tai gali būti normalu, jei nebuvo sprendimų."})

    forward_path = root / "strategies" / "forward_paper.sqlite3"
    try:
        report["forward_paper"] = _forward_metrics(forward_path)
    except (OSError, sqlite3.Error) as exc:
        report["forward_paper"] = {"path": str(forward_path), "error": f"{type(exc).__name__}: {exc}"}
        checks.append({"level": "WARN", "message": "Forward PAPER DB nepavyko perskaityti tik skaitymo režimu."})

    monitor_path = root / "monitoring_history.sqlite3"
    try:
        report["monitor"] = _monitor_metrics(monitor_path, now)
        if report["monitor"].get("age_seconds", 0) > 120:
            checks.append({"level": "WARN", "message": "Resource monitor neįrašė matavimo ilgiau nei 2 min."})
        if report["monitor"].get("monitor_error"):
            checks.append({"level": "WARN", "message": "Paskutiniame resource monitor įraše yra klaida."})
    except (OSError, sqlite3.Error) as exc:
        report["monitor"] = {"path": str(monitor_path), "error": f"{type(exc).__name__}: {exc}"}
        checks.append({"level": "WARN", "message": "Resource monitor DB nepavyko perskaityti."})

    report["scanner"] = _scanner_metrics(active_dir / "market_scan_status.json", now)
    scan_age = report["scanner"].get("age_seconds")
    if report["scanner"].get("error"):
        checks.append({"level": "WARN", "message": "Nepavyko perskaityti market_scan_status.json."})
    elif scan_age is not None and scan_age > 1800:
        checks.append({"level": "WARN", "message": "Market scanner būsenos įrašas senesnis nei 30 min."})

    if report["service_state"] not in ("active", "activating", "reloading"):
        # A monitor sample with live PIDs can still confirm the processes when the user bus is absent.
        m = report.get("monitor", {})
        if not (m.get("bot_pid") and m.get("dashboard_pid") and m.get("age_seconds", 99999) <= 120):
            checks.append({"level": "ERROR", "message": f"Trading service būsena: {report['service_state']}; naujų monitor PID įrodymų nėra."})
        else:
            checks.append({"level": "INFO", "message": f"systemd būsena nepatvirtinta ({report['service_state']}), bet paskutinis monitor įrašas turi boto ir dashboard PID."})

    report["overall"] = "ERROR" if any(c["level"] == "ERROR" for c in checks) else "WARN" if any(c["level"] == "WARN" for c in checks) else "OK"
    return report


def render_markdown(report: dict[str, Any]) -> str:
    paper = report.get("paper", {})
    mtf = paper.get("active_version_mtf_24h", {})
    monitor = report.get("monitor", {})
    scanner = report.get("scanner", {})
    forward = report.get("forward_paper", {})
    lines = [
        f"# Elite Supervisor — {report['overall']}", "",
        f"- Ataskaita: `{report['generated_at']}` UTC",
        f"- Aktyvi versija: `V{report['active_version']}`",
        f"- PAPER DB: `{report.get('paper_db', {}).get('path', 'n/a')}`",
        f"- systemd būsena: `{report.get('service_state', 'unknown')}`", "",
        "## Veikimo ir duomenų patikros", "",
        f"- Resource monitor: amžius {monitor.get('age_seconds', 'n/a')} s; bot PID `{monitor.get('bot_pid', 'n/a')}`; dashboard PID `{monitor.get('dashboard_pid', 'n/a')}`.",
        f"- Scanner: {scanner.get('scanned_symbols', 'n/a')}/{scanner.get('total_symbols', 'n/a')} simbolių; atnaujinta `{scanner.get('updated_at', 'n/a')}`.",
        f"- V{report['active_version']} MTF per 24 h: {mtf.get('snapshots', 'n/a')} įrašų; ne-OK {mtf.get('non_ok', 'n/a')}; vėlesnio šaltinio žvakių {mtf.get('future_source_rows', 'n/a')}.",
        f"- V{report['active_version']} uždaryti PAPER sandoriai: {paper.get('active_version_closed_trades', 'n/a')}; P/L {paper.get('active_version_realized_pnl_usdt', 'n/a')} USDT; win rate {paper.get('active_version_win_rate_pct', 'n/a')}%; PF {paper.get('active_version_profit_factor', 'n/a')}.",
        f"- Forward PAPER: {forward.get('closed_positions', 'n/a')} uždaryta, {forward.get('open_positions', 'n/a')} atvira; tai atskiri virtualūs portfeliai.", "",
        "## Išvados", "",
    ]
    if report.get("checks"):
        lines.extend(f"- **{c['level']}** — {c['message']}" for c in report["checks"])
    else:
        lines.append("- Kritinių techninių neatitikimų šiame patikrinime nerasta.")
    lines += [
        "- Šie skaičiai yra stebėjimo įrodymai, o ne būsimo pelningumo prognozė. Nepriklausomai Forward PAPER portfeliai nėra faktiniai boto sandoriai.",
        "- Šis prižiūrėtojas tik skaito duomenis. Jis neatidaro sandorių ir nekeičia aktyvaus kodo, strategijos ar DB.",
    ]
    if forward.get("strategies"):
        lines += ["", "## Forward PAPER strategijos (uždarytų virtualių sandorių suvestinė)", "", "| Strategija | Sandoriai | P/L USDT | Win % | PF |", "|---|---:|---:|---:|---:|"]
        for item in forward["strategies"]:
            lines.append(f"| {item['key']} | {item['closed_trades']} | {item['realized_pnl_usdt']:.4f} | {item['win_rate_pct'] if item['win_rate_pct'] is not None else 'n/a'} | {item['profit_factor'] if item['profit_factor'] is not None else 'n/a'} |")
    if mtf.get("by_timeframe"):
        lines += ["", "## MTF šaltinių amžius pagal timeframe", "", "Uždarytos 1h/4h/1d žvakės amžius gali siekti beveik vieno intervalo trukmę; tai savaime nereiškia pasenusio API atsakymo.", "", "| TF | Įrašai | Ne-OK | Max amžius min | Laukiama riba min | Vėlesnis šaltinis |", "|---|---:|---:|---:|---:|---:|"]
        for tf, item in sorted(mtf["by_timeframe"].items()):
            lines.append(f"| {tf} | {item['snapshots']} | {item['non_ok']} | {item['max_source_lag_minutes'] if item['max_source_lag_minutes'] is not None else 'n/a'} | {item['expected_max_lag_minutes']} | {item['future_source_rows']} |")
    positions = paper.get("open_position_details", [])
    if positions:
        lines += ["", "## Atviros pagrindinio PAPER boto pozicijos", "", "Mark Price P/L yra apytikslis: įskaičiuotas įėjimo mokestis ir apytikslis išėjimo taker mokestis, neįskaičiuotas praslydimas ar funding.", "", "| Simbolis | Kryptis | Įėjimas | Mark | Neto P/L est. | ROI nuo maržos | Stop | Iki stopo | Mark amžius s | 15m prieš kryptį |", "|---|---|---:|---:|---:|---:|---:|---:|---:|:---:|"]
        for p in positions:
            lines.append(
                f"| {p['symbol']} | {p['direction']} | {p.get('entry', 'n/a')} | {p.get('mark_price', 'n/a')} | "
                f"{p.get('estimated_net_usdt', 'n/a')} | {p.get('estimated_net_margin_roi_pct', 'n/a')}% | {p.get('stop', 'n/a')} | "
                f"{p.get('stop_gap_pct', 'n/a')}% | {p.get('mark_age_seconds', 'n/a')} | {p.get('short_term_countertrend', 'n/a')} |"
            )
        lines.append("")
        lines.append("5 min. stebėjimas tikrina Mark Price ir DB būseną; žvakių strategijos rodikliai atnaujinami pagal turimus 15m / 1h / 4h uždarymus. Ataskaita pozicijų automatiškai nekeičia.")
        lines += ["", "Uždarytos aukštesnių timeframe žvakės (OHLC; bot signalų ataskaita jas vertina atskirai):"]
        for p in positions:
            mtf = p.get("latest_mtf_closed") or {}
            summary = []
            for tf in ("1h", "4h", "1d"):
                bar = mtf.get(tf)
                if bar:
                    summary.append(f"{tf} close {bar.get('close')} @ {bar.get('closed_at')} ({bar.get('change_pct')}%)")
            if summary:
                lines.append(f"- {p['symbol']}: " + "; ".join(summary))
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], root: Path = DEFAULT_ROOT) -> tuple[Path, Path]:
    output = Path(root) / "supervisor" / "reports"
    output.mkdir(parents=True, exist_ok=True)
    json_path, md_path = output / "latest.json", output / "latest.md"
    json_tmp, md_tmp = output / ".latest.json.tmp", output / ".latest.md.tmp"
    json_tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md_tmp.write_text(render_markdown(report), encoding="utf-8")
    json_tmp.replace(json_path)
    md_tmp.replace(md_path)
    history_path = output / "position_watch_history.jsonl"
    history_item = {
        "generated_at": report.get("generated_at"),
        "active_version": report.get("active_version"),
        "paper_db": report.get("paper_db", {}).get("path"),
        "service_state": report.get("service_state"),
        "open_positions": report.get("paper", {}).get("open_position_details", []),
        "checks": report.get("checks", []),
    }
    with history_path.open("a", encoding="utf-8") as history:
        history.write(json.dumps(history_item, ensure_ascii=False, separators=(",", ":")) + "\n")
    return json_path, md_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="atlikti vieną patikrą (default)")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args()
    report = collect_report(args.root)
    paths = write_report(report, args.root)
    print(f"{report['overall']}: {paths[1]}")
    for check in report["checks"]:
        print(f"{check['level']}: {check['message']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
