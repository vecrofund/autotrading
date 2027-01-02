#!/usr/bin/env python3
import os, sys, sqlite3, subprocess, threading, time, webbrowser, shutil, json, math
from pathlib import Path
from datetime import datetime, timezone, timedelta
from flask import Flask, jsonify, render_template_string, request
import requests
import pandas as pd
import hull_alpha_strategy
import indicators as shared_indicators
import strategy_catalog
import strategy_forward
import strategy_history
import trade_intelligence
import bybit_instrument_filter
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent


def _resolve_active_build_version(root_dir: Path = ROOT) -> str:
    """Return the version represented by the active version/ directory.

    The version directory name is the deployment source of truth (for example
    ``version/v5.10.7.2``). VERSION is checked for drift, but never allowed to
    make the dashboard display a different version from the running directory.
    """
    root_path = Path(root_dir).resolve()
    directory_name = root_path.name.strip()
    if directory_name.lower().startswith("v") and len(directory_name) > 1:
        directory_version = directory_name[1:]
        version_file = root_path / "VERSION"
        try:
            stored_version = version_file.read_text(encoding="utf-8").strip()
        except OSError:
            stored_version = ""
        if stored_version:
            normalized_stored = stored_version[1:] if stored_version.lower().startswith("v") else stored_version
            if normalized_stored != directory_version:
                print(
                    "WARNING: dashboard VERSION mismatch: "
                    f"directory={directory_name}, VERSION={stored_version}; "
                    "displaying active directory version.",
                    flush=True,
                )
        return f"V{directory_version}"

    # Development/non-version-directory fallback: use VERSION if available.
    try:
        stored_version = (root_path / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        stored_version = ""
    if stored_version:
        return "V" + stored_version.lstrip("vV")
    return "UNKNOWN"


APP_BUILD_VERSION = _resolve_active_build_version(ROOT)
load_dotenv(ROOT / ".env")
DB_PATH = Path(os.getenv("DB_PATH", "paper_trading.sqlite3"))
if not DB_PATH.is_absolute(): DB_PATH = ROOT / DB_PATH
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

# First run: bring forward the user's existing V5.3 history if V5.5 DB does not exist.
legacy_db = ROOT.parent / "btc_xrp_v5_3_standalone" / "paper_trading.sqlite3"
if not DB_PATH.exists() and legacy_db.exists():
    shutil.copy2(legacy_db, DB_PATH)
    print(f"Imported existing V5.3 paper history from {legacy_db}", flush=True)

app = Flask(__name__)
bot_proc = None
bot_lock = threading.Lock()
PAUSE_FILE = ROOT / ".trading_paused"
bot_log = []
_strategy_history_scan_lock = threading.Lock()
_strategy_history_scan = {
    "running": False, "started_at": None, "finished_at": None,
    "returncode": None, "output": "", "error": None, "output_dir": None
}
BOT_FILE = ROOT / "ai_paper_trader.py"
CONFIG_FILE = ROOT / "selected_markets.json"
SCAN_STATUS_FILE = ROOT / "market_scan_status.json"
SETTINGS_FILE = ROOT / "paper_settings.json"
AI_SETTINGS_FILE = ROOT / "ai_settings.json"
DEFAULT_SETTINGS = {"starting_capital": 200.0, "margin_pct": 5.0, "leverage": 10.0, "max_open_positions": 8}
DEFAULT_AI_SETTINGS = {"mode": "HYBRID", "enabled": True, "daily_budget_usd": 3.00, "lifetime_budget_usd": 4.50,
                       "max_output_tokens": 650, "max_calls_per_hour": 30, "manage_open_positions": True}
BYBIT_BASE_URL = os.getenv("BYBIT_BASE_URL", "https://api.bybit.com")
ASSETS=[]
ALLOWED_SYMBOLS=set()
DEFAULT_SYMBOLS=[]
_assets_cache_at=0.0
_ticker_cache={}
_ticker_mark_cache={}
_ticker_cache_at=0.0
_market_kline_cache = {}
_market_kline_cache_lock = threading.Lock()

# V5.10.6: persistent, low-overhead system / bot resource monitoring.
# Store history outside the version directory so atomic version upgrades retain it.
AUTO_ROOT = ROOT.parent.parent if ROOT.parent.name == "version" else ROOT
MONITOR_DB_PATH = AUTO_ROOT / "monitoring_history.sqlite3"
try:
    MONITOR_SAMPLE_SECONDS = max(10, min(60, int(os.getenv("MONITOR_SAMPLE_SECONDS", "15"))))
except (TypeError, ValueError):
    MONITOR_SAMPLE_SECONDS = 15
_monitor_guard = threading.Lock()
_monitor_started = False
_monitor_cpu_previous = {}
_monitor_host_cpu_previous = None
_monitor_process_started_at = time.time()
_MONITOR_RETENTION_DAYS = 30


def _monitor_init_db():
    MONITOR_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(MONITOR_DB_PATH, timeout=5)
    try:
        con.execute("PRAGMA busy_timeout=5000")
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("""CREATE TABLE IF NOT EXISTS monitor_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            host_cpu_pct REAL, host_cpu_count INTEGER,
            host_load1 REAL, host_load5 REAL, host_load15 REAL,
            host_mem_total_bytes INTEGER, host_mem_available_bytes INTEGER,
            host_mem_used_bytes INTEGER, disk_total_bytes INTEGER,
            disk_used_bytes INTEGER, disk_free_bytes INTEGER,
            dashboard_pid INTEGER, dashboard_cpu_one_core_pct REAL,
            dashboard_cpu_host_pct REAL, dashboard_rss_bytes INTEGER,
            dashboard_vms_bytes INTEGER, dashboard_threads INTEGER,
            dashboard_fds INTEGER, dashboard_uptime_seconds REAL,
            bot_pid INTEGER, bot_cpu_one_core_pct REAL, bot_cpu_host_pct REAL,
            bot_rss_bytes INTEGER, bot_vms_bytes INTEGER, bot_threads INTEGER,
            bot_fds INTEGER, bot_uptime_seconds REAL,
            bot_read_bytes INTEGER, bot_write_bytes INTEGER,
            scan_status_mtime REAL, scan_last_at TEXT,
            scan_scanned INTEGER, scan_universe INTEGER, scan_workers INTEGER,
            scan_batch_size INTEGER, scan_duration_seconds REAL,
            scan_api_errors INTEGER, scan_api_latency_ms REAL,
            db_size_bytes INTEGER, monitor_error TEXT
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_monitor_samples_ts ON monitor_samples(ts)")
        con.commit()
    finally:
        con.close()


def _monitor_parse_proc(pid):
    """Read one Linux process from /proc without psutil or extra packages."""
    if not pid:
        return None
    proc = Path("/proc") / str(int(pid))
    try:
        stat_text = (proc / "stat").read_text(encoding="utf-8")
        close = stat_text.rfind(")")
        fields = stat_text[close + 2:].split()
        if close < 0 or len(fields) < 20:
            return None
        ticks = int(fields[11]) + int(fields[12])  # utime + stime
        start_ticks = int(fields[19])
        hz = float(os.sysconf(os.sysconf_names["SC_CLK_TCK"]))
        uptime_text = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
        system_uptime = float(uptime_text)
        status = (proc / "status").read_text(encoding="utf-8", errors="replace")
        vals = {}
        for line in status.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                vals[k.strip()] = v.strip()
        def kb(name):
            raw = vals.get(name, "").split()
            return int(raw[0]) * 1024 if raw else None
        try:
            fds = len(list((proc / "fd").iterdir()))
        except (OSError, PermissionError):
            fds = None
        io = {}
        try:
            for line in (proc / "io").read_text(encoding="utf-8").splitlines():
                k, v = line.split(":", 1)
                io[k.strip()] = int(v.strip())
        except (OSError, ValueError, PermissionError):
            pass
        return {
            "pid": int(pid), "cpu_ticks": ticks, "start_ticks": start_ticks,
            "rss_bytes": kb("VmRSS"), "vms_bytes": kb("VmSize"),
            "threads": int(vals.get("Threads", "0").split()[0] or 0),
            "fds": fds, "uptime_seconds": max(0.0, system_uptime - start_ticks / hz),
            "read_bytes": io.get("read_bytes"), "write_bytes": io.get("write_bytes"),
        }
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        return None


def _monitor_process_metrics(role, pid, now_mono, cpu_count):
    current = _monitor_parse_proc(pid)
    if not current:
        _monitor_cpu_previous.pop(role, None)
        return {"pid": None, "cpu_one_core_pct": None, "cpu_host_pct": None,
                "rss_bytes": None, "vms_bytes": None, "threads": None, "fds": None,
                "uptime_seconds": None, "read_bytes": None, "write_bytes": None}
    previous = _monitor_cpu_previous.get(role)
    cpu_one_core = None
    if previous and now_mono > previous["mono"] and current["cpu_ticks"] >= previous["ticks"]:
        hz = float(os.sysconf(os.sysconf_names["SC_CLK_TCK"]))
        cpu_seconds = (current["cpu_ticks"] - previous["ticks"]) / hz
        cpu_one_core = max(0.0, min(1000.0, cpu_seconds / (now_mono - previous["mono"]) * 100.0))
    _monitor_cpu_previous[role] = {"ticks": current["cpu_ticks"], "mono": now_mono}
    return {
        "pid": current["pid"], "cpu_one_core_pct": cpu_one_core,
        "cpu_host_pct": (cpu_one_core / max(1, cpu_count)) if cpu_one_core is not None else None,
        "rss_bytes": current["rss_bytes"], "vms_bytes": current["vms_bytes"],
        "threads": current["threads"], "fds": current["fds"],
        "uptime_seconds": current["uptime_seconds"],
        "read_bytes": current["read_bytes"], "write_bytes": current["write_bytes"],
    }


def _monitor_host_cpu_pct():
    global _monitor_host_cpu_previous
    try:
        fields = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]
        values = [int(x) for x in fields]
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values)
        current = (total, idle)
        previous = _monitor_host_cpu_previous
        _monitor_host_cpu_previous = current
        if not previous or total <= previous[0]:
            return None
        dt = total - previous[0]
        di = idle - previous[1]
        return max(0.0, min(100.0, (dt - di) / dt * 100.0)) if dt else None
    except (OSError, ValueError, IndexError):
        return None


def _monitor_meminfo():
    values = {}
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, raw = line.split(":", 1)
            bits = raw.strip().split()
            if bits:
                values[key] = int(bits[0]) * 1024
    except (OSError, ValueError):
        return None, None, None
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    used = max(0, total - available) if total is not None and available is not None else None
    return total, available, used


def _monitor_first(data, *keys):
    for key in keys:
        value = data.get(key) if isinstance(data, dict) else None
        if value is not None and value != "":
            return value
    return None


def _monitor_scan_fields():
    try:
        raw = json.loads(SCAN_STATUS_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
    except Exception:
        raw = {}
    try:
        mtime = SCAN_STATUS_FILE.stat().st_mtime
    except OSError:
        mtime = None
    def as_int(value):
        try: return int(value)
        except (TypeError, ValueError): return None
    def as_float(value):
        try: return float(value)
        except (TypeError, ValueError): return None
    return {
        "mtime": mtime,
        "last_at": _monitor_first(raw, "updated_at", "last_scan_at", "last_scan_ts", "ts", "timestamp"),
        "scanned": as_int(_monitor_first(raw, "scanned", "scanned_symbols", "processed", "markets_scanned", "completed")),
        "universe": as_int(_monitor_first(raw, "universe", "universe_size", "total_symbols", "total_markets", "market_count")),
        "workers": as_int(_monitor_first(raw, "workers", "active_workers", "analysis_workers")) or as_int(os.getenv("ANALYSIS_WORKERS", "4")),
        "batch_size": as_int(_monitor_first(raw, "batch_size", "scan_batch_size")) or as_int(os.getenv("SCAN_BATCH_SIZE", "20")),
        "duration": as_float(_monitor_first(raw, "duration_seconds", "last_duration_seconds", "scan_duration_seconds")),
        "api_errors": as_int(_monitor_first(raw, "api_errors", "request_errors", "errors_count")),
        "api_latency": as_float(_monitor_first(raw, "api_latency_ms", "last_api_latency_ms", "request_latency_ms")),
    }


def _monitor_sample_once():
    now = time.time()
    mono = time.monotonic()
    cpu_count = os.cpu_count() or 1
    dashboard = _monitor_process_metrics("dashboard", os.getpid(), mono, cpu_count)
    with bot_lock:
        proc = bot_proc
        bot_pid = proc.pid if proc is not None and proc.poll() is None else None
    bot = _monitor_process_metrics("bot", bot_pid, mono, cpu_count)
    host_total, host_available, host_used = _monitor_meminfo()
    try:
        load1, load5, load15 = os.getloadavg()
    except (AttributeError, OSError):
        load1 = load5 = load15 = None
    try:
        disk = shutil.disk_usage(AUTO_ROOT)
        disk_total, disk_used, disk_free = disk.total, disk.used, disk.free
    except OSError:
        disk_total = disk_used = disk_free = None
    scan = _monitor_scan_fields()
    try:
        db_size = DB_PATH.stat().st_size
    except OSError:
        db_size = None
    vals = [now, _monitor_host_cpu_pct(), cpu_count, load1, load5, load15,
            host_total, host_available, host_used, disk_total, disk_used, disk_free,
            dashboard["pid"], dashboard["cpu_one_core_pct"], dashboard["cpu_host_pct"],
            dashboard["rss_bytes"], dashboard["vms_bytes"], dashboard["threads"], dashboard["fds"], dashboard["uptime_seconds"],
            bot["pid"], bot["cpu_one_core_pct"], bot["cpu_host_pct"], bot["rss_bytes"], bot["vms_bytes"], bot["threads"], bot["fds"], bot["uptime_seconds"],
            bot["read_bytes"], bot["write_bytes"], scan["mtime"], str(scan["last_at"]) if scan["last_at"] is not None else None,
            scan["scanned"], scan["universe"], scan["workers"], scan["batch_size"], scan["duration"], scan["api_errors"], scan["api_latency"], db_size, None]
    con = sqlite3.connect(MONITOR_DB_PATH, timeout=5)
    try:
        con.execute("PRAGMA busy_timeout=5000")
        con.execute("""INSERT INTO monitor_samples (
            ts,host_cpu_pct,host_cpu_count,host_load1,host_load5,host_load15,
            host_mem_total_bytes,host_mem_available_bytes,host_mem_used_bytes,
            disk_total_bytes,disk_used_bytes,disk_free_bytes,
            dashboard_pid,dashboard_cpu_one_core_pct,dashboard_cpu_host_pct,dashboard_rss_bytes,
            dashboard_vms_bytes,dashboard_threads,dashboard_fds,dashboard_uptime_seconds,
            bot_pid,bot_cpu_one_core_pct,bot_cpu_host_pct,bot_rss_bytes,bot_vms_bytes,
            bot_threads,bot_fds,bot_uptime_seconds,bot_read_bytes,bot_write_bytes,
            scan_status_mtime,scan_last_at,scan_scanned,scan_universe,scan_workers,scan_batch_size,
            scan_duration_seconds,scan_api_errors,scan_api_latency_ms,db_size_bytes,monitor_error
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", vals)
        # Bounded retention: 30 days, regardless of how often the dashboard is opened.
        con.execute("DELETE FROM monitor_samples WHERE ts < ?", (now - _MONITOR_RETENTION_DAYS * 86400,))
        con.commit()
    finally:
        con.close()


def _monitor_collector_loop():
    _monitor_init_db()
    while True:
        started = time.monotonic()
        try:
            _monitor_sample_once()
        except Exception as exc:
            try: log(f"MONITORING SAMPLE ERROR: {exc}")
            except Exception: pass
        elapsed = time.monotonic() - started
        time.sleep(max(1.0, MONITOR_SAMPLE_SECONDS - elapsed))


def _ensure_monitor_collector():
    global _monitor_started
    with _monitor_guard:
        if _monitor_started:
            return
        # Initialize synchronously so the first /api/monitoring request cannot
        # race the collector thread and query a database before its table exists.
        _monitor_init_db()
        _monitor_started = True
        thread = threading.Thread(target=_monitor_collector_loop, daemon=True, name="system-monitor")
        thread.start()


@app.before_request
def _start_monitoring_if_needed():
    _ensure_monitor_collector()


def _monitor_fetch_payload(hours=24):
    _ensure_monitor_collector()
    cutoff = time.time() - max(1, min(30 * 24, int(hours))) * 3600
    con = sqlite3.connect(MONITOR_DB_PATH, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        latest = con.execute("SELECT * FROM monitor_samples ORDER BY ts DESC LIMIT 1").fetchone()
        rows = con.execute("SELECT * FROM monitor_samples WHERE ts>=? ORDER BY ts DESC LIMIT 300000", (cutoff,)).fetchall()
        data = [dict(r) for r in rows]
    finally:
        con.close()
    def nums(key):
        return [float(r[key]) for r in data if r.get(key) is not None]
    def p95(values):
        if not values: return None
        values = sorted(values)
        return values[min(len(values)-1, max(0, int((len(values)-1)*0.95)))]
    bot_cpu = nums("bot_cpu_one_core_pct")
    dash_cpu = nums("dashboard_cpu_one_core_pct")
    combined_cpu = [float(r["bot_cpu_one_core_pct"] or 0) + float(r["dashboard_cpu_one_core_pct"] or 0)
                    for r in data if r.get("bot_cpu_one_core_pct") is not None or r.get("dashboard_cpu_one_core_pct") is not None]
    bot_ram = nums("bot_rss_bytes")
    dash_ram = nums("dashboard_rss_bytes")
    combined_ram = [(float(r["bot_rss_bytes"] or 0) + float(r["dashboard_rss_bytes"] or 0))
                    for r in data if r.get("bot_rss_bytes") is not None or r.get("dashboard_rss_bytes") is not None]
    recent = data[:20]
    # Compact series: one point per 5-minute bucket, using peak CPU and peak RSS.
    buckets = {}
    for r in data:
        bucket = int(float(r["ts"]) // 300)
        item = buckets.setdefault(bucket, {"ts": float(r["ts"]), "bot_cpu": None, "dashboard_cpu": None,
                                           "combined_cpu": None, "bot_ram": None, "dashboard_ram": None,
                                           "combined_ram": None, "host_cpu": None})
        for src, dst in (("bot_cpu_one_core_pct", "bot_cpu"), ("dashboard_cpu_one_core_pct", "dashboard_cpu"),
                         ("bot_rss_bytes", "bot_ram"), ("dashboard_rss_bytes", "dashboard_ram"),
                         ("host_cpu_pct", "host_cpu")):
            v = r.get(src)
            if v is not None:
                item[dst] = max(float(v), float(item[dst])) if item[dst] is not None else float(v)
                item["ts"] = max(item["ts"], float(r["ts"]))
        if r.get("bot_cpu_one_core_pct") is not None or r.get("dashboard_cpu_one_core_pct") is not None:
            cv = float(r.get("bot_cpu_one_core_pct") or 0) + float(r.get("dashboard_cpu_one_core_pct") or 0)
            item["combined_cpu"] = max(cv, float(item["combined_cpu"])) if item["combined_cpu"] is not None else cv
        if r.get("bot_rss_bytes") is not None or r.get("dashboard_rss_bytes") is not None:
            rv = float(r.get("bot_rss_bytes") or 0) + float(r.get("dashboard_rss_bytes") or 0)
            item["combined_ram"] = max(rv, float(item["combined_ram"])) if item["combined_ram"] is not None else rv
    series = [buckets[k] for k in sorted(buckets)]
    current = dict(latest) if latest else {}
    bot_cpu_fit = p95(bot_cpu)
    combined_cpu_fit = p95(combined_cpu)
    combined_peak = max(combined_ram) if combined_ram else None
    sample_count = len(data)
    observed_hours = ((max((float(r["ts"]) for r in data), default=0) - min((float(r["ts"]) for r in data), default=0)) / 3600.0) if data else 0.0
    if sample_count < 60 or observed_hours < 24:
        fit = {"label": "MATAVIMAI DAR NEPAKANKAMI", "detail": f"Surinkta {observed_hours:.1f} val. duomenų. Preliminariam vertinimui reikia bent 24 val., o VPS pasirinkimui rekomenduojama 48–72 val. su pilnu rinkų skenavimu."}
    elif not bot_cpu or not bot_ram:
        fit = {"label": "BOTAS NEPALEISTAS / NEPAKANKA APKROVOS DUOMENŲ", "detail": "Paleisk PAPER botą ir palik jį skenuoti visas rinkas. Kol nėra boto CPU ir RAM matavimų, 1 vCPU / 2 GB tinkamumo vertinti negalima."}
    elif combined_cpu_fit is None or combined_peak is None:
        fit = {"label": "NEPAKANKA DUOMENŲ", "detail": "Trūksta bot/dashboard procesų matavimų. Palik monitoringą rinkti duomenis."}
    elif observed_hours < 48:
        fit = {"label": "PRELIMINARU · TĘSTI MATAVIMUS", "detail": f"Surinkta {observed_hours:.1f} val. Stebėk dar bent iki 48–72 val., kad į imtį patektų keli pilni skenavimo ciklai ir didžiausia apkrova."}
    elif combined_cpu_fit < 45 and combined_peak < 850 * 1024 * 1024:
        fit = {"label": "1 vCPU / 2 GB TIKĖTINAI PAKAKS", "detail": "Per bent 48 val. stebėjimą boto ir Dashboard bendras CPU p95 bei jų RAM pikas žemi. Vis tiek įvertink VPS CPU klasę ir stebėk pirmąsias 72 val. po perkėlimo."}
    elif combined_cpu_fit < 75 and combined_peak < 1200 * 1024 * 1024:
        fit = {"label": "1 vCPU / 2 GB RIBINIS", "detail": "Bendra apkrova gali tilpti, tačiau vienas vCPU gali ilginti rinkų skenavimo ciklą. Saugiau rinktis 2 vCPU / 4 GB."}
    else:
        fit = {"label": "REKOMENDUOJAMA 2 vCPU / 4 GB AR DAUGIAU", "detail": "Bendras CPU arba procesų RAM pikas per didelis mažam VPS. 1 vCPU / 2 GB turėtų mažai rezervo."}
    summary = {
        "samples": sample_count,
        "period_start": min((float(r["ts"]) for r in data), default=None),
        "period_end": max((float(r["ts"]) for r in data), default=None),
        "bot_cpu_avg": (sum(bot_cpu)/len(bot_cpu)) if bot_cpu else None,
        "bot_cpu_p95": bot_cpu_fit,
        "bot_cpu_peak": max(bot_cpu) if bot_cpu else None,
        "dashboard_cpu_avg": (sum(dash_cpu)/len(dash_cpu)) if dash_cpu else None,
        "dashboard_cpu_p95": p95(dash_cpu),
        "combined_cpu_avg": (sum(combined_cpu)/len(combined_cpu)) if combined_cpu else None,
        "combined_cpu_p95": combined_cpu_fit,
        "combined_cpu_peak": max(combined_cpu) if combined_cpu else None,
        "bot_ram_avg": (sum(bot_ram)/len(bot_ram)) if bot_ram else None,
        "bot_ram_peak": max(bot_ram) if bot_ram else None,
        "dashboard_ram_peak": max(dash_ram) if dash_ram else None,
        "combined_ram_peak": combined_peak,
        "fit": fit,
    }
    return {"ok": True, "sample_interval_seconds": MONITOR_SAMPLE_SECONDS,
            "retention_days": _MONITOR_RETENTION_DAYS, "current": current,
            "summary": summary, "series": series,
            "recent": recent, "monitor_db": str(MONITOR_DB_PATH)}


@app.route("/api/monitoring")
def monitoring_api():
    try:
        hours = request.args.get("hours", "24")
        payload = _monitor_fetch_payload(hours)
        return jsonify(payload)
    except Exception as exc:
        app.logger.exception("System monitoring endpoint failed")
        return jsonify(ok=False, error=str(exc)), 500



def refresh_assets(force=False):
    """Refresh dashboard markets with the same fail-closed classifier as the PAPER engine."""
    global ASSETS, ALLOWED_SYMBOLS, _assets_cache_at
    if ASSETS and not force and time.time() - _assets_cache_at < 21600:
        return ASSETS

    def fetch_page(params):
        response = requests.get(
            BYBIT_BASE_URL + "/v5/market/instruments-info",
            params=params,
            timeout=20,
        )
        response.raise_for_status()
        return response.json()

    # Build a complete replacement first. On any API/pagination failure, keep the
    # last good ASSETS/ALLOWED_SYMBOLS cache instead of replacing it with a partial list.
    refreshed_assets = bybit_instrument_filter.collect_verified_crypto_assets(fetch_page)
    ASSETS = refreshed_assets
    ALLOWED_SYMBOLS = {item["symbol"] for item in refreshed_assets}
    _assets_cache_at = time.time()
    return ASSETS


def _normalise_linear_ticker_rows(rows):
    """Validate quote values but retain every valid linear symbol for legacy positions."""
    if not isinstance(rows, list):
        raise RuntimeError("Bybit linear ticker result.list is not an array")
    last_cache = {}
    mark_cache = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        if not symbol:
            continue
        try:
            last_price = float(row.get("lastPrice"))
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(last_price) or last_price <= 0:
            continue
        last_cache[symbol] = last_price

        raw_mark = row.get("markPrice")
        if raw_mark in (None, "", "0"):
            continue
        try:
            mark_price = float(raw_mark)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(mark_price) and mark_price > 0:
            mark_cache[symbol] = mark_price

    if not last_cache:
        raise RuntimeError("Bybit linear ticker response contains no valid positive Last Prices")
    return last_cache, mark_cache


def _refresh_bybit_ticker_caches(force=False):
    global _ticker_cache, _ticker_mark_cache, _ticker_cache_at
    if _ticker_cache and time.time() - _ticker_cache_at <= 5.0 and not force:
        return
    response = requests.get(
        BYBIT_BASE_URL + "/v5/market/tickers",
        params={"category": "linear"},
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("retCode") != 0:
        message = payload.get("retMsg") if isinstance(payload, dict) else "invalid JSON response"
        raise RuntimeError(str(message or "Bybit linear ticker request failed"))
    result = payload.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("Bybit linear ticker response has no result object")
    # Parse into local dictionaries first; only replace the shared caches when
    # both are complete. This preserves the last good prices after a bad response.
    new_last_cache, new_mark_cache = _normalise_linear_ticker_rows(result.get("list"))
    _ticker_cache = new_last_cache
    _ticker_mark_cache = new_mark_cache
    _ticker_cache_at = time.time()

def get_bybit_prices():
    """Bybit V5 category=linear Last Price for USDT perpetual execution/PAPER P&L."""
    _refresh_bybit_ticker_caches()
    return _ticker_cache

def get_bybit_mark_prices():
    """Bybit V5 category=linear Mark Price; used for liquidation/reference only."""
    _refresh_bybit_ticker_caches()
    return _ticker_mark_cache



# V5.8.77: live-forming Bybit Linear market candle; AI indicators remain closed-candle only.
# V5.8.75: 15m live technical analysis for open PAPER positions, with true technical score.
# V5.8.64: cached live technical analysis for open PAPER positions.
_position_analysis_cache = {}
_position_analysis_lock = threading.Lock()

def _technical_snapshot(symbol):
    """Use the exact shared OHLCV indicator implementation used by the PAPER engine."""
    now = time.time()
    with _position_analysis_lock:
        cached = _position_analysis_cache.get(symbol)
        if cached and now-cached[0] < 30:
            return cached[1]
    response = requests.get(
        BYBIT_BASE_URL + "/v5/market/kline",
        params={"category":"linear","symbol":symbol,"interval":"15","limit":240},
        timeout=10
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("retCode") != 0:
        raise RuntimeError(str(payload.get("retMsg") or "Bybit kline error"))
    raw = list(reversed(payload.get("result",{}).get("list",[])))
    now_ms = int(time.time()*1000)
    candle_ms = 15 * 60 * 1000
    rows = [x for x in raw if int(x[0])+candle_ms-1 < now_ms]
    if len(rows) < 205:
        raise RuntimeError("Nepakanka uždarytų 15m žvakių techninei analizei")
    feat = shared_indicators.compute_features_from_bybit_rows(rows)
    if feat.empty:
        raise RuntimeError("Bendra indikatorių sistema negrąžino pilnos uždarytos žvakės")
    last = feat.iloc[-1]
    if int(last["open_time"]) != int(rows[-1][0]):
        raise RuntimeError("Techninės analizės indikatoriai atsiliko nuo paskutinės uždarytos 15m žvakės")
    close = float(last["close"])
    ema20, ema50, ema200 = float(last["ema20"]), float(last["ema50"]), float(last["ema200"])
    rsi, adx = float(last["rsi"]), float(last["adx"])
    atr, macd_hist = float(last["atr"]), float(last["macd_hist"])
    vol_avg = float(last["vol_sma20"]) if float(last["vol_sma20"]) else 0.0
    volume_ratio = float(last["volume"]) / vol_avg if vol_avg else 0.0
    bullish = ema20 > ema50 > ema200 and rsi >= 52 and macd_hist > 0
    bearish = ema20 < ema50 < ema200 and rsi <= 48 and macd_hist < 0
    forecast = "BULLISH" if bullish else "BEARISH" if bearish else "NEUTRAL"
    score = 50 + (12 if ema20 > ema50 else -12) + (12 if ema50 > ema200 else -12) + (10 if rsi > 55 else -10 if rsi < 45 else 0) + (10 if macd_hist > 0 else -10)
    score = max(0, min(100, score))
    reasons = [
        "EMA struktūra bullish" if ema20 > ema50 > ema200 else "EMA struktūra bearish" if ema20 < ema50 < ema200 else "EMA kryptys mišrios",
        f"RSI {'palaiko pirkėjus' if rsi >= 55 else 'palaiko pardavėjus' if rsi <= 45 else 'neutralus'} ({rsi:.1f})",
        f"MACD histogram {'teigiama' if macd_hist > 0 else 'neigiama'}",
        f"ADX {adx:.1f}; volume {volume_ratio:.2f}x",
    ]
    snapshot = {
        "price": close, "ema20": ema20, "ema50": ema50, "ema200": ema200,
        "rsi": rsi, "adx": adx, "macd_hist": macd_hist, "atr": atr,
        "volume_ratio": volume_ratio, "forecast": forecast, "confidence": score,
        "explanation": ". ".join(reasons) + ".",
        "candle_ts": int(last["open_time"]),
        "candle_close_ts": int(last["open_time"]) + candle_ms - 1,
        "timeframe": "15m", "indicator_source": "shared_indicators.py",
    }
    with _position_analysis_lock:
        _position_analysis_cache[symbol] = (time.time(), snapshot)
    return snapshot


def get_paper_settings():
    """Load Equity-based MARGIN settings; migrate legacy percentage keys without changing their saved value."""
    try:
        cfg = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        capital = max(50.0, min(100000.0, float(cfg.get("starting_capital", 200))))
        leverage = max(1.0, min(10.0, float(cfg.get("leverage", 10))))
        # New canonical key is margin_pct. Existing position_notional_pct / trade_margin_pct
        # values are migrated as the user's intended MARGIN percentage (e.g. 5%).
        pct_value = cfg.get("margin_pct", cfg.get("trade_margin_pct", cfg.get("position_notional_pct", 5.0)))
        margin_pct = max(0.5, min(100.0, float(pct_value)))
        max_open = max(1, min(50, int(cfg.get("max_open_positions", 8))))
        return {"starting_capital": capital, "margin_pct": margin_pct,
                "leverage": leverage, "max_open_positions": max_open}
    except Exception:
        return DEFAULT_SETTINGS.copy()

def get_ai_settings():
    try:
        cfg = json.loads(AI_SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    return {
        "mode": str(cfg.get("mode", "HYBRID")).upper() if str(cfg.get("mode", "HYBRID")).upper() in ("LOCAL","HYBRID","AI") else "HYBRID",
        "enabled": bool(cfg.get("enabled", DEFAULT_AI_SETTINGS["enabled"])),
        "daily_budget_usd": max(0.0, min(3.0, float(cfg.get("daily_budget_usd", DEFAULT_AI_SETTINGS["daily_budget_usd"])) )),
        "lifetime_budget_usd": max(0.0, min(5.0, float(cfg.get("lifetime_budget_usd", DEFAULT_AI_SETTINGS["lifetime_budget_usd"])) )),
        "max_output_tokens": max(150, min(2000, int(cfg.get("max_output_tokens", DEFAULT_AI_SETTINGS["max_output_tokens"])) )),
        "max_calls_per_hour": max(1, min(600, int(cfg.get("max_calls_per_hour", DEFAULT_AI_SETTINGS["max_calls_per_hour"])) )),
        "manage_open_positions": bool(cfg.get("manage_open_positions", DEFAULT_AI_SETTINGS["manage_open_positions"])),
    }

def get_scan_mode():
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        mode = str(data.get("scan_mode", "ALL") or "ALL").upper()
        # Legacy TOP_LIQUID selections are upgraded to ALL; only an explicit
        # SELECTED list may narrow the analysis universe.
        return mode if mode in {"ALL", "SELECTED"} else "ALL"
    except Exception:
        return "ALL"

def get_selected_symbols():
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if get_scan_mode() != "SELECTED":
            return sorted(ALLOWED_SYMBOLS)
        chosen = [s for s in data.get("symbols", []) if s in ALLOWED_SYMBOLS]
        return chosen or sorted(ALLOWED_SYMBOLS)
    except Exception:
        return sorted(ALLOWED_SYMBOLS)

def get_market_scan_status():
    try:
        data = json.loads(SCAN_STATUS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def ensure_shared_portfolio(con):
    """Create the shared 200 USDT wallet even before the trading engine starts."""
    con.execute("""CREATE TABLE IF NOT EXISTS portfolio (
        id INTEGER PRIMARY KEY CHECK(id=1), cash REAL NOT NULL,
        starting_capital REAL NOT NULL
    )""")
    state_cols = {r[1] for r in con.execute("PRAGMA table_info(state)")} if con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='state'").fetchone() else set()
    if "state" not in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        con.commit()
        return
    for name, decl in [("margin", "REAL DEFAULT 0"), ("leverage", "REAL DEFAULT 1"), ("entry_fee", "REAL DEFAULT 0"), ("direction", "TEXT DEFAULT 'LONG'"), ("entry_ts", "TEXT")]:
        if name not in state_cols:
            con.execute(f"ALTER TABLE state ADD COLUMN {name} {decl}")
    if con.execute("SELECT 1 FROM portfolio WHERE id=1").fetchone() is None:
        capital = float(get_paper_settings().get("starting_capital", 200.0))
        positions = con.execute("SELECT symbol,qty,entry FROM state WHERE qty>0").fetchall()
        used = 0.0
        for pos in positions:
            notional = float(pos["qty"] or 0) * float(pos["entry"] or 0)
            margin = min(notional, max(0.0, capital-used))
            used += margin
            con.execute("UPDATE state SET margin=?,leverage=1,entry_fee=? WHERE symbol=?",
                        (margin, margin*float(os.getenv("BYBIT_TAKER_FEE_RATE", "0.00055")), pos["symbol"]))
        free_cash = max(0.0, capital-used-sum(
            float(r[0] or 0) for r in con.execute("SELECT entry_fee FROM state WHERE qty>0").fetchall()))
        con.execute("INSERT INTO portfolio(id,cash,starting_capital) VALUES(1,?,?)",
                    (free_cash, capital))
        # Remove legacy duplicated per-symbol wallets from V5.6; shared wallet is authoritative.
        con.execute("UPDATE state SET cash=0")
    con.commit()


def ensure_capital_transactions(con):
    """Maintain an audit ledger for initial and additional PAPER deposits.

    The legacy portfolio.started_capital stores cumulative contributed capital.
    A one-time BASELINE row is inserted for existing installations.
    """
    con.execute("""CREATE TABLE IF NOT EXISTS capital_transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT NOT NULL,
        kind TEXT NOT NULL,
        amount REAL NOT NULL,
        balance_after REAL NOT NULL,
        note TEXT NOT NULL DEFAULT ''
    )""")
    existing = con.execute("SELECT COUNT(*) FROM capital_transactions").fetchone()[0]
    if int(existing or 0) == 0:
        row = con.execute("SELECT starting_capital FROM portfolio WHERE id=1").fetchone()
        if row:
            base = float(row["starting_capital"] or 0.0)
            first_ts = None
            try:
                first_ts = con.execute(
                    "SELECT MIN(exit_ts) FROM trades WHERE exit_ts IS NOT NULL AND exit_ts<>''"
                ).fetchone()[0]
            except sqlite3.Error:
                first_ts = None
            try:
                dt = datetime.fromisoformat(str(first_ts).replace("Z", "+00:00")) if first_ts else datetime.now(timezone.utc)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                baseline_ts = (dt - timedelta(seconds=1)).astimezone(timezone.utc).isoformat()
            except Exception:
                baseline_ts = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
            con.execute(
                "INSERT INTO capital_transactions(ts,kind,amount,balance_after,note) VALUES(?,?,?,?,?)",
                (baseline_ts, "BASELINE", base, base, "Migrated existing PAPER portfolio starting capital.")
            )
    con.commit()


def dbconn():
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.row_factory = sqlite3.Row
    return con

def log(msg):
    bot_log.append({"time": datetime.now().strftime("%H:%M:%S"), "message": str(msg).rstrip()})
    del bot_log[:-250]

def read_bot_output(proc):
    try:
        for line in iter(proc.stdout.readline, ""):
            if not line: break
            log(line)
    finally:
        try: proc.stdout.close()
        except Exception: pass

def bot_status():
    return bool(bot_proc and bot_proc.poll() is None)

@app.route("/api/build-info")
def build_info():
    """Expose the exact build rendered by this dashboard process."""
    version_file = ROOT / "VERSION"
    try:
        stored_version = version_file.read_text(encoding="utf-8").strip()
    except OSError:
        stored_version = ""
    response = jsonify(
        ok=True,
        build_version=APP_BUILD_VERSION,
        version_directory=ROOT.name,
        version_file=stored_version,
    )
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response


@app.route("/")
def index():
    response = app.make_response(
        render_template_string(PAGE, build_version=APP_BUILD_VERSION)
    )
    # Avoid a browser showing a previous release's hardcoded sidebar label.
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response

_equity_lock = threading.Lock()
_equity_cache = {}


def _equity_point(ts, value):
    try:
        dt = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        stamp, value = int(dt.timestamp()), float(value)
        if stamp >= 0 and math.isfinite(value):
            return stamp, round(value, 8)
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return None


def _decision_history(con, tables):
    """Read the append-only decision log in batches without holding a long SQLite read lock."""
    if "decisions" not in tables:
        return {}
    cols = {r[1] for r in con.execute("PRAGMA table_info(decisions)")}
    if not {"ts", "equity"} <= cols:
        return {}
    with _equity_lock:
        last = con.execute("SELECT COALESCE(MAX(rowid),0) FROM decisions").fetchone()[0]
        marker = con.execute(
            "SELECT value FROM app_meta WHERE key='legacy_equity_last_rowid'"
        ).fetchone() if "app_meta" in tables else None
        legacy_end = int(marker[0]) if marker else None
        stat = Path(DB_PATH).stat()
        key = (stat.st_dev, stat.st_ino, legacy_end)
        if _equity_cache.get("key") != key or last < _equity_cache["last"]:
            _equity_cache.clear()
            _equity_cache.update(key=key, last=0, values={})
        values = _equity_cache["values"]
        # These legacy records only priced one instrument. Do not remove
        # legitimate drawdowns based on the magnitude of a price change.
        partial = []
        if "reason" in cols:
            partial.append("""(reason LIKE 'HULL %' OR reason LIKE 'THREE-STAGE %'
                           OR reason LIKE 'POSITION MANAGEMENT:%'
                           OR reason LIKE '% | fee-adjusted stop=%')""")
        if "action" in cols:
            partial.append("action IN ('HULL_MIGRATED','HULL_RESTORED')")
        predicate = " OR ".join(partial) or "0"
        while _equity_cache["last"] < last:
            start = _equity_cache["last"]
            end = min(start + 20000, last)
            rows = con.execute(f"""
                SELECT ts, equity FROM decisions
                WHERE rowid > ? AND rowid <= ? AND equity IS NOT NULL
                  AND (rowid > ? OR NOT COALESCE(({predicate}),0))
                ORDER BY rowid
            """, (start, end, legacy_end if legacy_end is not None else last)).fetchall()
            for row in rows:
                point = _equity_point(row["ts"], row["equity"])
                if point:
                    stamp, value = point
                    if stamp not in values or row["ts"] >= values[stamp][0]:
                        values[stamp] = (row["ts"], value)
            _equity_cache["last"] = end
        return {stamp: item[1] for stamp, item in values.items()}


def _equity_samples(points, start, end):
    """Keep actual timestamps, endpoints and both extremes in each time bucket."""
    step = max(1, math.ceil((end - start + 1) / 1000))
    if step <= 2:
        return points, step
    result = []
    pos = 0
    while pos < len(points):
        stop = start + ((points[pos]["time"] - start) // step + 1) * step
        low = high = pos
        while pos < len(points) and points[pos]["time"] < stop:
            if points[pos]["value"] < points[low]["value"]:
                low = pos
            if points[pos]["value"] >= points[high]["value"]:
                high = pos
            pos += 1
        result.extend(points[i] for i in sorted({low, high}))
    if result and result[0] != points[0]:
        result.insert(0, points[0])
    if result and result[-1] != points[-1]:
        result.append(points[-1])
    return result, step


@app.route("/api/equity-history")
def equity_history_api():
    """Return stored equity history, retaining the initial funded balance as its start."""
    spans = {"15m": 15 * 60, "1h": 60 * 60, "4h": 4 * 60 * 60,
             "1d": 24 * 60 * 60, "7d": 7 * 24 * 60 * 60,
             "1m": 30 * 24 * 60 * 60}
    selected_range = str(request.args.get("range", "ALL")).strip()
    if selected_range not in (*spans.keys(), "ALL"):
        return jsonify(ok=False, error="Neteisingas kapitalo kreivės laikotarpis."), 400

    con = None
    try:
        con = dbconn()
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        by_second = _decision_history(con, tables)
        if "capital_transactions" in tables:
            # balance_after is cumulative funding, not marked equity.
            limit = "LIMIT 1" if by_second else ""
            for row in con.execute(
                f"SELECT ts,balance_after FROM capital_transactions ORDER BY ts,id {limit}"
            ):
                point = _equity_point(row["ts"], row["balance_after"])
                if point:
                    if limit:
                        by_second.setdefault(*point)
                    else:
                        by_second[point[0]] = point[1]
        now = int(time.time())
        all_points = [{"time": stamp, "value": by_second[stamp]}
                      for stamp in sorted(by_second) if stamp <= now]
        if not all_points and "portfolio" in tables:
            try:
                portfolio_row = con.execute(
                    "SELECT starting_capital FROM portfolio WHERE id=1"
                ).fetchone()
                starting_capital = float(portfolio_row["starting_capital"]) if portfolio_row else None
                if starting_capital is not None and math.isfinite(starting_capital):
                    all_points = [{"time": now, "value": round(starting_capital, 8)}]
            except (sqlite3.Error, TypeError, ValueError, OverflowError):
                pass

        last_snapshot = all_points[-1] if all_points else None
        start = (now - spans[selected_range] if selected_range in spans
                 else all_points[0]["time"] if all_points else now)
        visible = [p for p in all_points if p["time"] >= start]
        # Carry the last known balance to the left edge only when the
        # account existed before the requested interval and has new data.
        if visible and len(visible) < len(all_points) and visible[0]["time"] > start:
            previous = all_points[-len(visible) - 1]
            visible.insert(0, {"time": start, "value": previous["value"]})
        points, step = _equity_samples(visible, start, now)
        message = None
        if not visible:
            message = ("Šiuo laikotarpiu kapitalo įrašų nėra." if last_snapshot
                       else "DB dar nėra kapitalo įrašų.")
        return jsonify(
            ok=True, range=selected_range, points=points, count=len(points),
            total_points=len(all_points), window_start=start, window_end=now, step=step,
            fallback_to_all_history=False, first=points[0] if points else None,
            last=points[-1] if points else None, last_snapshot=last_snapshot, message=message,
        )
    except Exception as exc:
        app.logger.exception("Equity history request failed")
        return jsonify(ok=False, error=str(exc)), 500
    finally:
        if con is not None:
            con.close()


def summarize_trade_outcomes(trade_rows):
    """Classify closed trades without treating breakeven/unknown P&L as losses."""
    groups = {
        "ALL": {"wins": 0, "losses": 0, "breakeven": 0, "unclassified": 0},
        "LONG": {"wins": 0, "losses": 0, "breakeven": 0, "unclassified": 0},
        "SHORT": {"wins": 0, "losses": 0, "breakeven": 0, "unclassified": 0},
        "UNKNOWN": {"wins": 0, "losses": 0, "breakeven": 0, "unclassified": 0},
    }
    for trade in trade_rows:
        direction = str(trade.get("direction") or "UNKNOWN").strip().upper()
        if direction not in ("LONG", "SHORT"):
            direction = "UNKNOWN"
        try:
            pnl = float(trade.get("pnl"))
            if not math.isfinite(pnl):
                raise ValueError("non-finite P/L")
        except (TypeError, ValueError, OverflowError):
            outcome = "unclassified"
        else:
            if pnl > 1e-10:
                outcome = "wins"
            elif pnl < -1e-10:
                outcome = "losses"
            else:
                outcome = "breakeven"
        groups["ALL"][outcome] += 1
        groups[direction][outcome] += 1

    for group in groups.values():
        group["closed"] = group["wins"] + group["losses"] + group["breakeven"] + group["unclassified"]
        group["classified"] = group["wins"] + group["losses"] + group["breakeven"]
        # Conventional trading win rate: wins / (wins + losses).
        # Breakeven and unclassified trades are reported separately and excluded.
        group["decisive"] = group["wins"] + group["losses"]
        group["win_rate"] = (group["wins"] / group["decisive"] * 100.0) if group["decisive"] else 0.0
    return groups


def _strategy_snapshot_meta():
    """Range and size of the complete market-snapshot history used by Test 1."""
    con = None
    try:
        con = dbconn()
        row = con.execute(
            "SELECT MIN(ts) first_ts,MAX(ts) last_ts,COUNT(*) samples,COUNT(DISTINCT symbol) symbols "
            "FROM market_snapshots WHERE ts IS NOT NULL"
        ).fetchone()
        return dict(row) if row else {"first_ts": None, "last_ts": None, "samples": 0, "symbols": 0}
    except Exception:
        return {"first_ts": None, "last_ts": None, "samples": 0, "symbols": 0}
    finally:
        if con is not None:
            con.close()


def _paper_trade_summary():
    con = None
    try:
        con = dbconn()
        row = con.execute(
            "SELECT COUNT(*) trades,COALESCE(SUM(pnl),0) pnl,MIN(entry_ts) first_ts,"
            "MAX(COALESCE(exit_ts,entry_ts)) last_ts,"
            "COALESCE(SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END),0) wins,"
            "COALESCE(SUM(CASE WHEN pnl<0 THEN 1 ELSE 0 END),0) losses "
            "FROM trades"
        ).fetchone()
        result = dict(row) if row else {}
        decisive = int(result.get("wins") or 0) + int(result.get("losses") or 0)
        result["win_rate"] = (int(result.get("wins") or 0) / decisive * 100.0) if decisive else None
        return result
    except Exception:
        return {"trades": 0, "pnl": 0.0, "first_ts": None, "last_ts": None, "wins": 0, "losses": 0, "win_rate": None}
    finally:
        if con is not None:
            con.close()


def _strategy_category(item):
    key = str(item.get("key") or "")
    if key.startswith("LENS_"):
        return "ANALYSIS"
    if key == "CURRENT_GATE_PARTIAL_30_70":
        return "MANAGEMENT"
    return "ENTRY"


def _clean_pf(value):
    if str(value).strip() in {"∞", "inf", "Infinity"}:
        return "∞"
    try:
        n = float(value)
        if math.isinf(n):
            return "∞"
        if math.isfinite(n):
            return n
    except (TypeError, ValueError):
        pass
    return None


@app.route("/api/strategies")
def strategies_api():
    """Unified versioned strategy table with persisted per-build test snapshots."""
    report_root = Path.home() / "autotrading" / "strategies" / "reports"
    try:
        data = strategy_catalog.load_strategy_page_data(report_root, get_ai_settings())
        forward = strategy_forward.dashboard_data()
        current_version = (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "unknown"
        history_meta = _strategy_snapshot_meta()
        paper_meta = _paper_trade_summary()
        forward_by_key = {r["key"]: r for r in forward.get("strategies", [])}
        defs_by_key = {}
        for item in data.get("strategies", []):
            if _strategy_category(item) == "ANALYSIS":
                continue  # LENS_* definitions belong on the Analysis page, not Strategies.
            key = str(item.get("key") or "").upper()
            if not key or key in defs_by_key:
                continue  # canonical key is rendered once even if a source list repeats it.
            defs_by_key[key] = dict(item)

        hist_rows = {}
        rows = []
        for key, item in defs_by_key.items():
            hist = item.get("fixed_roi_80") or {}
            trail = item.get("trailing") or {}
            fwd = forward_by_key.get(key) or {}
            category = _strategy_category(item)
            display_name = item.get("name") or key
            if key == "CURRENT_GATE_PARTIAL_30_70":
                display_name = "Current Gate · Partial 30/70 runner"
            if category == "MANAGEMENT":
                category_label = "Pozicijos valdymas"
            else:
                category_label = "Įėjimo strategija"
            status_kind = item.get("status_kind")
            if status_kind == "ACTIVE":
                state = "GYVA LOGIKA"
            elif fwd:
                state = "TESTUOJAMA" if fwd.get("enabled") else "PAUZUOTA"
            elif int(hist.get("selected") or 0) > 0:
                state = "ISTORINIS TESTAS"
            else:
                state = "LAUKIA DUOMENŲ"
            hist_metric = {
                "signals": int(hist.get("selected") or 0) if hist else 0,
                "completed": int(hist.get("valid") or 0) if hist else 0,
                "incomplete": (int(hist.get("censored") or 0) + int(hist.get("no_followup") or 0)) if hist else 0,
                "win_rate": hist.get("win_rate_pct") if hist else None,
                "avg_roi": hist.get("avg_net_roi_pct") if hist else None,
                "profit_factor": _clean_pf(hist.get("profit_factor")) if hist else None,
                "pnl": hist.get("noncompounded_pnl_usdt") if hist else None,
                # Snapshot Strategy Lab does not calculate an equity-curve drawdown.
                "max_dd": None,
                "wide_stop": int(hist.get("wide_stop") or 0) if hist else 0,
                "censored": int(hist.get("censored") or 0) if hist else 0,
                "no_followup": int(hist.get("no_followup") or 0) if hist else 0,
                "scenarios": item.get("scenario_results") or [],
            }
            # A research badge is based on the complete exit-scenario matrix.
            # Require >=5 completed observations in a scenario; require >=10
            # original signals before displaying a "promising" (not approved) badge.
            positive_scenarios = 0
            weak_positive_scenarios = 0
            valid_scenarios = 0
            for scenario in hist_metric["scenarios"]:
                completed_n = int(scenario.get("completed") or 0)
                pf_value = _clean_pf(scenario.get("profit_factor"))
                try:
                    pf_number = float("inf") if pf_value == "∞" else float(pf_value)
                except (TypeError, ValueError):
                    pf_number = None
                is_positive = (
                    completed_n >= 1 and pf_number is not None and
                    pf_number > 1.0 and float(scenario.get("pnl") or 0.0) > 0
                )
                if is_positive:
                    weak_positive_scenarios += 1
                if completed_n >= 5 and pf_number is not None:
                    valid_scenarios += 1
                    if is_positive:
                        positive_scenarios += 1
            selected_signals = int(hist.get("selected") or 0)
            if positive_scenarios >= 3 and valid_scenarios == 4 and selected_signals >= 10:
                research_badge = "PERSPEKTYVUS · 3/4"
                research_kind = "positive"
            elif selected_signals < 10 and weak_positive_scenarios >= 3:
                research_badge = "MAŽA IMTIS · 3/4"
                research_kind = "caution"
            elif valid_scenarios:
                research_badge = f"{positive_scenarios}/{valid_scenarios} teigiami"
                research_kind = "neutral"
            else:
                research_badge = "NEPAKANKA DUOMENŲ"
                research_kind = "neutral"
            forward_metric = {
                "signals": int(fwd.get("signals") or 0),
                "completed": int(fwd.get("closed") or 0),
                "incomplete": int(fwd.get("open") or 0),
                "wins": int(fwd.get("wins") or 0),
                "losses": int(fwd.get("losses") or 0),
                "win_rate": fwd.get("win_rate"),
                "avg_roi": fwd.get("avg_roi_pct"),
                "profit_factor": _clean_pf(fwd.get("profit_factor")),
                "pnl": float(fwd.get("realized_pnl") or 0.0),
                "max_dd": float(fwd.get("max_drawdown_pct") or 0.0),
                "first_signal_ts": fwd.get("first_signal_ts"),
                "last_signal_ts": fwd.get("last_signal_ts"),
            }
            rows.append({
                "key": key, "name": display_name, "side": item.get("side") or "LONG + SHORT",
                "category": category, "category_label": category_label,
                "description": item.get("description") or "", "rules": item.get("rules") or [],
                "state": state, "status_kind": status_kind, "enabled": bool(fwd.get("enabled", True)),
                "locked": bool(fwd.get("locked", status_kind == "ACTIVE")),
                "historical": hist_metric, "forward": forward_metric,
                "research_badge": research_badge,
                "research_kind": research_kind,
                "positive_scenarios": positive_scenarios,
                "valid_scenarios": valid_scenarios,
            })
        # Put multi-scenario research candidates first, without calling them live-approved.
        def _pf_sort(value):
            if str(value) == "∞":
                return 1e9
            try:
                return float(value)
            except (TypeError, ValueError):
                return -1.0
        rows.sort(key=lambda r: (
            0 if r.get("research_kind") == "positive" else 1,
            -int(r.get("positive_scenarios") or 0),
            -_pf_sort((r.get("historical") or {}).get("profit_factor")),
            -float((r.get("historical") or {}).get("pnl") or 0.0),
            str(r.get("name") or r.get("key") or "")
        ))
        # Distinguish genuinely different variants while keeping one row per canonical strategy key.
        name_counts = {}
        for row in rows:
            name_counts[row["name"].casefold()] = name_counts.get(row["name"].casefold(), 0) + 1
        for row in rows:
            if name_counts[row["name"].casefold()] > 1:
                row["name"] = f"{row['name']} · {row['side']} ({row['key']})"

        version_payload = {
            "strategies": rows,
            "history_meta": history_meta,
            "forward_meta": {
                "first_candle_ts": forward.get("first_observed_candle_ts"),
                "last_candle_ts": forward.get("last_observed_candle_ts"),
                "last_event_ts": forward.get("last_event_ts"),
                "symbols_observed": int(forward.get("symbols_observed") or 0),
                "db_path": forward.get("db_path"),
            },
            "history_note": "Snapshot pagrindu atliktas testas; tai nėra OHLC žvakių tikslumo backtestas.",
        }
        current_snapshot = strategy_history.save_version_snapshot(current_version, version_payload)
        version_groups = strategy_history.load_version_snapshots()
        with _strategy_history_scan_lock:
            scan_state = dict(_strategy_history_scan)
        latest_hist = data.get("report") or {}
        forward_rows = [r for r in forward.get("strategies", []) if not str(r.get("key", "")).startswith("LENS_")]
        total_hist_signals = sum(int(r["historical"]["signals"] or 0) for r in rows)
        total_forward_closed = sum(int(r["forward"]["completed"] or 0) for r in rows)
        total_forward_pnl = sum(float(r["forward"]["pnl"] or 0.0) for r in rows)
        return jsonify({
            "ok": True, "version": current_version, "mode": data.get("mode"),
            "active_strategy": data.get("active_strategy"), "strategies": rows,
            "version_groups": version_groups,
            "overview": {
                "strategy_count": len(rows), "history_signals": total_hist_signals,
                "forward_closed": total_forward_closed, "forward_pnl": total_forward_pnl,
                "paper_trades": int(paper_meta.get("trades") or 0),
                "paper_pnl": float(paper_meta.get("pnl") or 0.0),
                "paper_first_ts": paper_meta.get("first_ts"),
                "paper_last_ts": paper_meta.get("last_ts"),
                "paper_win_rate": paper_meta.get("win_rate"),
                "symbols": int(history_meta.get("symbols") or 0),
                "history_samples": int(history_meta.get("samples") or 0),
                "history_first_ts": history_meta.get("first_ts"),
                "history_last_ts": history_meta.get("last_ts"),
                "forward_first_ts": forward.get("first_observed_candle_ts"),
                "forward_last_ts": forward.get("last_observed_candle_ts"),
                "updated_at": current_snapshot.get("updated_at"),
            },
            "report": latest_hist, "forward": forward, "scan": scan_state,
            "report_root": str(report_root),
        })
    except Exception as exc:
        app.logger.exception("Strategy catalog request failed")
        return jsonify(ok=False, error=str(exc)), 500


@app.route("/api/hull-paper")
def hull_paper_api():
    try:
        data = {"config": strategy_forward.hull_config()}
        data["engine_running"] = bool(bot_status())
        data["trading_paused"] = bool(PAUSE_FILE.exists())
        return jsonify(ok=True, **data)
    except Exception as exc:
        app.logger.exception("HULL settings data failed")
        return jsonify(ok=False, error=str(exc)), 500


@app.route("/api/hull-paper/config", methods=["POST"])
def hull_paper_config_api():
    if bot_status() and not PAUSE_FILE.exists():
        return jsonify(
            ok=False,
            error="Pauzuok naujus įėjimus prieš keičiant HULL nustatymus.",
        ), 409
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("settings"), dict):
        return jsonify(ok=False, error="Laukiamas HULL nustatymų objektas."), 400
    try:
        config = strategy_forward.update_hull_config(payload["settings"])
        return jsonify(
            ok=True,
            config=config,
            message="HULL nustatymai išsaugoti; signalų ir pozicijų valdymo parametrai taikomi nuo kito skenavimo.",
        )
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception as exc:
        app.logger.exception("HULL PAPER settings update failed")
        return jsonify(ok=False, error=str(exc)), 500


def _decision_source(reason, position_event=False):
    text = str(reason or "").strip().upper()
    if position_event:
        return "POSITION"
    if text.startswith(("HULL 5M ", "HULL 15M ")):
        return " ".join(text.split()[:2])
    if text.startswith("REGIME BLOCK:"):
        return "FILTRAS"
    return "LOCAL" if text.startswith("LOCAL") else "AI"


def _live_hull_indicators(symbol=None):
    """Read the scanner's latest closed bars without requesting fresh market data."""
    if not Path(DB_PATH).is_file():
        return {}
    con = dbconn()
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='hull_live_indicators'").fetchone():
            return {}
        # A chart label can precede its confirmation, and a later candle can have
        # no new signal. Only the matching confirmation has an execution outcome.
        # Old snapshots remain readable while the PAPER worker adds new columns.
        st_cols = ("st_direction", "st_value", "st_label", "st_label_ts")
        available = {r[1] for r in con.execute("PRAGMA table_info(hull_live_indicators)")}
        st = ",".join("h." + name if name in available else "NULL AS " + name for name in st_cols)
        sql = f"""SELECT h.symbol,h.timeframe,h.candle_ts,h.hull_direction,h.hull,h.alpha_trend,{st},
                        h.label,h.label_ts,h.confirmed,h.confirmed_ts,l.status,l.reason,
                        bar.created_at AS analyzed_at, COALESCE(bar.signal_close,archive.close) AS close
                 FROM hull_live_indicators h
                 LEFT JOIN hull_signal_log bar ON bar.strategy_key=h.strategy_key
                    AND bar.symbol=h.symbol AND bar.candle_ts=h.candle_ts
                 LEFT JOIN market_candles archive ON h.timeframe='15m' AND bar.signal_close IS NULL
                    AND archive.symbol=h.symbol AND archive.candle_ts=h.candle_ts
                 LEFT JOIN hull_signal_log l ON l.strategy_key=h.strategy_key
                    AND l.symbol=h.symbol AND l.candle_ts=h.confirmed_ts
                    AND l.direction=CASE h.confirmed WHEN 'BUY' THEN 'LONG' WHEN 'SELL' THEN 'SHORT' END"""
        if symbol:
            sql += " WHERE h.symbol=?"
        result = {}
        for row in con.execute(sql, (symbol,) if symbol else ()):
            data = dict(row)
            result.setdefault(data.pop("symbol"), {})[data.pop("timeframe")] = data
        return result
    finally:
        con.close()


@app.route("/api/analysis/hull")
def live_hull_api():
    # Keep the short-interval feed independent of the full strategy history scan.
    return jsonify(ok=True, hull_indicators=_live_hull_indicators())


@app.route("/api/analysis/quality")
def analysis_quality_api():
    try:
        data = strategy_forward.dashboard_data()
        scan_status = get_market_scan_status()
        return jsonify(ok=True, scan_status=scan_status, scan_mode=get_scan_mode(), signal_lenses=data.get("signal_lenses", []),
                       recent_lens_reviews=data.get("recent_lens_reviews", []),
                       first_observed_candle_ts=data.get("first_observed_candle_ts"),
                       last_observed_candle_ts=data.get("last_observed_candle_ts"),
                       symbols_observed=data.get("symbols_observed", 0),
                       scan_execution_mode=data.get("scan_mode", "PARALLEL"),
                       scan_workers=data.get("scan_workers", 4),
                       scan_symbols_last_candle=data.get("scan_symbols_last_candle", 0),
                       scan_last_candle_ts=data.get("scan_last_candle_ts"),
                       scan_scope=scan_status.get("scan_scope", data.get("scan_scope", "All active crypto USDT perpetual markets")),
                       confirmation_policy=data.get("confirmation_policy", "All filters, LONG and SHORT"))
    except Exception as exc:
        app.logger.exception("Signal quality analysis request failed")
        return jsonify(ok=False, error=str(exc)), 500


@app.route("/api/market-analysis/<symbol>")
def market_analysis_api(symbol):
    """Canonical symbol-analysis payload shared by AI Analysis and Trade Details."""
    con = None
    try:
        symbol = str(symbol or "").strip().upper()
        if not symbol or len(symbol) > 40:
            return jsonify(ok=False, error="Netinkamas simbolis."), 400
        as_of = request.args.get("at") or None
        analysis = strategy_forward.symbol_analysis(symbol, as_of=as_of)
        cutoff = as_of or analysis.get("candle_ts")
        decision = None
        snapshot = None
        con = dbconn()
        if cutoff:
            decision_row = con.execute(
                "SELECT ts,symbol,action,confidence,reason,price,stop,target,equity "
                "FROM decisions WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                (symbol, cutoff),
            ).fetchone()
            snapshot_row = con.execute(
                "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,"
                "support_20,resistance_20,action,confidence,gate_passed,gate_reason,"
                "position_direction,rationale FROM market_snapshots "
                "WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                (symbol, cutoff),
            ).fetchone()
        else:
            decision_row = con.execute(
                "SELECT ts,symbol,action,confidence,reason,price,stop,target,equity "
                "FROM decisions WHERE symbol=? ORDER BY ts DESC LIMIT 1", (symbol,)
            ).fetchone()
            snapshot_row = con.execute(
                "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,"
                "support_20,resistance_20,action,confidence,gate_passed,gate_reason,"
                "position_direction,rationale FROM market_snapshots "
                "WHERE symbol=? ORDER BY ts DESC LIMIT 1", (symbol,)
            ).fetchone()
        decision = dict(decision_row) if decision_row else None
        if decision:
            decision["source"] = _decision_source(decision["reason"], decision["action"] == "UPDATE")
        snapshot = dict(snapshot_row) if snapshot_row else None
        return jsonify(ok=True, symbol=symbol, analysis=analysis, decision=decision,
                       hull_indicators={} if as_of else _live_hull_indicators(symbol).get(symbol, {}),
                       snapshot=snapshot, context_time=cutoff,
                       view_mode="ENTRY" if as_of else "LATEST")
    except Exception as exc:
        app.logger.exception("Shared market analysis failed for %s", symbol)
        return jsonify(ok=False, error=str(exc)), 500
    finally:
        if con is not None:
            con.close()


def _stored_entry_lens_analysis(entry_analysis, symbol, entry_ts):
    """Build the Trade Details view from the immutable Lens packet saved at entry."""
    if not isinstance(entry_analysis, dict):
        return None
    reviews = entry_analysis.get("lens_reviews")
    if not isinstance(reviews, list):
        return None

    directions = {
        "LONG": {"passed": 0, "evaluated": 0, "filters": []},
        "SHORT": {"passed": 0, "evaluated": 0, "filters": []},
    }
    timeframes = {}
    candle_ts = None
    for review in reviews:
        if not isinstance(review, dict):
            continue
        direction = str(review.get("direction") or "").strip().upper()
        if direction not in directions:
            continue
        key = str(review.get("lens_key") or "")
        metrics = review.get("metrics")
        metrics = metrics if isinstance(metrics, dict) else {}
        checks = review.get("checks")
        checks = checks if isinstance(checks, dict) else {}
        if not timeframes and isinstance(metrics.get("timeframes"), dict):
            timeframes = metrics["timeframes"]
        candle_ts = candle_ts or review.get("candle_ts")
        passed = review.get("passed") is True or (
            type(review.get("passed")) is int and review.get("passed") == 1
        )
        item = {
            "key": key,
            "name": strategy_forward.STRATEGY_NAMES.get(key, key),
            "passed": passed,
            "score": float(review.get("score") or 0.0),
            "reason": str(review.get("reason") or ""),
            "checks": checks,
            "metrics": metrics,
        }
        directions[direction]["filters"].append(item)
        directions[direction]["evaluated"] += 1
        directions[direction]["passed"] += int(passed)

    if not any(direction["evaluated"] for direction in directions.values()):
        return None

    legacy_keys = {
        "LENS_TREND_ALIGNMENT", "LENS_MOMENTUM_VOLUME", "LENS_PULLBACK_ENTRY",
        "LENS_BREAKOUT_CONFIRMATION", "LENS_EXHAUSTION_GUARD",
    }
    lens2_keys = set(trade_intelligence.LENS_KEYS)
    key_sets = {
        direction: [item["key"] for item in value["filters"]]
        for direction, value in directions.items()
    }
    if all(len(keys) == len(lens2_keys) and set(keys) == lens2_keys
           for keys in key_sets.values()):
        lens_version = "2.0"
    elif all(len(keys) == len(legacy_keys) and set(keys) == legacy_keys
             for keys in key_sets.values()):
        lens_version = "1.0"
    else:
        lens_version = "INCOMPLETE"

    return {
        "available": True,
        "symbol": str(symbol or entry_analysis.get("symbol") or "").upper(),
        "candle_ts": candle_ts or entry_ts,
        "timeframes": timeframes,
        "directions": directions,
        "lens_version": lens_version,
        "source": "entry_analysis_json",
    }


@app.route("/api/analysis/intelligence")
def analysis_intelligence_api():
    con = None
    try:
        con = dbconn()
        report = trade_intelligence.build_dashboard_report(con)
        return jsonify(ok=True, report=report)
    except Exception as exc:
        app.logger.exception("Trade intelligence report failed")
        return jsonify(ok=False, error=str(exc)), 500
    finally:
        if con is not None:
            con.close()


@app.route("/api/analysis/trades")
def analysis_trades_api():
    con = None
    try:
        con = dbconn()
        rows = [dict(r) for r in con.execute(
            "SELECT id,symbol,entry_ts,exit_ts,direction,entry,exit,pnl,reason,margin,leverage,"
            "entry_build_version,entry_quality_score,entry_regime,entry_rsi,mfe_r,mae_r "
            "FROM trades ORDER BY COALESCE(exit_ts,entry_ts) DESC,id DESC LIMIT 200"
        ).fetchall()]
        first = con.execute("SELECT MIN(entry_ts) FROM trades").fetchone()[0]
        last = con.execute("SELECT MAX(COALESCE(exit_ts,entry_ts)) FROM trades").fetchone()[0]
        return jsonify(ok=True, trades=rows, first_trade_ts=first, last_trade_ts=last)
    except Exception as exc:
        app.logger.exception("Trade analysis list failed")
        return jsonify(ok=False, error=str(exc)), 500
    finally:
        if con is not None:
            con.close()


@app.route("/api/strategies/toggle", methods=["POST"])
def strategies_toggle():
    """Enable/disable new entries for one isolated Forward PAPER experiment."""
    payload = request.get_json(silent=True) or {}
    try:
        key = str(payload.get("key") or "").upper()
        enabled = bool(payload.get("enabled"))
        strategy_forward.toggle_strategy(key, enabled)
        return jsonify(ok=True, key=key, enabled=enabled)
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except Exception as exc:
        app.logger.exception("Forward strategy toggle failed")
        return jsonify(ok=False, error=str(exc)), 500


def _run_full_history_strategy_scan():
    """Run the read-only historical Strategy Lab over every stored market snapshot."""
    output_dir = Path.home() / "autotrading" / "strategies" / "reports" / "history_auto"
    script = ROOT / "strategy_lab.py"
    started = datetime.now(timezone.utc).isoformat()
    with _strategy_history_scan_lock:
        _strategy_history_scan.update({
            "running": True, "started_at": started, "finished_at": None,
            "returncode": None, "output": "", "error": None, "output_dir": str(output_dir)
        })
    try:
        if not DB_PATH.exists():
            raise FileNotFoundError(f"PAPER DB nerasta: {DB_PATH}")
        if not script.exists():
            raise FileNotFoundError(f"Strategy Lab skriptas nerastas: {script}")
        output_dir.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(
            [sys.executable, str(script), "--db", str(DB_PATH), "--out-dir", str(output_dir)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=300
        )
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        with _strategy_history_scan_lock:
            _strategy_history_scan.update({
                "running": False, "finished_at": datetime.now(timezone.utc).isoformat(),
                "returncode": int(result.returncode), "output": output[-12000:],
                "error": None if result.returncode == 0 else f"Strategy Lab baigėsi su kodu {result.returncode}."
            })
    except Exception as exc:
        with _strategy_history_scan_lock:
            _strategy_history_scan.update({
                "running": False, "finished_at": datetime.now(timezone.utc).isoformat(),
                "returncode": -1, "error": str(exc), "output": ""
            })


@app.route("/api/strategies/historical-scan", methods=["POST"])
def strategies_historical_scan_start():
    """Start a one-off full history scan; it never writes to the main PAPER DB."""
    with _strategy_history_scan_lock:
        if _strategy_history_scan.get("running"):
            return jsonify(ok=True, running=True, message="Istorijos perskenavimas jau vyksta.")
        _strategy_history_scan["running"] = True
    thread = threading.Thread(target=_run_full_history_strategy_scan, daemon=True,
                              name="strategy-history-scan")
    thread.start()
    return jsonify(ok=True, running=True, message="Pradėtas visos PAPER istorijos perskenavimas."), 202


@app.route("/api/strategies/historical-scan/status")
def strategies_historical_scan_status():
    with _strategy_history_scan_lock:
        return jsonify(ok=True, **dict(_strategy_history_scan))


@app.route("/api/status")
def status():
    # The chart selector and market picker use this dashboard process' ASSETS.
    # The trading engine refreshes its own universe in a separate process, so
    # populate the dashboard cache here as well (once per six-hour cache window).
    if not ASSETS:
        try:
            refresh_assets()
        except Exception as asset_error:
            app.logger.warning("Dashboard asset list refresh failed: %s", asset_error)
    with bot_lock:
        running = bot_status()
        trading_paused = bool(running and PAUSE_FILE.exists())
    engine_state = "PAUSED" if trading_paused else "RUNNING" if running else "STOPPED"
    con = None
    try:
        con = dbconn()
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "state" in tables:
            ensure_shared_portfolio(con)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "portfolio" in tables and con.execute("SELECT 1 FROM portfolio WHERE id=1").fetchone():
            ensure_capital_transactions(con)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        state = [dict(r) for r in con.execute("SELECT * FROM state ORDER BY symbol")] if "state" in tables else []
        if "position_risk" in tables:
            risk_by_symbol = {str(r["symbol"]).upper(): dict(r) for r in con.execute("SELECT * FROM position_risk")}
            for position in state:
                risk_row = risk_by_symbol.get(str(position.get("symbol") or "").upper(), {})
                position.update({
                    "liquidation_mark_price": risk_row.get("mark_price"),
                    "liquidation_price": risk_row.get("liquidation_price"),
                    "liquidation_mmr": risk_row.get("mmr"),
                    "liquidation_mm_deduction": risk_row.get("mm_deduction"),
                    "liquidation_risk_limit_value": risk_row.get("risk_limit_value"),
                    "liquidation_risk_tier_id": risk_row.get("risk_tier_id"),
                    "liquidation_max_leverage": risk_row.get("max_leverage"),
                    "liquidation_distance_pct": risk_row.get("distance_pct"),
                    "liquidation_status": risk_row.get("status"),
                    "liquidation_detail": risk_row.get("detail"),
                    "liquidation_updated_at": risk_row.get("updated_at"),
                })
        decisions = [dict(r) for r in con.execute("SELECT ts,symbol,action,confidence,reason,price,stop,target,equity FROM decisions ORDER BY ts DESC LIMIT 100")] if "decisions" in tables else []
        trades = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100")] if "trades" in tables else []
        # V5.8.47: enrich decisions with the matching technical snapshot and execution status.
        snapshot_by_key = {}
        snapshots_by_symbol = {}
        if "market_snapshots" in tables:
            snap_rows = con.execute(
                "SELECT ts,symbol,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,"
                "support_20,resistance_20,gate_passed,gate_reason,rationale "
                "FROM market_snapshots ORDER BY ts DESC LIMIT 5000"
            ).fetchall()
            for sr in snap_rows:
                snap_dict = dict(sr)
                snap_symbol = str(sr["symbol"] or "").upper()
                snapshot_by_key.setdefault((str(sr["ts"]), snap_symbol), snap_dict)
                snapshots_by_symbol.setdefault(snap_symbol, []).append(snap_dict)

        def _analysis_dt(value):
            try:
                dt = datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
                return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
            except (TypeError, ValueError, OverflowError):
                return None

        # Parse snapshot timestamps once per API response, not once per decision.
        for _symbol, _rows in list(snapshots_by_symbol.items()):
            snapshots_by_symbol[_symbol] = [(_analysis_dt(_row.get("ts")), _row) for _row in _rows]

        def _compact_analysis_summary(action, snap, fallback_reason=""):
            if snap:
                parts = []
                ema20, ema50, ema200 = snap.get("ema20"), snap.get("ema50"), snap.get("ema200")
                try:
                    if None not in (ema20, ema50, ema200):
                        e20, e50, e200 = float(ema20), float(ema50), float(ema200)
                        trend = "BULLISH" if e20 > e50 > e200 else "BEARISH" if e20 < e50 < e200 else "MIXED"
                        parts.append(f"EMA {trend}")
                except (TypeError, ValueError):
                    pass
                for key, label, suffix in (("rsi", "RSI", ""), ("adx", "ADX", ""), ("volume_ratio", "VOL", "x")):
                    try:
                        value = snap.get(key)
                        if value is not None and math.isfinite(float(value)):
                            parts.append(f"{label} {float(value):.1f}{suffix}")
                    except (TypeError, ValueError):
                        pass
                if parts:
                    gate_text = str(snap.get("gate_reason") or "").strip()
                    if gate_text:
                        parts.append(gate_text[:140])
                    return " · ".join(parts)
                rationale = str(snap.get("rationale") or snap.get("gate_reason") or "").strip()
                if rationale:
                    return rationale[:240]
            return ("Sprendimo priežastis: " + str(fallback_reason).strip())[:260] if str(fallback_reason or "").strip() else "Techninių duomenų momentinė kopija šiam signalui nerasta."
        open_by_symbol = {
            str(p.get("symbol") or "").upper(): dict(p)
            for p in state if float(p.get("qty") or 0) > 0
        }
        closed_entries = []
        if "trades" in tables:
            trade_cols = {r[1] for r in con.execute("PRAGMA table_info(trades)")}
            if {"symbol","entry_ts","direction"}.issubset(trade_cols):
                closed_entries = [
                    (str(t["symbol"] or "").upper(), str(t["direction"] or "LONG").upper(), str(t["entry_ts"] or ""))
                    for t in con.execute("SELECT symbol,entry_ts,direction FROM trades WHERE entry_ts IS NOT NULL")
                ]
        for dec in decisions:
            symbol = str(dec.get("symbol") or "").upper()
            decision_ts = str(dec.get("ts") or "")
            snap = snapshot_by_key.get((decision_ts, symbol), {})
            # Exact timestamps are ideal, but decisions and market snapshots can be
            # written on separate loops. Fall back only to a prior same-symbol
            # snapshot (never future data), up to 30 minutes old.
            if not snap:
                decision_dt = _analysis_dt(decision_ts)
                best_snap = None
                best_age = None
                if decision_dt is not None:
                    for candidate_dt, candidate in snapshots_by_symbol.get(symbol, []):
                        if candidate_dt is None or candidate_dt > decision_dt:
                            continue
                        age = (decision_dt - candidate_dt).total_seconds()
                        if 0 <= age <= 1800 and (best_age is None or age < best_age):
                            best_snap, best_age = candidate, age
                if best_snap:
                    snap = best_snap
                    dec["analysis_snapshot_ts"] = best_snap.get("ts")
                    dec["analysis_age_minutes"] = round(float(best_age)/60.0, 1)
            action = str(dec.get("action") or "").upper()
            direction = "LONG" if action == "BUY" else "SHORT" if action == "SELL" else ""
            symbol = str(dec.get("symbol") or "").upper()
            opened = False
            if direction:
                opened = symbol in open_by_symbol and str(open_by_symbol[symbol].get("direction") or "LONG").upper() == direction
                if not opened:
                    opened = any(
                        s == symbol and d == direction and ts and abs(
                            (datetime.fromisoformat(str(dec["ts"]).replace("Z","+00:00")) -
                             datetime.fromisoformat(ts.replace("Z","+00:00"))).total_seconds()
                        ) <= 10
                        for s,d,ts in closed_entries
                        if dec.get("ts")
                    )
            reason_upper = str(dec.get("reason") or "").strip().upper()
            gate_reason_text = str(snap.get("gate_reason") or "")
            max_open_block = "Blocked: Max opened trades" in (str(dec.get("reason") or "") + " " + gate_reason_text)
            if max_open_block:
                dec["block_reason"] = gate_reason_text or next((part.strip() for part in str(dec.get("reason") or "").split("|") if "Blocked: Max opened trades" in part), "Blocked: Max opened trades")
            is_position_event = (
                action == "UPDATE" and (
                    reason_upper.startswith("POSITION MANAGEMENT:")
                    or reason_upper.startswith("TP REACHED:")
                    or "MOVED SL TO FEE-ADJUSTED BREAKEVEN" in reason_upper
                )
            )
            dec["source"] = _decision_source(reason_upper, is_position_event)
            if action == "UPDATE":
                dec["status"] = "Opened" if symbol in open_by_symbol else "Closed/Not active"
            else:
                dec["status"] = (dec.get("block_reason") if max_open_block else ("Opened" if opened else "Not opened")) if direction else "—"
            dec["gate_passed"] = snap.get("gate_passed")
            dec["gate_reason"] = snap.get("gate_reason") or ""
            dec["analysis"] = {k:snap.get(k) for k in (
                "ema20","ema50","ema200","rsi","adx","macd_hist","atr",
                "volume_ratio","support_20","resistance_20"
            )} if snap else {}
            dec["analysis_summary"] = _compact_analysis_summary(action, snap, dec.get("gate_reason") or dec.get("reason") or "")
            # V5.8.101: diagnostics and concise analysis are display-only.
            q = dec["analysis"] or {}
            try:
                adx_value = float(q.get("adx")) if q.get("adx") is not None else None
                rsi_value = float(q.get("rsi")) if q.get("rsi") is not None else None
                ema20_value = float(q.get("ema20")) if q.get("ema20") is not None else None
                ema50_value = float(q.get("ema50")) if q.get("ema50") is not None else None
                ema200_value = float(q.get("ema200")) if q.get("ema200") is not None else None
                macd_value = float(q.get("macd_hist")) if q.get("macd_hist") is not None else None
                dec["trend_strength"] = (
                    "STRONG" if adx_value is not None and adx_value >= 25
                    else "MODERATE" if adx_value is not None and adx_value >= 20
                    else "WEAK" if adx_value is not None else "UNKNOWN"
                )
                dec["rsi_state"] = (
                    "OVERBOUGHT" if rsi_value is not None and rsi_value > 70
                    else "OVERSOLD" if rsi_value is not None and rsi_value < 30
                    else "NORMAL" if rsi_value is not None else "UNKNOWN"
                )
                tech_forecast = (
                    "BULLISH" if None not in (ema20_value, ema50_value, ema200_value, rsi_value, macd_value)
                    and ema20_value > ema50_value > ema200_value and rsi_value >= 52 and macd_value > 0
                    else "BEARISH" if None not in (ema20_value, ema50_value, ema200_value, rsi_value, macd_value)
                    and ema20_value < ema50_value < ema200_value and rsi_value <= 48 and macd_value < 0
                    else "NEUTRAL"
                )
                dec["technical_forecast"] = tech_forecast
                signal_direction = "BULLISH" if action == "BUY" else "BEARISH" if action == "SELL" else ""
                dec["signal_conflict"] = bool(signal_direction and tech_forecast not in ("NEUTRAL", signal_direction))
            except (TypeError, ValueError):
                dec["trend_strength"] = dec["rsi_state"] = "UNKNOWN"
                dec["technical_forecast"] = "UNKNOWN"
                dec["signal_conflict"] = False
        all_trades = [dict(r) for r in con.execute("SELECT * FROM trades WHERE exit_ts IS NOT NULL AND exit_ts<>'' ORDER BY exit_ts ASC")] if "trades" in tables else []
        # Monthly account return is calculated on realized opening equity, not by adding
        # individual trade ROIs (which can double-count reused/overlapping margin).
        # A separate trade-ROI sum is retained as a diagnostic only.
        local_now = datetime.now().astimezone()
        month_start_local = local_now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        current_month_key = local_now.strftime("%Y-%m")
        monthly_roi_pct = None
        monthly_roi_count = 0
        monthly_realized_pnl = 0.0
        monthly_trade_roi_sum_pct = 0.0
        monthly_trade_roi_count = 0
        prior_realized_pnl = 0.0
        month_opening_contributions = 0.0
        month_weighted_external_flows = 0.0
        month_period_seconds = max(1.0, (local_now - month_start_local).total_seconds())

        def _parse_trade_time(value):
            dt = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone()

        for trade_row in all_trades:
            try:
                exit_dt_local = _parse_trade_time(trade_row.get("exit_ts"))
                trade_pnl = float(trade_row.get("pnl") or 0.0)
                if exit_dt_local < month_start_local:
                    prior_realized_pnl += trade_pnl
                    continue
                if exit_dt_local.strftime("%Y-%m") != current_month_key:
                    continue
                monthly_realized_pnl += trade_pnl
                monthly_roi_count += 1
                margin_value = float(trade_row.get("margin") or trade_row.get("initial_margin") or trade_row.get("position_margin") or 0)
                if margin_value <= 0:
                    qty_value = float(trade_row.get("qty") or trade_row.get("quantity") or 0)
                    entry_value = float(trade_row.get("entry") or trade_row.get("entry_price") or 0)
                    leverage_value = float(trade_row.get("leverage") or 0)
                    if qty_value > 0 and entry_value > 0 and leverage_value > 0:
                        margin_value = qty_value * entry_value / leverage_value
                if margin_value > 0:
                    monthly_trade_roi_sum_pct += trade_pnl / margin_value * 100.0
                    monthly_trade_roi_count += 1
            except (TypeError, ValueError, OverflowError):
                continue

        # The BASELINE capital-ledger row is a migration marker for the original
        # contributed capital; count it as pre-month capital even if its synthetic
        # timestamp was placed immediately before the first historical trade.
        if "capital_transactions" in tables:
            try:
                capital_rows = con.execute("SELECT ts,kind,amount FROM capital_transactions ORDER BY ts,id").fetchall()
                for capital_row in capital_rows:
                    kind = str(capital_row["kind"] or "").upper()
                    amount = float(capital_row["amount"] or 0.0)
                    if kind == "BASELINE":
                        month_opening_contributions += amount
                        continue
                    try:
                        flow_dt = _parse_trade_time(capital_row["ts"])
                    except (TypeError, ValueError):
                        continue
                    if flow_dt < month_start_local:
                        month_opening_contributions += amount
                    elif flow_dt <= local_now:
                        remaining_fraction = max(0.0, min(1.0, (local_now - flow_dt).total_seconds() / month_period_seconds))
                        month_weighted_external_flows += amount * remaining_fraction
            except sqlite3.Error:
                month_opening_contributions = 0.0
        if month_opening_contributions <= 0 and "portfolio" in tables:
            try:
                capital_row = con.execute("SELECT starting_capital FROM portfolio WHERE id=1").fetchone()
                month_opening_contributions = float(capital_row["starting_capital"] or 0.0) if capital_row else 0.0
            except (sqlite3.Error, TypeError, ValueError):
                month_opening_contributions = 0.0

        monthly_opening_equity = month_opening_contributions + prior_realized_pnl
        monthly_roi_denominator = monthly_opening_equity + month_weighted_external_flows
        if monthly_roi_denominator > 0:
            monthly_roi_pct = monthly_realized_pnl / monthly_roi_denominator * 100.0
        monthly_roi_basis = "REALIZED_PNL / MODIFIED_DIETZ_WEIGHTED_OPENING_EQUITY; UNREALIZED_PNL_EXCLUDED"
        if "api_usage" in tables:
            usage_columns = {r[1] for r in con.execute("PRAGMA table_info(api_usage)")}
            if "cached_input_tokens" not in usage_columns:
                con.execute("ALTER TABLE api_usage ADD COLUMN cached_input_tokens INTEGER DEFAULT 0")
            if "reasoning_tokens" not in usage_columns:
                con.execute("ALTER TABLE api_usage ADD COLUMN reasoning_tokens INTEGER DEFAULT 0")
            con.commit()
        api_cost = con.execute("SELECT COALESCE(SUM(cost_usd),0) FROM api_usage").fetchone()[0] if "api_usage" in tables else 0
        daily_api_cost = con.execute("SELECT COALESCE(SUM(cost_usd),0) FROM api_usage WHERE date(ts)=date('now')").fetchone()[0] if "api_usage" in tables else 0
        api_tokens = con.execute(
            "SELECT COALESCE(SUM(input_tokens),0) input_tokens, "
            "COALESCE(SUM(output_tokens),0) output_tokens, "
            "COALESCE(SUM(cached_input_tokens),0) cached_input_tokens, "
            "COALESCE(SUM(reasoning_tokens),0) reasoning_tokens FROM api_usage"
        ).fetchone() if "api_usage" in tables else {"input_tokens":0,"output_tokens":0,"cached_input_tokens":0,"reasoning_tokens":0}
        portfolio = dict(con.execute("SELECT * FROM portfolio WHERE id=1").fetchone()) if "portfolio" in tables and con.execute("SELECT 1 FROM portfolio WHERE id=1").fetchone() else None
        fee_rate = float(os.getenv("BYBIT_TAKER_FEE_RATE", "0.00055"))
        hull_fee_rate = float(strategy_forward.load_config()["hull_fee_rate"])
        realized_pnl = (
            sum(float(t.get("pnl") or 0) for t in all_trades)
            + sum(float(pos.get("partial_net_pnl_usdt") or 0) for pos in state if float(pos.get("qty") or 0) > 0)
        )
        direction_stats = summarize_trade_outcomes(all_trades)
        overall_stats = direction_stats["ALL"]
        wins = overall_stats["wins"]
        losses = overall_stats["losses"]
        breakevens = overall_stats["breakeven"]
        unclassified_closed = overall_stats["unclassified"]
        closed = len(all_trades)
        win_rate = overall_stats["win_rate"]
        unrealized_pnl = 0.0
        if portfolio:
            equity = float(portfolio["cash"])
            latest_prices = {x["symbol"]: float(x["price"] or 0) for x in decisions}
            for pos in state:
                qty = float(pos.get("qty") or 0)
                if qty <= 0:
                    continue
                symbol = pos["symbol"]
                last_price = 0.0
                mark_price = 0.0
                # P/L follows Bybit Linear Last Price; liquidation reference is the separate Mark Price.
                try:
                    last_price=float(get_bybit_prices().get(symbol) or 0)
                    if last_price<=0: raise RuntimeError("No Bybit Linear Last Price")
                except Exception:
                    last_price=float(latest_prices.get(symbol) or pos.get("entry") or 0)
                try:
                    mark_price=float(get_bybit_mark_prices().get(symbol) or 0)
                except Exception:
                    mark_price=0.0
                direction = 1 if str(pos.get("direction") or "LONG").upper() == "LONG" else -1
                entry = float(pos.get("entry") or 0)
                remaining_gross = direction * qty * (last_price-entry)
                entry_fee = float(pos.get("entry_fee") or 0)
                position_fee_rate = (
                    hull_fee_rate
                    if str(pos.get("strategy_source") or "").upper() in strategy_forward.HULL_ALPHA_KEYS
                    else fee_rate
                )
                exit_fee = qty * last_price * position_fee_rate
                partial_net = float(pos.get("partial_net_pnl_usdt") or 0)
                partial_entry_fee = float(pos.get("partial_entry_fee") or 0)
                partial_exit_fee = float(pos.get("partial_exit_fee") or 0)
                partial_gross = partial_net + partial_entry_fee + partial_exit_fee
                gross = partial_gross + remaining_gross
                total_fees = partial_entry_fee + partial_exit_fee + entry_fee + exit_fee
                net = partial_net + remaining_gross - entry_fee - exit_fee
                unrealized_pnl += remaining_gross - entry_fee - exit_fee
                pos["last_price"] = last_price
                pos["mark_price"] = mark_price or None
                pos["gross_pnl"] = gross
                pos["entry_fee"] = entry_fee
                pos["estimated_exit_fee"] = exit_fee
                pos["estimated_fees"] = total_fees
                pos["net_pnl"] = net
                # Cash already excludes entry fee and reserved margin; deduct estimated exit fee too.
                equity += float(pos.get("margin") or 0) + remaining_gross - exit_fee
            # Attach immutable ENTRY snapshot and refreshed LIVE technical forecast.
            for pos in state:
                if float(pos.get("qty") or 0) <= 0:
                    continue
                symbol = str(pos.get("symbol") or "").upper()
                entry_ts = str(pos.get("entry_ts") or "")
                entry_snap = {}
                if "market_snapshots" in tables and entry_ts:
                    try:
                        row = con.execute(
                            "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,rationale "
                            "FROM market_snapshots WHERE symbol=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                            (symbol, entry_ts)
                        ).fetchone()
                        if row: entry_snap = dict(row)
                    except Exception:
                        entry_snap = {}
                pos["entry_analysis"] = entry_snap
                try:
                    pos["live_analysis"] = _technical_snapshot(symbol)
                except Exception as analysis_error:
                    pos["live_analysis"] = {"error": str(analysis_error)}
                live = pos.get("live_analysis") or {}
                direction = str(pos.get("direction") or "LONG").upper()
                forecast = str(live.get("forecast") or "NEUTRAL")
                aligned = (direction == "LONG" and forecast == "BULLISH") or (direction == "SHORT" and forecast == "BEARISH")
                pos["analysis_status"] = "HOLD" if aligned else ("WARNING" if forecast == "NEUTRAL" else "DANGER")
                pos["analysis_direction"] = direction

            # V5.8.64: add a live UPDATE decision row for every open position.
            # This is presentation-only; it does not change order, SL or TP logic.
            for pos in state:
                if float(pos.get("qty") or 0) <= 0:
                    continue
                live = pos.get("live_analysis") or {}
                entry = pos.get("entry_analysis") or {}
                direction = str(pos.get("direction") or "LONG").upper()
                forecast = str(live.get("forecast") or "NEUTRAL").upper()
                status = str(pos.get("analysis_status") or "WARNING").upper()
                mark = float(pos.get("mark_price") or pos.get("entry") or 0)
                reasons = {
                    "HOLD": "Pozicijos kryptį palaiko 15m techninė analizė; SL/TP automatiškai nekeičiami.",
                    "WARNING": "15m kryptinis patvirtinimas silpnas arba neutralus; stebėti, SL/TP automatiškai nekeičiami.",
                    "DANGER": "15m techninė prognozė prieštarauja pozicijos krypčiai; įvertinti riziką, automatinis uždarymas neatliekamas.",
                    "EXIT": "15m techninis scenarijus nebegalioja; peržiūrėti poziciją."
                }
                try:
                    technical_score = max(0.0, min(100.0, float(live.get("confidence"))))
                    technical_confidence = technical_score / 100.0
                except (TypeError, ValueError):
                    technical_score = None
                    technical_confidence = None
                rsi_value = live.get("rsi")
                adx_value = live.get("adx")
                volume_value = live.get("volume_ratio")
                trend_label = "STRONG" if adx_value is not None and float(adx_value) >= 25 else "MODERATE" if adx_value is not None and float(adx_value) >= 20 else "WEAK" if adx_value is not None else "UNKNOWN"
                rsi_state = ("OVERBOUGHT" if rsi_value is not None and float(rsi_value) > 70
                             else "OVERSOLD" if rsi_value is not None and float(rsi_value) < 30
                             else "NORMAL" if rsi_value is not None else "UNKNOWN")
                signal_conflict = bool(forecast not in ("NEUTRAL", "UNKNOWN") and not aligned)
                direction_label = "palaikoma" if aligned else "prieštarauja" if forecast not in ("NEUTRAL", "UNKNOWN") else "neutrali"
                analysis_summary = (
                    f"15m {forecast} · pozicijos kryptis {direction_label} · TREND {trend_label} · "
                    f"RSI {float(rsi_value):.1f}" if rsi_value is not None else f"15m {forecast} · pozicijos kryptis {direction_label} · TREND {trend_label}"
                )
                if adx_value is not None:
                    analysis_summary += f" · ADX {float(adx_value):.1f}"
                if volume_value is not None:
                    analysis_summary += f" · VOL {float(volume_value):.2f}x"
                candle_close_ts = live.get("candle_close_ts")
                row_ts = (datetime.fromtimestamp(float(candle_close_ts)/1000.0, timezone.utc).isoformat()
                          if candle_close_ts else datetime.now(timezone.utc).isoformat())
                decisions.insert(0, {
                    "ts": row_ts,
                    "symbol": str(pos.get("symbol") or "").upper(),
                    "action": "UPDATE",
                    # For POSITION rows this is the 15m technical score / 100, not an AI probability.
                    "confidence": technical_confidence,
                    "confidence_kind": "TECH",
                    "technical_score": technical_score,
                    "reason": reasons.get(status, reasons["WARNING"]) + f" Prognozė: {forecast}. {analysis_summary}",
                    "analysis_summary": analysis_summary,
                    "price": mark,
                    "stop": pos.get("stop"),
                    "target": pos.get("target"),
                    "equity": None,
                    "source": "POSITION",
                    "status": "Opened",
                    # Populate the exact diagnostic fields consumed by the AI Analysis page.
                    # These come from the live completed-15m technical snapshot, not an AI probability.
                    "trend_strength": trend_label,
                    "rsi_state": rsi_state,
                    "technical_forecast": forecast,
                    "signal_conflict": signal_conflict,
                    "gate_passed": None,
                    "gate_reason": f"{status} · {forecast}",
                    "analysis": {k: live.get(k) for k in (
                        "ema20","ema50","ema200","rsi","adx","macd_hist","atr",
                        "volume_ratio","support_20","resistance_20"
                    )},
                    "entry_analysis": entry,
                    "forecast": forecast,
                    "analysis_status": status,
                    "analysis_timeframe": "15m",
                    "analysis_candle_ts": live.get("candle_ts"),
                    "entry_price": pos.get("entry"),
                    "mark_price": mark,
                    "net_pnl": pos.get("net_pnl"),
                })
            portfolio["equity"] = equity
            portfolio["reserved_margin"] = sum(float(x.get("margin") or 0) for x in state if float(x.get("qty") or 0) > 0)
            portfolio["free_margin"] = float(portfolio.get("cash") or 0)
            portfolio["realized_pnl"] = realized_pnl
            portfolio["unrealized_pnl"] = unrealized_pnl
            portfolio["total_pnl"] = equity - float(portfolio.get("starting_capital") or 0)

        # Chronological equity history includes original deposits, later deposits, and trade P/L.
        equity_history = []
        if portfolio:
            events = []
            capital_rows = []
            try:
                capital_rows = [dict(r) for r in con.execute(
                    "SELECT id,ts,kind,amount FROM capital_transactions ORDER BY ts,id"
                ).fetchall()]
            except sqlite3.Error:
                capital_rows = []
            for item in capital_rows:
                try:
                    dt = datetime.fromisoformat(str(item["ts"]).replace("Z", "+00:00"))
                    events.append((int(dt.timestamp()), 0, int(item["id"]), float(item["amount"] or 0.0), item["kind"]))
                except Exception:
                    continue
            for trade in all_trades:
                try:
                    dt = datetime.fromisoformat(str(trade.get("exit_ts") or "").strip().replace("Z", "+00:00"))
                    events.append((int(dt.timestamp()), 1, int(trade.get("id") or 0), float(trade.get("pnl") or 0.0), "TRADE_PNL"))
                except Exception:
                    continue
            events.sort(key=lambda x: (x[0], x[1], x[2]))
            running_equity = 0.0
            last_ts = None
            if events:
                for ts, order, event_id, amount, kind in events:
                    running_equity += amount
                    last_ts = int(ts) if last_ts is None else max(int(ts), last_ts + 1)
                    equity_history.append({"time": last_ts, "value": round(running_equity, 8)})
            else:
                running_equity = float(portfolio.get("starting_capital") or 0)
                last_ts = int(time.time()) - 86400
                equity_history.append({"time": last_ts, "value": round(running_equity, 8)})
            equity_history.append({
                "time": max(int(time.time()), last_ts + 1),
                "value": round(float(portfolio["equity"]), 8)
            })
        con.close()
        con = None
        response = jsonify(ok=True, running=running, trading_paused=trading_paused, engine_state=engine_state, db=str(DB_PATH), state=state,
                       decisions=decisions, trades=trades, api_cost=api_cost, daily_api_cost=daily_api_cost, api_tokens=dict(api_tokens), selected_symbols=get_selected_symbols(), scan_mode=get_scan_mode(), assets=ASSETS,
                       settings=get_paper_settings(), ai_settings=get_ai_settings(), portfolio=portfolio, equity_history=equity_history,
                       fee_model={"venue":"Bybit USDT Perpetual","tier":"VIP 0","execution":"Taker / market","rate":fee_rate},
                       closed_trades=closed, wins=wins, losses=losses, breakevens=breakevens,
                       unclassified_closed=unclassified_closed, direction_stats=direction_stats,
                       win_rate=win_rate, realized_pnl=realized_pnl,
                       monthly_roi_pct=monthly_roi_pct, monthly_roi_count=monthly_roi_count,
                       monthly_realized_pnl=monthly_realized_pnl, monthly_opening_equity=monthly_opening_equity,
                       monthly_roi_denominator=monthly_roi_denominator,
                       monthly_trade_roi_sum_pct=monthly_trade_roi_sum_pct, monthly_trade_roi_count=monthly_trade_roi_count,
                       monthly_roi_basis=monthly_roi_basis,
                       unrealized_pnl=unrealized_pnl, total_pnl=(float(portfolio["total_pnl"]) if portfolio else realized_pnl+unrealized_pnl),
                       logs=bot_log[-80:])
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response
    except Exception as e:
        return jsonify(ok=False, running=running, trading_paused=trading_paused, engine_state=engine_state, error=str(e), logs=bot_log[-80:]), 500
    finally:
        if con is not None:
            con.close()



@app.route("/api/trade/<int:trade_id>")
def trade_details(trade_id):
    con = None
    try:
        con = dbconn()
        trade = con.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
        if not trade:
            return jsonify(ok=False, error="Sandoris nerastas."), 404
        t = dict(trade)
        try:
            t["entry_analysis"] = json.loads(t.get("entry_analysis_json") or "{}")
        except Exception:
            t["entry_analysis"] = {}
        t["entry_lens_analysis"] = _stored_entry_lens_analysis(
            t["entry_analysis"], t.get("symbol"), t.get("entry_ts")
        )
        start_ts, end_ts = str(t.get("entry_ts") or ""), str(t.get("exit_ts") or "")
        if not end_ts:
            end_ts = datetime.now(timezone.utc).isoformat()
        symbol = str(t.get("symbol") or "").upper()
        decisions = []
        snapshots = []
        if start_ts and end_ts:
            decisions = [dict(r) for r in con.execute(
                "SELECT ts,symbol,action,confidence,reason,price,stop,target,equity "
                "FROM decisions WHERE symbol=? AND ts>=? AND ts<=? ORDER BY ts ASC",
                (symbol, start_ts, end_ts)).fetchall()]
            # Keep the original entry SL/TP separate from the latest persisted protective levels.
            latest_stop = next((r.get("stop") for r in reversed(decisions)
                                if r.get("stop") is not None and float(r.get("stop") or 0) > 0), None)
            tp_event = next((r for r in decisions if "tp reached" in str(r.get("reason") or "").lower()), None)
            t["active_stop"] = latest_stop or t.get("entry_stop") or t.get("initial_stop")
            t["tp_activated"] = int(bool(t.get("tp_activated") or tp_event))
            if tp_event:
                t["tp_reached_ts"] = tp_event.get("ts")
                prior_tp = next((r.get("target") for r in reversed(decisions)
                                 if str(r.get("ts") or "") <= str(tp_event.get("ts") or "")
                                 and r.get("target") is not None and float(r.get("target") or 0) > 0), None)
                t["tp_reached_price"] = prior_tp or t.get("target")
            snapshots = [dict(r) for r in con.execute(
                "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,"
                "support_20,resistance_20,action,confidence,gate_passed,gate_reason,"
                "position_direction,rationale FROM market_snapshots "
                "WHERE symbol=? AND ts>=? AND ts<=? ORDER BY ts ASC",
                (symbol, start_ts, end_ts)).fetchall()]
        return jsonify(ok=True, trade=t, decisions=decisions, snapshots=snapshots)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500
    finally:
        if con is not None:
            con.close()


@app.route("/api/trade-chart/<int:trade_id>")
def trade_chart(trade_id):
    con = None
    try:
        con = dbconn()
        row = con.execute("SELECT id,symbol,entry_ts,exit_ts FROM trades WHERE id=?", (trade_id,)).fetchone()
        if not row:
            return jsonify(ok=False, error="Sandoris nerastas."), 404
        t = dict(row)
        symbol = str(t.get("symbol") or "").upper()
        if symbol not in ALLOWED_SYMBOLS:
            return jsonify(ok=False, error="Neleistina prekybos pora."), 400
        start = datetime.fromisoformat(str(t["entry_ts"]).replace("Z","+00:00"))
        end = datetime.fromisoformat(str(t["exit_ts"]).replace("Z","+00:00")) if t.get("exit_ts") else datetime.now(timezone.utc)
        if start.tzinfo is None: start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None: end = end.replace(tzinfo=timezone.utc)
        duration = max(0, (end-start).total_seconds())
        if duration <= 3*3600: interval, label, interval_ms = "1", "1m", 60_000
        elif duration <= 12*3600: interval, label, interval_ms = "3", "3m", 180_000
        elif duration <= 2*86400: interval, label, interval_ms = "5", "5m", 300_000
        elif duration <= 7*86400: interval, label, interval_ms = "15", "15m", 900_000
        elif duration <= 30*86400: interval, label, interval_ms = "60", "1h", 3_600_000
        elif duration <= 120*86400: interval, label, interval_ms = "240", "4h", 14_400_000
        else: interval, label, interval_ms = "D", "1d", 86_400_000
        start_ms = int(start.timestamp()*1000)
        end_ms = int(end.timestamp()*1000)
        # Bybit kline timestamps identify candle OPEN time. A trade can open
        # mid-candle, so querying only from entry_ms silently drops its entry candle.
        query_start_ms = max(0, start_ms - interval_ms)
        response = requests.get(BYBIT_BASE_URL+"/v5/market/kline",
            params={"category":"linear","symbol":symbol,"interval":interval,
                    "start":query_start_ms,"end":end_ms,"limit":1000}, timeout=15)
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(str(payload.get("retMsg") or "Bybit API klaida"))
        rows = list(reversed(payload.get("result",{}).get("list",[])))
        candles = [{"time":int(x[0])//1000,"open":float(x[1]),"high":float(x[2]),
                    "low":float(x[3]),"close":float(x[4]),"volume":float(x[5])}
                   for x in rows if int(x[0]) <= end_ms and int(x[0]) + interval_ms > start_ms]
        entry_time = start_ms//1000
        entry_candle_row = next((c for c in candles
                                 if c["time"] <= entry_time < c["time"] + interval_ms//1000), None)
        entry_candle = entry_candle_row["time"] if entry_candle_row else None
        entry_price_row = con.execute("SELECT entry FROM trades WHERE id=?", (trade_id,)).fetchone()
        entry_price = float(entry_price_row["entry"] or 0) if entry_price_row else 0.0
        within_ohlc = bool(entry_candle_row and entry_price > 0 and entry_candle_row["low"] <= entry_price <= entry_candle_row["high"])
        return jsonify(ok=True,symbol=symbol,interval=label,interval_seconds=interval_ms//1000,
                       candles=candles,entry_time=entry_time,entry_candle_time=entry_candle,
                       entry_candle_match=bool(entry_candle_row),entry_candle_ohlc=({k:entry_candle_row[k] for k in ("open","high","low","close")} if entry_candle_row else None),
                       entry_price=entry_price,entry_within_ohlc=within_ohlc,exit_time=end_ms//1000)
    except Exception as e:
        return jsonify(ok=False,error=str(e)),502
    finally:
        if con is not None: con.close()


@app.route("/api/position-details/<symbol>")
def position_details(symbol):
    con = None
    try:
        con = dbconn()
        symbol = str(symbol or "").upper()
        row = con.execute("SELECT * FROM state WHERE symbol=? AND qty>0", (symbol,)).fetchone()
        if not row:
            return jsonify(ok=False, error="Aktyvi pozicija nerasta."), 404
        p = dict(row)
        start_ts = str(p.get("entry_ts") or "")
        end_ts = datetime.now(timezone.utc).isoformat()
        decisions = [dict(r) for r in con.execute(
            "SELECT ts,symbol,action,confidence,reason,price,stop,target,equity FROM decisions "
            "WHERE symbol=? AND ts>=? AND ts<=? ORDER BY ts ASC",
            (symbol, start_ts, end_ts)).fetchall()] if start_ts else []
        snapshots = [dict(r) for r in con.execute(
            "SELECT ts,price,ema20,ema50,ema200,rsi,adx,macd_hist,atr,volume_ratio,"
            "support_20,resistance_20,action,confidence,gate_passed,gate_reason,"
            "position_direction,rationale FROM market_snapshots WHERE symbol=? AND ts>=? AND ts<=? ORDER BY ts ASC",
            (symbol, start_ts, end_ts)).fetchall()] if start_ts else []
        risk_row = con.execute("SELECT liquidation_price,mark_price,risk_tier_id,mmr,distance_pct,status FROM position_risk WHERE symbol=?", (symbol,)).fetchone() if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='position_risk'").fetchone() else None
        # Live Last/Mark quotes are streamed to the browser through one shared
        # Bybit public WebSocket. Use only a recent in-process cache here; never
        # trigger another REST /market/tickers call while opening Trade Details.
        try:
            cache_fresh = (time.time() - _ticker_cache_at) <= 30
            last_price = float(_ticker_cache.get(symbol) or 0) or None if cache_fresh else None
            current_mark_price = float(_ticker_mark_cache.get(symbol) or 0) or None if cache_fresh else None
        except Exception:
            last_price = None
            current_mark_price = None
        trade = {"id":"OPEN-"+symbol,"symbol":symbol,"direction":p.get("direction") or "LONG",
                 "entry_ts":start_ts,"exit_ts":None,"entry":p.get("entry"),"exit":None,
                 "qty":p.get("qty"),"pnl":0,"leverage":p.get("leverage"),
                 "margin":p.get("margin"),"initial_stop":p.get("initial_stop"),
                 "active_stop":p.get("stop"),"stop":p.get("stop"),"entry_stop":p.get("stop"),
                 "target":p.get("target"),"tp_activated":int(p.get("tp_activated") or 0),"reason":"OPEN",
                 "liquidation_price":(risk_row["liquidation_price"] if risk_row else None),
                 "liquidation_mark_price":(risk_row["mark_price"] if risk_row else current_mark_price),
                 "last_price":last_price,"liquidation_tier":(risk_row["risk_tier_id"] if risk_row else None),
                 "liquidation_mmr":(risk_row["mmr"] if risk_row else None),
                 "liquidation_distance_pct":(risk_row["distance_pct"] if risk_row else None),
                 "liquidation_status":(risk_row["status"] if risk_row else None),
                 "entry_build_version":p.get("entry_build_version"),"entry_confidence":p.get("entry_confidence"),
                 "entry_gate_reason":p.get("entry_gate_reason"),"entry_quality_score":p.get("entry_quality_score"),
                 "entry_quality_json":p.get("entry_quality_json"),"entry_regime":p.get("entry_regime"),
                 "entry_rsi":p.get("entry_rsi"),"mfe_r":p.get("mfe_r"),"mae_r":p.get("mae_r"),
                 "mfe_pct":p.get("mfe_pct"),"mae_pct":p.get("mae_pct"),
                 "portfolio_risk_pct_at_entry":p.get("portfolio_risk_pct_at_entry"),
                 "entry_analysis_json":p.get("entry_analysis_json")}
        try:
            trade["entry_analysis"] = json.loads(trade.get("entry_analysis_json") or "{}")
        except Exception:
            trade["entry_analysis"] = {}
        trade["entry_lens_analysis"] = _stored_entry_lens_analysis(
            trade["entry_analysis"], trade.get("symbol"), trade.get("entry_ts")
        )
        return jsonify(ok=True,trade=trade,decisions=decisions,snapshots=snapshots)
    except Exception as e:
        return jsonify(ok=False,error=str(e)),500
    finally:
        if con is not None: con.close()

@app.route("/api/trade-chart/open/<symbol>")
def open_position_chart(symbol):
    try:
        symbol=str(symbol or "").upper()
        if symbol not in ALLOWED_SYMBOLS: return jsonify(ok=False,error="Neleistina prekybos pora."),400
        con=dbconn()
        row=con.execute("SELECT entry_ts,entry FROM state WHERE symbol=? AND qty>0",(symbol,)).fetchone()
        con.close()
        if not row or not row["entry_ts"]: return jsonify(ok=False,error="Aktyvios pozicijos pradžios laikas nerastas."),404
        start=datetime.fromisoformat(str(row["entry_ts"]).replace("Z","+00:00"))
        if start.tzinfo is None: start=start.replace(tzinfo=timezone.utc)
        end=datetime.now(timezone.utc)
        duration=(end-start).total_seconds()
        if duration<=3*3600: interval,label,interval_ms="1","1m",60_000
        elif duration<=12*3600: interval,label,interval_ms="3","3m",180_000
        elif duration<=2*86400: interval,label,interval_ms="5","5m",300_000
        elif duration<=7*86400: interval,label,interval_ms="15","15m",900_000
        elif duration<=30*86400: interval,label,interval_ms="60","1h",3_600_000
        elif duration<=120*86400: interval,label,interval_ms="240","4h",14_400_000
        else: interval,label,interval_ms="D","1d",86_400_000
        start_ms=int(start.timestamp()*1000); end_ms=int(end.timestamp()*1000)
        query_start_ms=max(0,start_ms-interval_ms)
        response=requests.get(BYBIT_BASE_URL+"/v5/market/kline",
            params={"category":"linear","symbol":symbol,"interval":interval,
                    "start":query_start_ms,"end":end_ms,"limit":1000},timeout=15)
        response.raise_for_status(); payload=response.json()
        if payload.get("retCode")!=0: raise RuntimeError(str(payload.get("retMsg") or "Bybit API klaida"))
        rows=list(reversed(payload.get("result",{}).get("list",[])))
        candles=[{"time":int(x[0])//1000,"open":float(x[1]),"high":float(x[2]),
                  "low":float(x[3]),"close":float(x[4]),"volume":float(x[5])}
                 for x in rows if int(x[0])<=end_ms and int(x[0])+interval_ms>start_ms]
        entry_time=int(start.timestamp())
        entry_candle_row=next((c for c in candles
                               if c["time"]<=entry_time<c["time"]+interval_ms//1000),None)
        entry_candle=entry_candle_row["time"] if entry_candle_row else None
        entry_price=float(row["entry"] or 0) if row else 0.0
        within_ohlc=bool(entry_candle_row and entry_price>0 and entry_candle_row["low"]<=entry_price<=entry_candle_row["high"])
        return jsonify(ok=True,symbol=symbol,interval=label,interval_seconds=interval_ms//1000,
                       candles=candles,entry_time=entry_time,entry_candle_time=entry_candle,
                       entry_candle_match=bool(entry_candle_row),entry_candle_ohlc=({k:entry_candle_row[k] for k in ("open","high","low","close")} if entry_candle_row else None),
                       entry_price=entry_price,entry_within_ohlc=within_ohlc,exit_time=None)
    except Exception as e: return jsonify(ok=False,error=str(e)),502

@app.route("/api/trade-chart/open/<symbol>/live")
def open_position_chart_live(symbol):
    """Return the latest forming Bybit Linear candle for an open Trade Details chart."""
    try:
        symbol = str(symbol or "").upper()
        refresh_assets()
        if symbol not in ALLOWED_SYMBOLS:
            return jsonify(ok=False, error="Neleistina Bybit USDT Perpetual pora."), 400
        interval_label = request.args.get("interval", "1m")
        interval_map = {"1m": ("1", 60000), "3m": ("3", 180000), "5m": ("5", 300000),
                        "15m": ("15", 900000), "1h": ("60", 3600000),
                        "4h": ("240", 14400000), "1d": ("D", 86400000)}
        if interval_label not in interval_map:
            return jsonify(ok=False, error="Netinkamas žvakės intervalas."), 400
        api_interval, interval_ms = interval_map[interval_label]
        response = requests.get(
            BYBIT_BASE_URL + "/v5/market/kline",
            params={"category": "linear", "symbol": symbol, "interval": api_interval, "limit": 3},
            timeout=10,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(str(payload.get("retMsg") or "Bybit kline error"))
        rows = list(reversed(payload.get("result", {}).get("list", [])))
        if not rows:
            return jsonify(ok=False, error="Bybit negrąžino naujausios žvakės."), 502
        now_ms = int(time.time() * 1000)
        current = None
        for item in rows:
            start_ms = int(item[0])
            if start_ms <= now_ms < start_ms + interval_ms:
                current = item
                break
        if current is None:
            current = rows[-1]
        start_ms = int(current[0])
        candle = {"time": start_ms // 1000, "open": float(current[1]), "high": float(current[2]),
                  "low": float(current[3]), "close": float(current[4]), "volume": float(current[5]),
                  "is_closed": start_ms + interval_ms <= now_ms}
        try:
            last_price = float(get_bybit_prices().get(symbol) or 0) or None
        except Exception:
            last_price = None
        try:
            mark_price = float(get_bybit_mark_prices().get(symbol) or 0) or None
        except Exception:
            mark_price = None
        if last_price is not None and not candle["is_closed"]:
            candle["close"] = last_price
            candle["high"] = max(candle["high"], last_price)
            candle["low"] = min(candle["low"], last_price)
        return jsonify(ok=True, symbol=symbol, category="linear", interval=interval_label,
                       candle=candle, last_price=last_price, mark_price=mark_price,
                       updated_at=now_ms, price_source="BYBIT_LINEAR_LAST_PRICE")
    except Exception as exc:
        app.logger.exception("Open trade live candle request failed")
        return jsonify(ok=False, error=str(exc)), 502


def market_trade_markers(con, symbol):
    """Build compact B/S, TP, BE and trailing/exit markers from persisted PAPER events."""
    markers = []
    def seconds(value):
        if not value:
            return None
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp())
        except Exception:
            return None

    def add_event(ts, label, position, color, shape="circle"):
        stamp = seconds(ts)
        if stamp is not None:
            markers.append({"time": stamp, "position": position, "color": color,
                            "shape": shape, "text": label})

    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        active = None
        if "state" in tables:
            active = con.execute(
                "SELECT symbol,entry_ts,direction,entry,stop,initial_stop,target,qty "
                "FROM state WHERE symbol=? AND qty>0", (symbol,)
            ).fetchone()
        if active:
            active = dict(active)
            direction = str(active.get("direction") or "LONG").upper()
            is_long = direction == "LONG"
            add_event(active.get("entry_ts"), "B" if is_long else "S",
                      "belowBar" if is_long else "aboveBar",
                      "#00d68f" if is_long else "#ff5d73",
                      "arrowUp" if is_long else "arrowDown")
            start_ts = active.get("entry_ts")
            if "decisions" in tables and start_ts:
                rows = con.execute(
                    "SELECT ts,reason,stop,target FROM decisions "
                    "WHERE symbol=? AND ts>=? ORDER BY ts ASC", (symbol, start_ts)
                ).fetchall()
                last_trail_stop = float(active.get("initial_stop") or active.get("stop") or 0)
                trail_events = []
                for row in rows:
                    reason = str(row["reason"] or "").lower()
                    if "tp reached" in reason:
                        add_event(row["ts"], "TP", "aboveBar" if is_long else "belowBar", "#e6b84a", "circle")
                    elif "trailing stop" in reason and ("tightened" in reason or "moved" in reason):
                        current_stop = float(row["stop"] or 0)
                        if current_stop > 0 and abs(current_stop - last_trail_stop) > max(abs(last_trail_stop) * 1e-8, 1e-12):
                            trail_events.append(row["ts"])
                            last_trail_stop = current_stop
                    elif "moved to fee-adjusted breakeven" in reason or "moved to breakeven" in reason:
                        add_event(row["ts"], "BE", "aboveBar" if is_long else "belowBar", "#65b9ff", "circle")
                # Keep the latest eight genuine trail adjustments so markers stay readable.
                for ts in trail_events[-8:]:
                    add_event(ts, "T", "aboveBar" if is_long else "belowBar", "#f5bd4f", "square")
        elif "trades" in tables:
            trade = con.execute(
                "SELECT id,symbol,entry_ts,exit_ts,entry,exit,direction,reason "
                "FROM trades WHERE symbol=? ORDER BY id DESC LIMIT 1", (symbol,)
            ).fetchone()
            if trade:
                trade = dict(trade)
                direction = str(trade.get("direction") or "LONG").upper()
                is_long = direction == "LONG"
                add_event(trade.get("entry_ts"), "B" if is_long else "S",
                          "belowBar" if is_long else "aboveBar",
                          "#00d68f" if is_long else "#ff5d73",
                          "arrowUp" if is_long else "arrowDown")
                if "decisions" in tables and trade.get("entry_ts"):
                    rows = con.execute(
                        "SELECT ts,reason FROM decisions WHERE symbol=? AND ts>=? AND ts<=? ORDER BY ts ASC",
                        (symbol, trade["entry_ts"], trade.get("exit_ts") or "9999")
                    ).fetchall()
                    for row in rows:
                        reason = str(row["reason"] or "").lower()
                        if "tp reached" in reason:
                            add_event(row["ts"], "TP", "aboveBar" if is_long else "belowBar", "#e6b84a", "circle")
                        elif "trailing stop" in reason and ("tightened" in reason or "moved" in reason):
                            add_event(row["ts"], "T", "aboveBar" if is_long else "belowBar", "#f5bd4f", "square")
                        elif "moved to fee-adjusted breakeven" in reason or "moved to breakeven" in reason:
                            add_event(row["ts"], "BE", "aboveBar" if is_long else "belowBar", "#65b9ff", "circle")
                exit_reason = str(trade.get("reason") or "").upper()
                if "TRAIL" in exit_reason:
                    exit_label, exit_color = "TRAIL", "#f5bd4f"
                elif "LIQ" in exit_reason:
                    exit_label, exit_color = "LIQ", "#ff9f43"
                elif "STOP" in exit_reason or "LOSS" in exit_reason or "SL" in exit_reason:
                    exit_label, exit_color = "SL", "#ff5d73"
                else:
                    exit_label, exit_color = "EXIT", "#9aaec4"
                add_event(trade.get("exit_ts"), exit_label,
                          "aboveBar" if is_long else "belowBar", exit_color, "arrowDown" if is_long else "arrowUp")
    except Exception:
        # Chart annotations are optional; a marker failure must never break market prices.
        return []
    return sorted(markers, key=lambda x: int(x.get("time") or 0))


def _chart_hull_alpha(candles, cfg):
    """Use the scanner's closed-bar lines and chart labels before trimming history."""
    if len(candles) < 2:
        return
    signals = hull_alpha_strategy.indicator_signals(
        pd.DataFrame(candles), hma_length=cfg["hull_hma_length"],
        hma_multiplier=cfg["hull_hma_multiplier"], alpha_period=cfg["hull_alpha_period"],
        alpha_multiplier=cfg["hull_alpha_multiplier"],
    )
    signals["alpha_lag"] = signals["alpha_trend"].shift(2)
    last_label = None
    for bar, row in zip(candles, signals.itertuples(index=False)):
        if math.isfinite(row.hull) and math.isfinite(row.hull_lag):
            bar.update(hull=row.hull, hull_lag=row.hull_lag,
                       hull_direction="UP" if row.hull_up else "DOWN" if row.hull_down else "FLAT")
        # A zero during AlphaTrend initialization is not a tradable price.
        if row.alpha_trend > 0 and math.isfinite(row.alpha_trend):
            bar["alpha_trend"] = row.alpha_trend
            if row.alpha_lag > 0 and math.isfinite(row.alpha_lag):
                bar["alpha_lag"] = row.alpha_lag
        signal = "BUY" if row.alpha_buy_label else "SELL" if row.alpha_sell_label else None
        last_label = signal or last_label
        bar.update(alpha_signal=signal, alpha_last_label=last_label)


@app.route("/api/market")
def market():
    """Historical bootstrap for the selected chart. Live updates are WebSocket-only."""
    symbol = request.args.get("symbol", "BTCUSDT").upper()
    interval = request.args.get("interval", "15m")
    if interval not in ("5m", "15m", "1h", "4h", "1d"):
        return jsonify(error="Invalid interval"), 400
    try:
        refresh_assets()
        if symbol not in ALLOWED_SYMBOLS:
            return jsonify(error="Invalid Bybit USDT perpetual symbol"), 400
        api_interval = {"5m": "5", "15m": "15", "1h": "60", "4h": "240", "1d": "D"}[interval]
        ms = {"5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000, "1d": 86400000}[interval]
        fetched_ms = int(time.time() * 1000)
        cache_key = (symbol, interval)
        now_mono = time.monotonic()
        with _market_kline_cache_lock:
            cached = _market_kline_cache.get(cache_key)
        cache_age = (now_mono - cached["stored_at"]) if cached else None
        rows = None
        data_source = "BYBIT_REST_HISTORY"
        # Avoid repeat Kline REST calls when a trader flips back to a recently viewed chart.
        if (cached and cache_age is not None and cache_age < 60
                and cached.get("fetched_ms", 0) // ms == fetched_ms // ms):
            rows = cached["rows"]
            data_source = "BYBIT_REST_HISTORY_CACHE"
        else:
            try:
                r = requests.get(
                    BYBIT_BASE_URL + "/v5/market/kline",
                    params={"category": "linear", "symbol": symbol, "interval": api_interval, "limit": 300},
                    timeout=12,
                )
                r.raise_for_status()
                payload = r.json()
                if payload.get("retCode") != 0:
                    raise RuntimeError(str(payload.get("retMsg") or "Bybit Kline API error"))
                rows = list(reversed(payload.get("result", {}).get("list", [])))
                with _market_kline_cache_lock:
                    _market_kline_cache[cache_key] = {"stored_at": now_mono, "rows": rows, "fetched_ms": fetched_ms}
            except Exception:
                if cached and cached.get("rows"):
                    rows = cached["rows"]
                    data_source = "BYBIT_REST_STALE_CACHE"
                    app.logger.warning("Using cached historical candles for %s %s after REST error", symbol, interval)
                else:
                    raise

        # A stale cached forming candle must never become a confirmed flip.
        now_ms = fetched_ms if data_source == "BYBIT_REST_HISTORY" else cached["fetched_ms"]
        candles = []
        live_candle = None
        for x in rows or []:
            start_ms = int(x[0]); end_ms = start_ms + ms
            candle = {"time": start_ms // 1000, "open": float(x[1]), "high": float(x[2]),
                      "low": float(x[3]), "close": float(x[4]), "volume": float(x[5]),
                      "is_closed": end_ms <= now_ms}
            if start_ms <= now_ms < end_ms:
                live_candle = candle
            elif end_ms <= now_ms:
                candles.append(candle)
        # Same warm-up as the scanners, while keeping the chart's 100-bar view.
        cfg = strategy_forward.load_config()
        _chart_hull_alpha(candles, cfg)
        hull_settings = {k: v for k, v in cfg.items() if k.startswith(("hull_hma_", "hull_alpha_"))}
        st_settings = {k: v for k, v in cfg.items() if k.startswith("st_")}
        st = shared_indicators.configured_supertrend(
            {k: [c[k] for c in candles] for k in ("open", "high", "low", "close")}, st_settings
        )
        for candle, value in zip(candles, st):
            candle["supertrend"] = value
        if live_candle is not None:
            candles.append(live_candle)
        candles = candles[-100:]
        closed_candles_count = sum(1 for c in candles if c["is_closed"])
        trade_markers = []
        marker_con = None
        try:
            marker_con = dbconn()
            trade_markers = market_trade_markers(marker_con, symbol)
        except Exception:
            trade_markers = []
        finally:
            if marker_con is not None:
                marker_con.close()

        # REST bootstrap deliberately does not fetch /market/tickers. The shared
        # browser WebSocket supplies Last Price, Mark Price and forming-candle updates.
        cached_last = _ticker_cache.get(symbol) if (time.time() - _ticker_cache_at) <= 30 else None
        cached_mark = _ticker_mark_cache.get(symbol) if (time.time() - _ticker_cache_at) <= 30 else None
        return jsonify(
            symbol=symbol, category="linear", market_type="USDT_PERPETUAL", interval=interval,
            candles=candles, closed_candles_count=closed_candles_count, st_settings=st_settings,
            hull_settings=hull_settings,
            live_candle_available=live_candle is not None,
            live_candle_time=live_candle["time"] if live_candle else None,
            trade_markers=trade_markers,
            price=cached_last or (candles[-1]["close"] if candles else None),
            last_price=cached_last, mark_price=cached_mark,
            candle_price=candles[-1]["close"] if candles else None,
            price_source="BYBIT_WS_PENDING" if not cached_last else "BYBIT_LINEAR_LAST_PRICE_CACHE",
            mark_price_source="BYBIT_LINEAR_MARK_PRICE_CACHE" if cached_mark else None,
            history_source=data_source,
            history_cache_age_sec=round(cache_age, 1) if cache_age is not None else None,
            price_updated_at=int(time.time() * 1000),
        )
    except Exception as e:
        app.logger.exception("Market history bootstrap failed for %s %s", symbol, interval)
        return jsonify(error=str(e)), 502


@app.route("/api/markets", methods=["POST"])
def save_markets():
    refresh_assets()
    if bot_status() and not PAUSE_FILE.exists():
        return jsonify(ok=False, error="Pirmiausia paspausk PAUZĖ. Aktyviai prekiaujant porų keisti negalima."), 409
    data = request.get_json(silent=True) or {}
    chosen = [s for s in data.get("symbols", []) if s in ALLOWED_SYMBOLS]
    scan_mode = str(data.get("scan_mode", "ALL") or "ALL").upper()
    if scan_mode not in {"ALL", "SELECTED"}:
        return jsonify(ok=False, error="Scan režimas turi būti ALL arba SELECTED."), 400
    if scan_mode == "SELECTED" and not chosen:
        return jsonify(ok=False, error="Pasirink bent vieną valiutą arba įjunk visas rinkas."), 400
    CONFIG_FILE.write_text(json.dumps({"symbols": chosen, "scan_mode": scan_mode}, indent=2), encoding="utf-8")
    requires_restart = bool(bot_status() and PAUSE_FILE.exists())
    return jsonify(ok=True, symbols=(sorted(ALLOWED_SYMBOLS) if scan_mode == "ALL" else chosen), scan_mode=scan_mode, requires_restart=requires_restart)

@app.route("/api/settings", methods=["POST"])
def save_settings():
    if bot_status() and not PAUSE_FILE.exists():
        return jsonify(ok=False, error="Pirmiausia paspausk PAUZĖ. Nustatymus galima keisti tik pristabdžius naujus įėjimus."), 409
    data = request.get_json(silent=True) or {}
    con = None
    settings_tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    try:
        cumulative_capital = float(data.get("starting_capital", 200))
        margin_pct = float(data.get("margin_pct", data.get("trade_margin_pct", data.get("position_notional_pct", 5))))
        max_open_positions = int(data.get("max_open_positions", 8))
        cfg = {
            "starting_capital": cumulative_capital,
            "margin_pct": margin_pct,
            "leverage": float(data.get("leverage", 10)),
            "max_open_positions": max_open_positions,
        }
        if not (50 <= cfg["starting_capital"] <= 100000):
            raise ValueError("Bendras įneštas kapitalas turi būti 50–100000 USDT.")
        if not (0.5 <= cfg["margin_pct"] <= 100):
            raise ValueError("MARGIN turi būti 0,5–100 % dabartinio virtualaus Equity.")
        if not (1 <= cfg["leverage"] <= 10):
            raise ValueError("Svertas turi būti nuo 1× iki 10×.")
        if not (1 <= cfg["max_open_positions"] <= 50):
            raise ValueError("Maksimalus atvirų pozicijų skaičius turi būti 1–50.")

        deposit_added = 0.0
        total_contributed = cfg["starting_capital"]
        portfolio_cash = None
        if DB_PATH.exists():
            con = dbconn()
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "state" in tables:
                ensure_shared_portfolio(con)
                tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "portfolio" in tables and con.execute("SELECT 1 FROM portfolio WHERE id=1").fetchone():
                ensure_capital_transactions(con)
                con.execute("BEGIN IMMEDIATE")
                existing = con.execute(
                    "SELECT cash,starting_capital FROM portfolio WHERE id=1"
                ).fetchone()
                previous_contributed = float(existing["starting_capital"] or 0.0)
                deposit_added = cfg["starting_capital"] - previous_contributed
                # This field is cumulative deposits, not a destructive wallet reset.
                # Increases are credited to free cash even while positions remain open.
                # Withdrawals are intentionally rejected here to avoid accidental margin depletion.
                if deposit_added < -1e-8:
                    raise ValueError(
                        f"Bendras įneštas kapitalas jau yra {previous_contributed:.2f} USDT. "
                        "Šis laukas skirtas papildomiems įnašams; sumažinimas / išėmimas per jį negalimas."
                    )
                if deposit_added > 1e-8:
                    new_cash = float(existing["cash"] or 0.0) + deposit_added
                    con.execute(
                        "UPDATE portfolio SET cash=?,starting_capital=? WHERE id=1",
                        (new_cash, cfg["starting_capital"])
                    )
                    con.execute(
                        "INSERT INTO capital_transactions(ts,kind,amount,balance_after,note) VALUES(?,?,?,?,?)",
                        (datetime.now(timezone.utc).isoformat(), "DEPOSIT", deposit_added,
                         cfg["starting_capital"], "Additional PAPER deposit from Dashboard settings.")
                    )
                else:
                    new_cash = float(existing["cash"] or 0.0)
                    # Keep persisted total contribution synchronized without changing cash.
                    con.execute(
                        "UPDATE portfolio SET starting_capital=? WHERE id=1",
                        (cfg["starting_capital"],)
                    )
                portfolio_cash = new_cash
                con.commit()
            if con:
                con.close()
                con = None

        # Atomic config persistence. This is applied to the next bot process start;
        # existing positions and accumulated P/L are not touched.
        settings_tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        os.replace(settings_tmp, SETTINGS_FILE)
        requires_restart = bool(bot_status() and PAUSE_FILE.exists())
        return jsonify(
            ok=True, settings=cfg, requires_restart=requires_restart,
            deposit_added=round(max(0.0, deposit_added), 8),
            total_contributed=round(total_contributed, 8),
            free_cash=round(portfolio_cash, 8) if portfolio_cash is not None else None,
            message=(
                f"Papildomas įnašas +{deposit_added:.2f} USDT įskaitytas. "
                f"Iš viso įnešta {total_contributed:.2f} USDT; esamos pozicijos ir sukauptas P/L išsaugoti."
                if deposit_added > 1e-8 else
                f"Nustatymai išsaugoti. Bendras įneštas kapitalas {total_contributed:.2f} USDT; papildomas įnašas nebuvo atliktas."
            )
        )
    except Exception as e:
        if con is not None:
            try: con.rollback()
            except Exception: pass
        try:
            if settings_tmp.exists(): settings_tmp.unlink()
        except Exception:
            pass
        return jsonify(ok=False, error=str(e)), 400
    finally:
        if con is not None:
            con.close()


@app.route("/api/ai-settings", methods=["POST"])
def save_ai_settings():
    if bot_status() and not PAUSE_FILE.exists():
        return jsonify(ok=False, error="Pirmiausia paspausk PAUZĖ. AI nustatymus galima keisti tik pristabdžius naujus įėjimus."), 409
    data = request.get_json(silent=True) or {}
    try:
        mode = str(data.get("mode", "HYBRID")).upper()
        if mode not in ("LOCAL", "HYBRID", "AI"): raise ValueError("Režimas turi būti LOCAL, HYBRID arba AI.")
        cfg = {
            "mode": mode,
            "enabled": bool(data.get("enabled", True)),
            "daily_budget_usd": float(data.get("daily_budget_usd", 3.00)),
            "lifetime_budget_usd": float(data.get("lifetime_budget_usd", 4.50)),
            "max_output_tokens": int(data.get("max_output_tokens", 650)),
            "max_calls_per_hour": int(data.get("max_calls_per_hour", 30)),
            "manage_open_positions": bool(data.get("manage_open_positions", True)),
        }
        if not (0 <= cfg["daily_budget_usd"] <= 3): raise ValueError("Dienos biudžetas turi būti 0–3 USD.")
        if not (0 <= cfg["lifetime_budget_usd"] <= 5): raise ValueError("Viso laikotarpio biudžetas turi būti 0–5 USD.")
        if cfg["daily_budget_usd"] > cfg["lifetime_budget_usd"]: raise ValueError("Dienos biudžetas negali viršyti bendro biudžeto.")
        if not (150 <= cfg["max_output_tokens"] <= 2000): raise ValueError("Atsakymo limitas turi būti 150–2000 tokenų.")
        if not (1 <= cfg["max_calls_per_hour"] <= 600): raise ValueError("Užklausų limitas turi būti 1–600 per valandą.")
        AI_SETTINGS_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        return jsonify(ok=True, ai_settings=cfg, requires_restart=bool(bot_status() and PAUSE_FILE.exists()))
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 400

@app.route("/api/position/edit", methods=["POST"])
def edit_position():
    con = None
    try:
        data = request.get_json(silent=True) or {}
        symbol = str(data.get("symbol", "")).upper()
        lev = float(data.get("leverage"))
        if symbol not in ALLOWED_SYMBOLS:
            raise ValueError("Neteisinga prekybos pora.")
        if not (1 <= lev <= 10):
            raise ValueError("Svertas turi būti 1×–10×.")
        con = dbconn()
        ensure_shared_portfolio(con)
        con.execute("BEGIN IMMEDIATE")
        p = con.execute("SELECT cash,starting_capital FROM portfolio WHERE id=1").fetchone()
        pos = con.execute("SELECT qty,entry,margin,leverage FROM state WHERE symbol=?", (symbol,)).fetchone()
        if not p or not pos or float(pos["qty"] or 0) <= 0:
            raise ValueError("Aktyvus sandoris nerastas.")
        # Keep the existing position quantity and notional unchanged; only the
        # required initial margin changes when leverage is edited.
        qty = float(pos["qty"] or 0)
        entry = float(pos["entry"] or 0)
        notional = qty * entry
        new_margin = notional / lev
        if new_margin < 5:
            raise ValueError("Pagal šios pozicijos nominalą pasirinktas MARGIN būtų mažesnis nei 5 USDT.")
        old_margin = float(pos["margin"] or 0)
        wallet_after = float(p["cash"]) + old_margin - new_margin
        if wallet_after < -1e-8:
            raise ValueError(f"Nepakanka laisvo MARGIN. Trūksta {abs(wallet_after):.2f} USDT.")
        con.execute("UPDATE portfolio SET cash=? WHERE id=1", (max(0, wallet_after),))
        con.execute("UPDATE state SET margin=?,leverage=? WHERE symbol=?", (new_margin, lev, symbol))
        # The liquidation snapshot depends on leverage/margin; force a fresh Bybit check.
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "position_risk" in tables:
            con.execute("DELETE FROM position_risk WHERE symbol=?", (symbol,))
        con.commit()
        return jsonify(ok=True, symbol=symbol, margin=new_margin, leverage=lev,
                       notional=notional, quantity=qty,
                       message="Svertas pakeistas; pozicijos nominalas ir kiekis nepakito, pasikeitė tik MARGIN.")
    except Exception as ex:
        if con:
            con.rollback()
        return jsonify(ok=False, error=str(ex)), 400
    finally:
        if con:
            con.close()

@app.route("/api/position/close", methods=["POST"])
def request_position_close():
    con = None
    try:
        data = request.get_json(silent=True) or {}
        symbol = str(data.get("symbol", "")).upper()
        if symbol not in ALLOWED_SYMBOLS:
            raise ValueError("Neteisinga prekybos pora.")
        if not bot_status():
            return jsonify(ok=False, error="Pirmiausia paleisk PAPER botą, kad jis galėtų saugiai įvykdyti uždarymą."), 409
        con = dbconn()
        ensure_shared_portfolio(con)
        con.execute("""CREATE TABLE IF NOT EXISTS manual_close_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            symbol TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            result TEXT
        )""")
        pos = con.execute("SELECT qty FROM state WHERE symbol=?", (symbol,)).fetchone()
        if not pos or float(pos["qty"] or 0) <= 0:
            raise ValueError("Aktyvi PAPER pozicija nerasta.")
        pending = con.execute(
            "SELECT id FROM manual_close_requests WHERE symbol=? AND status='PENDING' ORDER BY id LIMIT 1",
            (symbol,)
        ).fetchone()
        if pending:
            return jsonify(ok=True, queued=True, request_id=pending["id"], message="Uždarymo prašymas jau laukia."), 200
        cur = con.execute(
            "INSERT INTO manual_close_requests(created_at,symbol,status,result) VALUES(?,?, 'PENDING', NULL)",
            (datetime.now(timezone.utc).isoformat(), symbol)
        )
        con.commit()
        log(f"Manual PAPER close queued: {symbol} (request #{cur.lastrowid}).")
        return jsonify(ok=True, queued=True, request_id=cur.lastrowid,
                       message=f"{symbol}: PAPER uždarymo prašymas įtrauktas. Botas uždarys per artimiausią skenavimo ciklą."), 202
    except Exception as ex:
        if con:
            con.rollback()
        return jsonify(ok=False, error=str(ex)), 400
    finally:
        if con:
            con.close()

def _spawn_paper_engine():
    global bot_proc
    env = os.environ.copy()
    env["TRADING_PAUSE_FILE"] = str(PAUSE_FILE)
    env["DB_PATH"] = str(DB_PATH)
    env["SYMBOLS"] = ",".join(get_selected_symbols())
    # Full-universe is the default: an old .env cap must not silently truncate it.
    env["UNIVERSE_MAX_SYMBOLS"] = "0"
    env["TOP_LIQUID_SYMBOLS"] = "20"  # legacy compatibility only; full scan is the default
    try:
        env["ANALYSIS_WORKERS"] = str(max(2, min(8, int(os.getenv("ANALYSIS_WORKERS", "4")))))
    except (TypeError, ValueError):
        env["ANALYSIS_WORKERS"] = "4"
    env.setdefault("SCAN_BATCH_SIZE", "20")
    cfg = get_paper_settings()
    env["START_BALANCE"] = str(cfg["starting_capital"])
    env.pop("POSITION_NOTIONAL_PCT", None)
    env.pop("TRADE_MARGIN_PCT", None)
    env["POSITION_MARGIN_PCT"] = str(cfg["margin_pct"])
    env["MAX_OPEN_POSITIONS"] = str(cfg["max_open_positions"])
    env["LEVERAGE"] = str(cfg["leverage"])
    ai_cfg = get_ai_settings()
    env["AI_ENABLED"] = "1" if ai_cfg["enabled"] else "0"
    env["MAX_DAILY_API_SPEND_USD"] = str(ai_cfg["daily_budget_usd"])
    env["MAX_API_SPEND_USD"] = str(ai_cfg["lifetime_budget_usd"])
    env["MAX_OUTPUT_TOKENS"] = str(ai_cfg["max_output_tokens"])
    env["MAX_API_CALLS_PER_HOUR"] = str(ai_cfg["max_calls_per_hour"])
    env["AI_MANAGE_OPEN_POSITIONS"] = "1" if ai_cfg["manage_open_positions"] else "0"
    bot_proc = subprocess.Popen([sys.executable,"-u",str(BOT_FILE)], cwd=ROOT, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    threading.Thread(target=read_bot_output,args=(bot_proc,),daemon=True).start()
    return bot_proc

def _start_paper_engine_on_dashboard_boot():
    with app.app_context():
        if PAUSE_FILE.exists():
            _spawn_paper_engine()
            log("Dashboard startup: PAPER engine started with new entries paused; open positions remain managed.")
        else:
            start()

@app.route("/api/start", methods=["POST"])
def start():
    global bot_proc
    with bot_lock:
        if bot_status() and not PAUSE_FILE.exists():
            return jsonify(ok=True,running=True,trading_paused=False,engine_state="RUNNING",
                           message="Botas jau veikia.")
        was_paused = bool(bot_status() and PAUSE_FILE.exists())
        if was_paused:
            # Recreate the PAPER engine from persisted settings. Existing state/positions remain in SQLite.
            # Briefly, no local SL/TP checks run during this process restart; no live orders are involved.
            log("Dashboard: restarting paused PAPER engine to apply saved settings; DB positions are preserved.")
            old_proc = bot_proc
            try:
                old_proc.terminate()
                old_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                old_proc.kill()
                old_proc.wait(timeout=3)
            except Exception as stop_error:
                log(f"WARNING: previous PAPER engine stop issue: {stop_error}")
            bot_proc = None
        try:
            PAUSE_FILE.unlink()
        except FileNotFoundError:
            pass
        try:
            proc = _spawn_paper_engine()
            log("Dashboard: PAPER engine started with current settings; existing positions restored from DB.")
            return jsonify(ok=True,running=True,trading_paused=False,engine_state="RUNNING",
                           restarted=was_paused, message="PAPER botas paleistas su išsaugotais nustatymais.")
        except Exception as e:
            log(f"ERROR starting PAPER engine: {e}")
            return jsonify(ok=False,error=str(e),running=False,engine_state="STOPPED"),500

@app.route("/api/stop", methods=["POST"])
def stop():
    with bot_lock:
        if bot_status():
            PAUSE_FILE.write_text("paused by dashboard; new entries disabled\n", encoding="utf-8")
            log("Dashboard: PAUSED; new entries blocked, open-position SL/TP and liquidation management continue.")
            return jsonify(ok=True,running=True,trading_paused=True,engine_state="PAUSED")
        try:
            PAUSE_FILE.unlink()
        except FileNotFoundError:
            pass
    return jsonify(ok=True,running=False,trading_paused=False,engine_state="STOPPED")

PAGE = r"""
<!doctype html><html lang="lt"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Crypto Trading Bot • PAPER</title>
<script src="https://unpkg.com/lightweight-charts@4.2.2/dist/lightweight-charts.standalone.production.js"></script>
<style>
/* V5.8.86: TradingView-style market time axis on the main chart; no separate time footer. */
:root{--bg:#080e18;--panel:#101a29;--panel2:#142236;--line:#25364d;--text:#eaf1fa;--muted:#8da2bd;--blue:#398bff;--green:#00d68f;--red:#ff5d73;--amber:#f5bd4f}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 60% -20%,#172b48 0,#080e18 55%);color:var(--text);font:14px Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
button{border:1px solid var(--line);border-radius:10px;padding:10px 15px;background:#17263a;color:var(--text);font-weight:650;cursor:pointer}button:hover{filter:brightness(1.18)}button.primary{background:linear-gradient(135deg,#1674ee,#315bdb);border-color:#397fff}button.stop{background:#632337;border-color:#a63852}.status.paused{color:#ffd36b;background:#493718;border-color:#98731a}.shell{display:grid;grid-template-columns:220px 1fr;min-height:100vh}.side{background:#0b1422;border-right:1px solid var(--line);padding:24px 16px;display:flex;flex-direction:column}.brand{font-size:19px;font-weight:800;letter-spacing:-.5px;margin:0 0 8px}.subbrand{color:var(--muted);font-size:12px;margin-bottom:26px}.badge{display:inline-flex;align-items:center;gap:8px;color:var(--green);background:#063b2d;border:1px solid #087c5b;padding:9px 12px;border-radius:20px;font-size:11px;font-weight:800;letter-spacing:.7px;margin-bottom:24px}.nav{color:#c4d2e3;padding:11px;border-radius:9px;margin:3px 0;cursor:pointer}.nav.active{background:#173b67;color:#fff;border-left:3px solid #39a5ff}.side-controls{display:flex;flex-direction:column;gap:8px;margin-top:auto;padding-top:18px}.side-controls .status{display:block;text-align:center;padding:8px 7px}.side-controls button{width:100%;padding:10px 8px;font-size:12px}.sidefoot{margin-top:12px;color:var(--muted);font-size:12px;line-height:1.8}.main{padding:8px 16px 14px;min-width:0}.top{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:18px}.title{font-size:25px;font-weight:800;letter-spacing:-.8px}.subtitle{color:var(--muted);margin-top:4px}.actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.status{color:var(--green);font-weight:750;padding:9px 12px;border-radius:20px;background:#063b2d;border:1px solid #087c5b}.status.off{color:var(--red);background:#3c1722;border-color:#7b293c}.grid6{display:grid;grid-template-columns:repeat(9,minmax(0,1fr));gap:9px;margin-bottom:16px;align-items:stretch}.card{background:linear-gradient(145deg,rgba(20,34,54,.96),rgba(13,22,36,.98));border:1px solid var(--line);border-radius:15px;box-shadow:0 12px 30px #0002;min-width:0}.metric{padding:9px 10px}.metric .label{font-size:10px;color:var(--muted);margin-bottom:6px}.metric .value{font-size:18px;font-weight:800;letter-spacing:-.6px;white-space:nowrap}.green{color:var(--green)}.red{color:var(--red)}.blue{color:#66adff}.muted{color:var(--muted)}.layout{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(390px,1fr);gap:14px}.chartcard{padding:14px}.cardhead{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}.cardtitle{font-weight:750;font-size:15px}.position-count{display:inline-flex;align-items:center;margin-left:7px;padding:3px 8px;border:1px solid #31506f;border-radius:7px;background:#142b43;color:#9fc9f4;font-size:12px;font-weight:850;font-variant-numeric:tabular-nums;letter-spacing:.2px}.tabs{display:flex;gap:5px}.tabs button{padding:7px 11px;font-size:12px}.tabs button.selected{background:#176ee7;border-color:#398bff}.chartinfo{color:var(--muted);font-size:12px;margin:6px 0 8px}.chart-range-info{font-size:10px;margin:2px 0 6px;min-height:14px;opacity:.85}.chart{height:270px;width:100%}.rightcol{display:grid;grid-template-rows:auto auto;gap:14px}.empty{height:115px;display:grid;place-items:center;color:var(--muted);text-align:center}.capitalchart{height:145px}.equity-ranges{display:flex;gap:4px;flex-wrap:wrap}.equity-ranges button{padding:5px 8px;font-size:10px;border-radius:6px;background:#132238;color:#9eb3cb}.equity-ranges button.active{background:#176ee7;border-color:#398bff;color:#fff}.tablecard{margin-top:10px;padding:11px}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap}th{text-align:left;color:var(--muted);font-size:11px;font-weight:700;padding:11px 9px;border-bottom:1px solid var(--line)}td{padding:11px 9px;border-bottom:1px solid #1e2d40;font-size:12px;white-space:normal;vertical-align:top} td.reason{min-width:320px;max-width:560px;line-height:1.5;overflow-wrap:anywhere}tr:last-child td{border-bottom:0}.pill{display:inline-block;padding:4px 8px;border-radius:6px;font-weight:800;font-size:10px}.pill.HOLD{background:#493718;color:#ffd36b}.pill.UPDATE{background:#173c60;color:#8dc8ff;border:1px solid #3177aa}.pill.BUY{background:#064c38;color:#5df0b8}.pill.SELL{background:#51202d;color:#ff8796}.source-pill{display:inline-block;padding:4px 8px;border-radius:6px;font-size:10px;font-weight:850;letter-spacing:.35px}.source-pill.local{background:#073e2d;color:#5df0b8;border:1px solid #087c5b}.source-pill.position{background:#173c60;color:#8dc8ff;border:1px solid #3177aa}.source-pill.ai{background:#4b3b0d;color:#ffdc70;border:1px solid #98731a}.bottom{display:grid;grid-template-columns:1fr 280px;gap:14px}.logbox{height:115px;overflow:auto;background:#080e18;border:1px solid var(--line);border-radius:10px;padding:10px;font:11px/1.6 ui-monospace,monospace;color:#9eb3cb}.logline.error{color:#ff8291}.footnote{color:#627994;font-size:11px;margin-top:8px}.page{display:none}.page.active{display:block}.compact-table td{padding:8px 8px;font-size:11px}.reason-cell{white-space:normal;min-width:420px;max-width:760px;line-height:1.65;overflow-wrap:anywhere}.analysis-head{margin-bottom:12px}.analysis-note{color:var(--muted);font-size:12px;margin-top:4px}.market-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}.market-option{display:flex;align-items:center;gap:12px;padding:13px;border:1px solid var(--line);border-radius:11px;background:#0d1929}.market-option input{width:18px;height:18px;accent-color:var(--blue)}.market-option input.ai-input{display:block;width:100%;height:auto;min-width:0;box-sizing:border-box;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text);font-size:14px}.market-option strong{display:block}.market-option small{color:var(--muted)}.market-option .ticker{margin-left:auto;color:#8fbfff;font-weight:800}

.monitor-head{margin-bottom:10px}.monitor-live-badge{display:inline-flex;align-items:center;padding:7px 10px;border-radius:20px;border:1px solid #31506f;background:#142b43;color:#9fc9f4;font-size:10px;font-weight:850;letter-spacing:.4px}.monitor-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:9px;margin:10px 0}.monitor-kpis .metric{min-height:84px}.metric-footnote{font-size:10px;color:var(--muted);margin-top:5px}.monitor-meta{font-size:11px;color:var(--muted)}.monitor-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:10px}.monitor-grid>.card{min-width:0}.monitor-chart{width:100%;height:190px;display:block}.monitor-range{display:flex;gap:4px;flex-wrap:wrap}.monitor-range button{padding:5px 8px;font-size:10px}.monitor-range button.active{background:#176ee7;border-color:#398bff}.monitor-legend{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);font-size:10px;margin-top:3px}.legend-bot{color:#65b5ff}.legend-dashboard{color:#f5bd4f}.legend-host,.legend-total{color:#00d68f}.monitor-lower{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.monitor-fit{display:flex;flex-direction:column;gap:6px;padding:13px;margin:10px 0;border:1px solid var(--line);border-radius:11px;background:#0b1727}.monitor-fit b{font-size:15px;color:#ffd36b}.monitor-fit.good b{color:#00d68f}.monitor-fit.bad b{color:#ff8796}.monitor-fit span{color:var(--muted);font-size:12px;line-height:1.5}.monitor-stat-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}.monitor-stat-grid>div{padding:9px;border-radius:9px;background:#0d1929;border:1px solid #1e2d40;min-width:0}.monitor-stat-grid small{display:block;color:var(--muted);font-size:10px}.monitor-stat-grid b{display:block;margin-top:4px;font-size:15px;overflow-wrap:anywhere}.monitor-process-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 12px;margin-top:10px}.monitor-process-list>div{display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid #1e2d40;font-size:11px}.monitor-process-list span{color:var(--muted)}.monitor-process-list b{text-align:right;font-variant-numeric:tabular-nums}.monitor-table-wrap{max-height:360px}.monitor-table-wrap table{min-width:760px}.monitor-table-wrap td{font-variant-numeric:tabular-nums}

@media(max-width:1150px){.grid6{grid-template-columns:repeat(4,1fr)}.layout{grid-template-columns:1fr}.rightcol{grid-template-columns:1fr 1fr;grid-template-rows:auto}.bottom{grid-template-columns:1fr}}@media(max-width:760px){.shell{grid-template-columns:1fr}.side{display:none}.main{padding:14px}.top{align-items:flex-start;flex-direction:column}.grid6{grid-template-columns:repeat(2,1fr)}.rightcol{grid-template-columns:1fr}.title{font-size:21px}}

#positions td{white-space:nowrap}.click-row{cursor:pointer}.click-row:hover{background:#1b304a}
.click-hint{font-size:11px;color:var(--muted);margin-left:8px}
#positions-card .tablewrap{overflow-x:auto}
#positions-card table{width:100%;border-collapse:collapse;min-width:690px}
#positions-card th{font-size:9px;letter-spacing:.04em;text-transform:uppercase;padding:7px 7px;color:#91a5bd;white-space:nowrap}
#positions-card td{font-size:10px;padding:8px 7px;border-top:1px solid rgba(135,160,190,.12);white-space:nowrap}
#positions-card .cardhead{padding-bottom:7px}
#positions-card .liq-cell{min-width:118px;line-height:1.45;font-size:11px}.liq-cell small{display:block;color:#91a2b9}.liq-safe{color:#00d68f;font-weight:700}.liq-watch{color:#f5bd4f;font-weight:700}.liq-high{color:#ff994d;font-weight:700}.liq-critical,.liq-danger{color:#ff5d73;font-weight:750}.liq-unknown{color:#91a2b9;font-weight:650}.lev-badge{display:inline-block;padding:2px 6px;border-radius:4px;background:#203d5d;color:#9bcaff;font-weight:800;font-size:10px}
#positions-card .green,#positions-card .red{font-weight:800}
#positions-card .click-row:hover{background:#1b304a}
@media(max-width:760px){ #positions-card .click-hint{display:none}}
.chart-legend{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:var(--muted);margin:5px 0 0}
.chart-legend b{font-weight:750}
.chart-wrap{position:relative;min-width:0}
/* V5.8.80: unified chart block – remove title row and keep controls in one compact toolbar. */
.market-cardhead{justify-content:flex-start;gap:10px;margin-bottom:8px;min-height:32px;padding:0 2px}
.market-cardhead .tabs{display:flex;align-items:center;gap:5px;flex-wrap:wrap;min-width:0;margin-right:auto}
#indicatorLegend{position:absolute;top:4px;left:5px;right:72px;display:flex;flex-wrap:wrap;gap:3px;z-index:2;pointer-events:none}
#indicatorLegend span{border-radius:4px;padding:4px 7px;font:600 11px/1.3 system-ui;background:#0a1422d9;pointer-events:none;font-variant-numeric:tabular-nums}
.market-cardhead .panel-grip{margin-left:auto;flex:0 0 auto}
.market-cardhead select{max-width:min(250px,38vw)}
@media(max-width:600px){.market-cardhead{gap:6px}.market-cardhead .tabs{gap:4px}.market-cardhead select{max-width:42vw}}
/* V5.8.79: trader-oriented position panel. Keep all key values visible without covering candles. */
.market-chart-layout{display:grid;grid-template-columns:minmax(218px,232px) minmax(0,1fr);gap:9px;align-items:stretch;flex:1 1 auto;min-width:0;min-height:210px;width:100%}
.market-chart-layout.no-position{grid-template-columns:minmax(0,1fr)}
.market-chart-layout.no-position .chart-position-overlay{display:none}
.market-chart-layout .chart-wrap{min-width:0!important;min-height:210px!important;width:100%;height:100%;overflow:hidden!important;border-radius:9px}
.market-chart-layout .chart{width:100%!important;height:100%!important;min-width:0!important;min-height:210px!important}
.chart-position-overlay{position:static;z-index:auto;width:auto;max-width:none;min-width:0;min-height:0;box-sizing:border-box;display:grid;grid-template-rows:auto auto 1fr auto;align-content:start;align-items:stretch;gap:6px;margin:0;padding:9px;background:linear-gradient(155deg,rgba(13,27,45,.98),rgba(7,15,27,.98));border:1px solid #304762;border-radius:10px;font-size:9px;line-height:1.25;box-shadow:0 6px 18px #0003;pointer-events:none;overflow-y:auto;overflow-x:hidden;scrollbar-width:thin;scrollbar-color:#385473 transparent}
.chart-position-overlay .pos-heading{display:flex;align-items:center;gap:6px;min-width:0;min-height:19px;white-space:nowrap}
.chart-position-overlay .pos-direction{flex:0 0 auto;padding:3px 6px;border-radius:5px;font-size:8px;line-height:1;font-weight:900;letter-spacing:.45px;background:#51202d;color:#ff9aaa;border:1px solid #803447}
.chart-position-overlay .pos-direction.long{background:#063e30;color:#63e8b6;border-color:#087c5b}
.chart-position-overlay .pos-symbol{min-width:0;overflow:hidden;text-overflow:ellipsis;font-size:11px;font-weight:850;color:#edf4fc;letter-spacing:.1px}
.chart-position-overlay .pos-live{margin-left:auto;flex:0 0 auto;color:#65e8b7;font-size:8px;font-weight:850;letter-spacing:.45px}
.chart-position-overlay .pos-performance{display:flex;align-items:center;justify-content:space-between;gap:5px;padding:7px 8px;border-radius:7px;background:rgba(24,43,65,.82);border:1px solid #263d58;min-width:0}
.chart-position-overlay .pos-performance-main{min-width:0}
.chart-position-overlay .pos-caption{font-size:7px;color:#8da5bf;text-transform:uppercase;letter-spacing:.65px;margin-bottom:2px}
.chart-position-overlay .pos-pnl{font-size:13px;line-height:1.2;font-weight:900;white-space:nowrap}
.chart-position-overlay .pos-roi{flex:0 0 auto;font-size:10px;font-weight:850;padding:4px 6px;border-radius:5px;background:#102d2b;color:#62e8b5;white-space:nowrap}
.chart-position-overlay .pos-roi.negative{background:#351d29;color:#ff8998}
.chart-position-overlay .pos-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;align-content:start;min-width:0}
.chart-position-overlay .pos-stat{min-width:0;padding:5px 6px;background:rgba(20,36,55,.72);border:1px solid rgba(54,76,101,.52);border-radius:6px}
.chart-position-overlay .pos-stat .label{display:block;color:#8098b3;font-size:7px;font-weight:800;letter-spacing:.5px;text-transform:uppercase;margin-bottom:3px}
.chart-position-overlay .pos-stat .value{display:block;min-width:0;color:#dce8f6;font-size:9px;font-weight:800;line-height:1.2;overflow-wrap:anywhere}
.chart-position-overlay .pos-stat .value.risk{color:#ff8796}
.chart-position-overlay .pos-stat .value.good{color:#60e5b3}
.chart-position-overlay .pos-footer{padding:5px 6px;border-radius:6px;background:rgba(15,27,43,.9);border:1px solid rgba(54,76,101,.45);color:#9db1c8;font-size:7.5px;line-height:1.3;overflow-wrap:anywhere}
.chart-position-overlay .pos-footer b{font-size:8px}
@media(max-width:900px){.market-chart-layout{grid-template-columns:minmax(195px,210px) minmax(0,1fr);gap:6px}.chart-position-overlay{padding:7px;gap:5px}.chart-position-overlay .pos-stat{padding:4px 5px}.chart-position-overlay .pos-stat .value{font-size:8px}}
@media(max-width:600px){.market-chart-layout{grid-template-columns:minmax(155px,39%) minmax(0,1fr);gap:5px}.chart-position-overlay{padding:5px;gap:4px}.chart-position-overlay .pos-symbol{font-size:9px}.chart-position-overlay .pos-pnl{font-size:11px}.chart-position-overlay .pos-roi{font-size:8px;padding:3px 4px}.chart-position-overlay .pos-stat{padding:4px}.chart-position-overlay .pos-stat .label{font-size:6px}.chart-position-overlay .pos-stat .value{font-size:7.5px}}
@media(max-height:700px){.market-chart-layout{min-height:195px}.market-chart-layout .chart-wrap,.market-chart-layout .chart{min-height:195px!important}.chart-position-overlay{padding:6px;gap:4px}.chart-position-overlay .pos-stat{padding:3px 5px}.chart-position-overlay .pos-performance{padding:5px 7px}.chart-position-overlay .pos-footer{padding:4px 5px}}
/* V5.8.82: left trade details span the complete chart height; controls align only over the plot. */
.chartcard[data-panel="market"]{display:flex;flex-direction:column;min-height:0}
.chartcard[data-panel="market"] .market-chart-layout{display:grid;grid-template-columns:minmax(218px,250px) minmax(0,1fr);gap:10px;align-items:stretch;flex:1 1 auto;height:100%;min-height:260px;min-width:0;width:100%}
.chartcard[data-panel="market"] .market-chart-layout.no-position{grid-template-columns:minmax(0,1fr)}
.chartcard[data-panel="market"] .market-chart-layout.no-position .chart-position-overlay{display:none}
.chart-position-overlay{height:100%;align-self:stretch;min-height:0;overflow-y:auto;overscroll-behavior:contain}
.market-chart-main{display:flex;flex-direction:column;min-width:0;min-height:0;flex:1 1 auto;gap:5px}
.market-chart-main .market-cardhead{display:flex;align-items:center;justify-content:space-between;flex:0 0 auto;min-height:34px;margin:0;padding:0 2px 3px}
.market-chart-main .market-cardhead .tabs{display:flex;align-items:center;gap:5px;flex-wrap:wrap;min-width:0}
.market-chart-main .market-cardhead select{max-width:min(250px,38vw)}
.market-chart-main .chart-wrap{position:relative;flex:1 1 auto;width:100%;height:0;min-height:190px;min-width:0;overflow:hidden;border-radius:9px}
.market-chart-main .chart{width:100%!important;height:100%!important;min-height:190px!important}
.td-chart-cursor-time.is-hovering{color:#d8e8fa;font-weight:800}
.td-chart-cursor-time{min-height:20px;margin:5px 1px 3px;padding:4px 7px;border-top:1px solid rgba(86,112,143,.2);color:#9db4ce;font-size:10px;line-height:1.35;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

.market-chart-main .chart-legend{flex:0 0 auto;margin:0;padding:1px 2px 0;min-height:15px;font-size:10px}
@media(max-width:900px){.chartcard[data-panel="market"] .market-chart-layout{grid-template-columns:minmax(190px,220px) minmax(0,1fr);gap:7px}.chart-position-overlay{padding:7px;gap:5px}.chart-position-overlay .pos-stat{padding:4px 5px}}
@media(max-width:650px){.chartcard[data-panel="market"] .market-chart-layout{grid-template-columns:1fr;grid-template-rows:auto minmax(220px,1fr)}.chart-position-overlay{height:auto;max-height:210px}.market-chart-main .chart-wrap{min-height:220px}.market-chart-main .chart{min-height:220px!important}}

/* V5.8.8 Grafana-like movable and resizable dashboard panels */
.dashboard-grid{
 display:grid;grid-template-columns:repeat(12,minmax(0,1fr));
 grid-auto-rows:minmax(210px,auto);grid-auto-flow:row dense;gap:12px;
 align-items:stretch;margin-bottom:12px;
}
.dash-panel{
 grid-column:span var(--span,4);grid-row:span var(--rows,1);
 min-width:0;min-height:210px;position:relative;overflow:hidden;
}
.dash-panel .cardhead{cursor:default;min-height:42px;gap:8px}
.dash-panel .panel-grip{
 margin-left:auto;flex:0 0 auto;padding:3px 8px;min-width:30px;
 color:var(--muted);background:#17263a;border:1px solid var(--line);
 cursor:grab;touch-action:none;font-size:17px;line-height:1.2;
}
.dash-panel .panel-grip:active{cursor:grabbing}
.dash-panel .resize-grip{
 position:absolute;right:3px;bottom:3px;width:18px;height:18px;
 cursor:nwse-resize;touch-action:none;z-index:8;
 border-right:3px solid #6f91bd;border-bottom:3px solid #6f91bd;
 opacity:.7;
}
.dash-panel .resize-grip:hover{opacity:1}
.dash-panel.dragging{opacity:.55;outline:2px dashed var(--blue)}
.dash-panel.drop-target{outline:2px solid var(--blue)}
.dashboard-grid .chart{height:calc(100% - 85px);min-height:230px}
.dashboard-grid .chart-wrap{min-height:230px}
.dashboard-grid #positions-card .tablewrap{max-height:calc(100% - 110px);overflow:auto;overscroll-behavior:contain}
.dashboard-grid #positions-card table{min-width:1050px}
.dashboard-grid #positions-card thead th{position:sticky;top:0;z-index:3;background:#142236}
.dashboard-grid .compact-table{min-width:370px}
.dashboard-grid [data-panel="ai"] .tablewrap{max-height:calc(100% - 58px);overflow:auto}
.dashboard-grid .capitalchart{height:calc(100% - 55px);min-height:170px}
@media(max-width:900px){.dashboard-grid{grid-template-columns:repeat(6,minmax(0,1fr))}.dash-panel{grid-column:span min(var(--span,3),6)}}
@media(max-width:600px){.dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.dash-panel{grid-column:span 2!important;grid-row:span 1!important}}

/* V5.8.10: resize from left/right sides and bottom edge */
.dash-panel .resize-x-grip{position:absolute;top:48px;bottom:20px;width:10px;cursor:ew-resize;touch-action:none;z-index:9;background:transparent}
.dash-panel .resize-x-grip.right{right:0}.dash-panel .resize-x-grip.left{left:0}
.dash-panel .resize-x-grip:after{content:"";position:absolute;top:calc(50% - 25px);height:50px;width:3px;border-radius:4px;background:#6f91bd;opacity:.65}
.dash-panel .resize-x-grip.right:after{right:2px}.dash-panel .resize-x-grip.left:after{left:2px}
.dash-panel .resize-x-grip:hover:after{opacity:1;background:var(--blue);width:4px}
.dash-panel .resize-y-grip{position:absolute;left:20px;right:20px;bottom:0;height:14px;cursor:ns-resize;touch-action:none;z-index:9;background:transparent}
.dash-panel .resize-y-grip:after{content:"";position:absolute;left:calc(50% - 30px);bottom:3px;width:60px;height:4px;border-radius:4px;background:#6f91bd;opacity:.7}
.dash-panel .resize-y-grip:hover:after{opacity:1;background:var(--blue);height:4px}

/* V5.8.11: reliable panel sizing controls and visible edge handles */
.dash-panel .resize-x-grip{width:16px!important;top:44px!important;bottom:18px!important;z-index:20!important}
.dash-panel .resize-x-grip:after{width:4px!important;opacity:.9!important;background:#8db8ef!important}
.dash-panel .resize-y-grip{height:16px!important;z-index:20!important;left:18px!important;right:18px!important}
.dash-panel .resize-y-grip:after{height:4px!important;opacity:.9!important;background:#8db8ef!important}
.panel-size-tools{display:flex;align-items:center;gap:3px;margin-left:auto;flex:0 0 auto}
.panel-size-tools button{padding:2px 7px;min-width:24px;height:24px;font-size:12px;line-height:1;border-radius:6px}
.panel-size-tools button:hover{border-color:var(--blue);color:#fff}
.dash-panel .panel-grip{margin-left:4px!important}
.dash-panel{min-width:0!important}
.dashboard-grid [data-panel="equity"]{min-width:0!important}

/* V5.8.13: fully free Grafana-like grid; no panel is locked to a region */
.dashboard-grid{
 display:grid;
 grid-template-columns:repeat(12,minmax(0,1fr));
 grid-auto-rows:minmax(150px, min-content);
 grid-auto-flow:row dense;
 gap:12px;
 align-items:stretch;
 margin-bottom:12px;
}
.dashboard-grid>.dash-panel{
 grid-column:span var(--span,4);
 grid-row:span var(--rows,1);
 min-width:0!important;
 min-height:150px;
 height:auto;
}
.dashboard-grid .chart{height:calc(100% - 85px);min-height:180px}
.dashboard-grid .chart-wrap{min-height:180px}
.dashboard-grid #positions-card .tablewrap{max-height:calc(100% - 110px);overflow:auto;overscroll-behavior:contain}
.dashboard-grid #positions-card table{min-width:1050px}
.dashboard-grid .compact-table{min-width:370px}
.dashboard-grid [data-panel="ai"] .tablewrap{max-height:calc(100% - 58px);overflow:auto}
.dashboard-grid .capitalchart{height:calc(100% - 55px);min-height:130px}
.dashboard-grid .panel-size-tools button{display:inline-flex!important}
@media(max-width:900px){
 .dashboard-grid{grid-template-columns:repeat(6,minmax(0,1fr))}
 .dashboard-grid>.dash-panel{grid-column:span min(var(--span,3),6)}
}
@media(max-width:600px){
 .dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
 .dashboard-grid>.dash-panel{grid-column:span 2!important;grid-row:span 1!important}
}

/* V5.8.17: active position direction colors */
#positions-card .direction-long{color:#00d68f!important;font-weight:900}
#positions-card .direction-short{color:#ff5d73!important;font-weight:900}

.build-version{
 display:inline-flex;align-items:center;gap:5px;margin:9px 0 12px;
 padding:5px 9px;border:1px solid rgba(95,160,235,.42);
 border-radius:7px;background:rgba(48,112,190,.16);
 color:#9bc8ff;font-size:11px;font-weight:900;letter-spacing:.65px;
}

/* V5.8.40: true bidirectional resizing; compact content follows panel size */
.dashboard-grid{
  grid-auto-rows:12px!important;
  grid-auto-flow:row dense;
  align-content:start;
}
.dashboard-grid>.dash-panel{
  min-width:0!important;
  min-height:0!important;
  height:100%!important;
  overflow:hidden!important;
  container-type:inline-size;
  display:flex;
  flex-direction:column;
}
.dashboard-grid .dash-panel .cardhead{flex:0 0 auto;min-width:0}
.dashboard-grid .dash-panel .tablewrap,
.dashboard-grid .dash-panel .capitalchart,
.dashboard-grid .dash-panel .chart-wrap{
  min-height:0!important;
  min-width:0!important;
  flex:1 1 auto;
  overflow:auto;
}
.dashboard-grid .dash-panel .chart{min-height:70px!important;height:100%!important}
.dashboard-grid .dash-panel .chart-wrap{min-height:70px!important}
.dashboard-grid .dash-panel .capitalchart{min-height:70px!important}
.dashboard-grid .dash-panel #positions-card table,
.dashboard-grid .dash-panel .compact-table{
  min-width:0!important;
  width:100%;
  table-layout:auto;
}
.dashboard-grid .dash-panel th,
.dashboard-grid .dash-panel td{
  padding:clamp(3px, .7cqw, 8px)!important;
  font-size:clamp(9px, 1.15cqw, 12px)!important;
  overflow-wrap:anywhere;
}
.dashboard-grid .dash-panel .cardtitle{font-size:clamp(10px,1.35cqw,14px)!important}
.dashboard-grid .dash-panel .resize-y-grip{height:18px!important;cursor:ns-resize!important}
.dashboard-grid .dash-panel .resize-x-grip{width:18px!important;cursor:ew-resize!important}
.dashboard-grid .dash-panel .resize-grip{width:20px!important;height:20px!important;cursor:nwse-resize!important}
@media(max-width:900px){
 .dashboard-grid{grid-auto-rows:12px!important}
 .dashboard-grid>.dash-panel{grid-column:span min(var(--span,3),6)}
}
@media(max-width:600px){
 .dashboard-grid>.dash-panel{grid-column:span 2!important;grid-row:span 12!important}
}

/* V5.8.43: scrollable equity curve; keep typography readable; resize layout/visuals, never scale text */
.dashboard-grid>.dash-panel{
  container-type:normal!important;
  min-width:0!important;
  min-height:0!important;
  overflow:hidden!important;
}
.dashboard-grid .dash-panel th,
.dashboard-grid .dash-panel td{
  font-size:12px!important;
  padding:7px 8px!important;
  line-height:1.35!important;
  overflow-wrap:normal!important;
}
.dashboard-grid .dash-panel th{font-size:11px!important}
.dashboard-grid .dash-panel .compact-table td{font-size:11px!important}
.dashboard-grid .dash-panel .cardtitle{font-size:14px!important}
.dashboard-grid .dash-panel .chart-wrap,
.dashboard-grid .dash-panel .chart,
.dashboard-grid .dash-panel .capitalchart{
  min-width:0!important;
}
.dashboard-grid .dash-panel .tablewrap{
  min-width:0!important;
  overflow:auto!important;
}
.dashboard-grid .dash-panel table{
  width:max-content!important;
  min-width:100%!important;
}
.dashboard-grid #positions-card table{min-width:690px!important}
.dashboard-grid [data-panel="ai"] .compact-table{min-width:560px!important}
.dashboard-grid .dash-panel .cardhead{flex-shrink:0}
.history-wrap{max-height:calc(100vh - 245px);border-radius:8px}
.history-table{border-collapse:separate!important;border-spacing:0!important;min-width:1180px!important;width:100%!important}
.history-table th{position:sticky;top:0;z-index:3;background:#101c2c!important;white-space:nowrap;font-size:10px!important;letter-spacing:.035em;text-transform:uppercase}
.history-table td{white-space:nowrap;font-size:11px!important;padding:7px 9px!important;vertical-align:middle}
.history-table td.date-cell{min-width:132px;font-variant-numeric:tabular-nums;color:#c5d4e5}
.history-table tr:hover td{background:rgba(65,130,190,.08)}
.history-table .sub{display:block;color:#8195ad;font-size:9px;line-height:1.35;margin-top:2px}
.history-table .mainval{font-weight:650;color:#dce7f5}
.history-table .positive{color:#18c99a!important}
.history-table .negative{color:#f06b83!important}
.history-table .side-long{color:#19c99a;font-weight:700}
.history-table .side-short{color:#f0a15e;font-weight:700}
.history-table .status-open{display:inline-block;padding:3px 8px;border-radius:6px;background:rgba(25,201,154,.16);border:1px solid rgba(25,201,154,.42);color:#25d6a5;font-weight:800}
.history-table .status-closed{display:inline-block;padding:3px 8px;border-radius:6px;background:rgba(240,91,115,.16);border:1px solid rgba(240,91,115,.42);color:#ff7188;font-weight:800}
.history-table .reason-tag{display:inline-block;max-width:155px;overflow:hidden;text-overflow:ellipsis;vertical-align:bottom;color:#aabbd0}
.history-table .risk-cell{line-height:1.5}
.history-table .risk-line{display:flex;align-items:baseline;gap:5px;white-space:nowrap;line-height:1.45}
.history-table .risk-line .positive,.history-table .risk-line .negative{font-weight:650}


.trade-drawer-backdrop{position:fixed;inset:0;background:rgba(2,8,18,.58);z-index:90;opacity:0;pointer-events:none;transition:opacity .2s}
.trade-drawer{position:fixed;z-index:91;right:0;top:0;height:100vh;width:min(650px,94vw);background:#0d1929;border-left:1px solid #263b55;box-shadow:-18px 0 55px #0008;transform:translateX(102%);transition:transform .24s;overflow:auto;padding:18px 20px 30px;color:#dce7f5}
.trade-drawer.open{transform:translateX(0)}.trade-drawer-backdrop.open{opacity:1;pointer-events:auto}
.trade-drawer-head{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #26384d;padding-bottom:13px;margin-bottom:14px}
.td-close{background:#1b2b40;color:#dce7f5;border:1px solid #344a63;border-radius:8px;padding:8px 11px;cursor:pointer}
.td-summary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:16px}
.td-stat{background:#132238;border:1px solid #243b55;border-radius:9px;padding:10px}.td-stat small{display:block;color:#8298b2;font-size:10px;text-transform:uppercase}.td-stat b{display:block;margin-top:4px;font-size:14px}
.td-section{background:#101e30;border:1px solid #253a54;border-radius:10px;padding:13px;margin:12px 0}
.td-section-title{font-size:10px;font-weight:800;letter-spacing:.08em;color:#9eb2ca;margin-bottom:12px}
.td-chart{height:300px;min-height:260px;position:relative;overflow:hidden}.td-chart svg{width:100%;height:100%;display:block}
/* V5.10.0: execution marker is drawn at the exact fill price and entry candle coordinate. */
.td-entry-overlay{position:absolute;inset:0;z-index:12;pointer-events:none;overflow:hidden}
.td-entry-connector{position:absolute;width:0;border-left:2px dashed #35e0b0;transform:translateX(-50%);display:none;filter:drop-shadow(0 0 2px #07131f)}
.td-entry-execution-dot{position:absolute;width:14px;height:14px;border:2px solid #eafff7;border-radius:50%;background:#22c99a;box-shadow:0 0 0 3px rgba(34,201,154,.22),0 1px 5px #0009;transform:translate(-50%,-50%);display:none}
.td-entry-execution-dot:after{content:"";position:absolute;inset:3px;border-radius:50%;background:#0d493b}

.td-live-quote{font-size:10px;color:#8fbfff;margin:7px 0 3px;padding:6px 8px;border:1px solid rgba(77,163,255,.2);background:rgba(20,50,82,.28);border-radius:6px;font-variant-numeric:tabular-nums}
.td-legend{display:flex;gap:14px;flex-wrap:wrap;color:#8096b0;font-size:10px;margin-top:8px}
.td-timeline,.analysis-trade-timeline{display:block;padding:4px;min-width:0}
.trade-timeline-overview{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;margin-bottom:8px;border:1px solid #263d58;border-radius:8px;background:#0d1a2a}
.trade-timeline-overview-title{display:flex;flex-direction:column;gap:2px;min-width:150px}
.trade-timeline-overview-title b{font-size:11px;color:#dce8f6}
.trade-timeline-overview-title small{font-size:9px;color:#839bb6}
.trade-timeline-stats{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.trade-timeline-chip{padding:4px 7px;border-radius:6px;background:#132238;border:1px solid #2a405a;color:#a9bfd5;font-size:9px;white-space:nowrap}
.trade-timeline-toggle{border:1px solid #35618a;background:#132b44;color:#a9d2fa;padding:5px 8px;border-radius:6px;font-size:9px;font-weight:800;cursor:pointer}
.trade-timeline-feed{display:flex;flex-direction:column;gap:6px;max-height:430px;overflow:auto;padding-right:3px;scrollbar-width:thin}
.timeline-bucket{border:1px solid #263b55;border-left:3px solid #416b91;border-radius:8px;background:#122137;overflow:hidden}
.timeline-bucket.entry{border-left-color:#29c99a}.timeline-bucket.exit{border-left-color:#ed8b72}.timeline-bucket.update{border-left-color:#4b9fe6}
.timeline-bucket[hidden]{display:none!important}
.timeline-bucket>summary{list-style:none;display:grid;grid-template-columns:104px minmax(0,1fr) auto;gap:8px;align-items:center;padding:8px 10px;cursor:pointer}
.timeline-bucket>summary::-webkit-details-marker{display:none}
.timeline-bucket>summary time{font-size:9px;color:#829bb6;white-space:nowrap}
.timeline-summary-main{min-width:0;display:flex;flex-direction:column;gap:3px}
.timeline-summary-main b{font-size:10px;color:#e0eaf6}
.timeline-summary-main span{font-size:9px;color:#9eb2c8;line-height:1.35;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
.timeline-summary-meta{font-size:9px;color:#8fa8c3;text-align:right;white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis}
.timeline-bucket-content{padding:2px 10px 9px 122px;border-top:1px solid rgba(120,150,180,.13)}
.timeline-detail-row{padding:6px 0;border-bottom:1px solid rgba(120,150,180,.11)}
.timeline-detail-row:last-child{border-bottom:0}
.timeline-detail-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.timeline-detail-top time{font-size:9px;color:#7f98b4}
.timeline-detail-top b{font-size:9px;color:#dce7f5}
.timeline-detail-row p{margin:4px 0 2px;color:#b1c3d8;font-size:10px;line-height:1.4;overflow-wrap:anywhere}
.timeline-detail-row small{display:block;color:#8199b4;font-size:9px;line-height:1.4;overflow-wrap:anywhere}
.timeline-empty{padding:12px;color:#91a7c0;font-size:10px}
.analysis-entry-analysis,.td-entry-analysis{border:1px solid #263b55;background:#0d1a2a;border-radius:8px;padding:8px 10px;margin:0 0 9px}
.analysis-entry-analysis>summary,.td-entry-analysis>summary{cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between;gap:10px;color:#a9c8e8;font-size:10px;font-weight:800}
.analysis-entry-analysis>summary::-webkit-details-marker,.td-entry-analysis>summary::-webkit-details-marker{display:none}
.analysis-entry-analysis>summary:after,.td-entry-analysis>summary:after{content:"＋";color:#6eaee5;font-size:13px}
.analysis-entry-analysis[open]>summary:after,.td-entry-analysis[open]>summary:after{content:"−"}
.analysis-entry-analysis .shared-analysis-picker{margin:8px 0}
.analysis-trade-detail{min-width:0}
.analysis-trade-timeline{max-height:430px;overflow:hidden;padding:4px}
.trade-timeline-feed::-webkit-scrollbar{width:6px}.trade-timeline-feed::-webkit-scrollbar-thumb{background:#314964;border-radius:8px}

/* V5.10.1 shared symbol analysis: one data model, concise filter rows with expandable reasons. */
.shared-analysis-card{margin-top:10px}.shared-analysis-picker{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.shared-analysis-picker input{width:125px;max-width:42vw;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#0d1929;color:var(--text);font-weight:750;text-transform:uppercase}.shared-analysis-panel{display:flex;flex-direction:column;gap:8px}.shared-analysis-meta{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 10px;border:1px solid #263d58;border-radius:8px;background:#0d1a2a;color:#9eb3cb;font-size:10px}.shared-analysis-tf{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}.shared-analysis-tf-card{min-width:0;padding:8px 9px;border:1px solid #263d58;border-radius:8px;background:#132238}.shared-analysis-tf-card b{display:block;font-size:11px;color:#e3edf8}.shared-analysis-tf-card small{display:block;margin-top:4px;color:#9aafc7;font-size:9px;line-height:1.4;overflow-wrap:anywhere}.shared-analysis-directions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.shared-analysis-direction{min-width:0;padding:8px;border:1px solid #263d58;border-radius:8px;background:#101e30}.shared-analysis-direction-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px}.shared-analysis-direction-head b{font-size:11px}.shared-analysis-filter{display:block;padding:5px 0;border-top:1px solid rgba(120,150,180,.12);font-size:9px}.shared-analysis-filter summary{list-style:none;display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer}.shared-analysis-filter summary::-webkit-details-marker{display:none}.shared-analysis-filter summary b{font-size:9px;color:#d2dfed;min-width:0;overflow-wrap:anywhere}.shared-analysis-filter summary span{white-space:nowrap;font-size:9px}.shared-analysis-filter small{display:block;margin-top:4px;color:#92a8c0;line-height:1.4;overflow-wrap:anywhere}.shared-analysis-pass{color:#5de5b2;font-weight:850}.shared-analysis-reject{color:#ff8796;font-weight:850}.shared-analysis-decision{padding:7px 9px;border-left:2px solid #347cb2;background:rgba(35,74,108,.18);border-radius:0 6px 6px 0;color:#a8bdd3;font-size:9px;line-height:1.45;overflow-wrap:anywhere}.shared-analysis-extra{border:1px solid rgba(75,111,148,.24);border-radius:7px;background:rgba(14,29,46,.65);padding:6px 8px}.shared-analysis-extra>summary{list-style:none;display:flex;justify-content:space-between;align-items:center;gap:8px;cursor:pointer;font-size:9px;color:#a9bfd5}.shared-analysis-extra>summary::-webkit-details-marker{display:none}.shared-analysis-extra>summary span{color:#819ab5;text-align:right}.shared-analysis-extra[open] .shared-analysis-decision{margin-top:6px}.market-analysis-click-row{cursor:pointer}.market-analysis-click-row:hover{background:#1b304a}
.td-entry-status{font-size:10px;color:#9db4ce;line-height:1.45;padding:5px 8px;border:1px solid rgba(86,112,143,.2);border-radius:6px;margin-top:5px}.td-entry-status.warning{color:#ffd36b;border-color:rgba(245,189,79,.45);background:rgba(88,63,19,.18)}
@media(max-width:680px){.shared-analysis-tf{grid-template-columns:1fr}.shared-analysis-directions{grid-template-columns:1fr}.timeline-bucket>summary{grid-template-columns:78px minmax(0,1fr)}.timeline-summary-meta{grid-column:2;text-align:left}.timeline-bucket-content{padding-left:12px}.trade-timeline-feed{max-height:380px}}
.click-row{cursor:pointer}.click-row:hover td{filter:brightness(1.16)}
@media(max-width:600px){.trade-drawer{width:100vw;padding:13px}.td-summary{grid-template-columns:repeat(2,minmax(0,1fr))}.td-event{grid-template-columns:78px 1fr}}
.pnl-percent{font-size:10px;font-weight:600;margin-top:3px;color:#8da4be;line-height:1.2}.pnl-percent.positive{color:#00d68f}.pnl-percent.negative{color:#ff5d73}
.analysis-badges{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}
.analysis-badge{display:inline-block;padding:2px 5px;border-radius:4px;font-size:9px;font-weight:800;letter-spacing:.2px;border:1px solid rgba(145,170,205,.25);background:rgba(100,130,165,.12);color:#b9cbe0}
.analysis-badge.strong{color:#55dfad;border-color:rgba(0,214,143,.35);background:rgba(0,214,143,.09)}
.analysis-badge.moderate{color:#f4c66b;border-color:rgba(244,198,107,.35);background:rgba(244,198,107,.08)}
.analysis-badge.weak{color:#aab8ca}
.analysis-badge.warning{color:#ffb36b;border-color:rgba(255,179,107,.4);background:rgba(255,179,107,.09)}
.analysis-badge.conflict{color:#ff7185;border-color:rgba(255,93,115,.45);background:rgba(255,93,115,.1)}

/* V5.8.70.9.4: equity chart must stay inside its resizable dashboard panel. */
.dashboard-grid [data-panel="equity"]{
  min-width:0!important;
  max-width:100%!important;
  overflow:hidden!important;
}
.dashboard-grid [data-panel="equity"] #equityChart.capitalchart{
  display:block!important;
  position:relative!important;
  width:100%!important;
  max-width:100%!important;
  min-width:0!important;
  height:calc(100% - 55px)!important;
  min-height:110px!important;
  overflow:hidden!important;
  contain:layout paint!important;
}
.dashboard-grid [data-panel="equity"] #equityChart.capitalchart table{
  max-width:100%!important;
}

/* V5.8.74: Trade Details chart shows original and active protective stops separately; no fixed 224px viewport. */
.status.paused{color:#ffd36b!important;background:#493718!important;border-color:#98731a!important}
#positions-card{display:flex!important;flex-direction:column!important;min-height:0!important;}
#positions-card .cardhead{flex:0 0 auto!important;}
#positions-card .tablewrap.active-trades-scroll{
  flex:1 1 0%!important;
  height:auto!important;
  max-height:none!important;
  min-height:72px!important;
  width:100%!important;
  overflow-y:auto!important;
  overflow-x:auto!important;
  overscroll-behavior:contain;
  scrollbar-gutter:stable;
}
#positions-card .analysis-note{display:none!important}
#positions-card table{min-width:1050px!important;width:max-content!important}
#positions-card thead th{position:sticky;top:0;z-index:4;background:#142236}
#positions-card thead th[data-sort-key]{cursor:pointer;user-select:none;white-space:nowrap}
#positions-card thead th[data-sort-key]:hover{color:#7db8ff;background:#1a2c43}
#positions-card .sort-indicator{opacity:.42;font-size:10px;margin-left:3px}
#positions-card th[aria-sort="ascending"] .sort-indicator,
#positions-card th[aria-sort="descending"] .sort-indicator{opacity:1;color:#62adff}
.live-analysis-summary{font-size:10px;line-height:1.45;min-width:190px;max-width:320px;white-space:normal;color:#a9bdd3}
.live-analysis-summary b{color:#e1edf9;font-weight:800}
.history-table .history-pnl-value{font-weight:900!important;font-size:12px!important;white-space:nowrap;letter-spacing:.1px}
/* Keep the active list responsive to both panel resizing and browser viewport changes. */
@media(max-height:760px){ #positions-card .tablewrap.active-trades-scroll{min-height:56px!important}}

/* V5.8.91: integrated TradingView-like time axis inside the main chart frame. */
.chartcard[data-panel="market"] .market-chart-main .chart-wrap{
 display:flex!important;flex-direction:column!important;min-height:210px!important;height:auto!important;overflow:hidden!important;
}
.chartcard[data-panel="market"] .market-chart-main #marketChart{
 flex:1 1 auto!important;min-height:155px!important;height:auto!important;width:100%!important;min-width:0!important;
}
.market-ws-status{display:inline-flex;align-items:center;margin-left:4px;padding:4px 7px;border:1px solid #334964;border-radius:6px;color:#8fa4bf;font-size:9px;font-weight:850;letter-spacing:.04em;white-space:nowrap}
.market-ws-status.live{color:#55dfaa;border-color:#1d6b55;background:rgba(0,214,143,.08)}
.market-ws-status.connecting{color:#e6b84a;border-color:#69552a;background:rgba(230,184,74,.07)}
.market-ws-status.offline{color:#ff8796;border-color:#743747;background:rgba(255,93,115,.07)}
.chartcard[data-panel="market"] #marketChartTimeAxis{
 position:relative;display:block;flex:0 0 25px;height:25px;min-height:25px;box-sizing:border-box;
 overflow:hidden;border-top:1px solid rgba(86,112,143,.28);background:rgba(9,17,29,.92);color:#91a5bd;
 font-size:9px;font-variant-numeric:tabular-nums;line-height:1;user-select:none;
}
#marketChartTimeAxis .market-time-tick{
 position:absolute;top:7px;transform:translateX(-50%);white-space:nowrap;color:#91a5bd;font-size:9px;pointer-events:none;
}
#marketChartTimeAxis .market-time-tick.edge-left{transform:none}
#marketChartTimeAxis .market-time-tick.edge-right{transform:translateX(-100%)}
#marketChartTimeAxis .market-time-cursor{
 position:absolute;top:2px;transform:translateX(-50%);z-index:2;max-width:48%;overflow:hidden;text-overflow:ellipsis;
 padding:4px 6px;border-radius:4px;background:#176ee7;color:#fff;font-size:9px;font-weight:800;white-space:nowrap;
 box-shadow:0 1px 5px #0006;pointer-events:none;
}

/* V5.8.101: dedicated visible time axis for the Equity chart. */
.dashboard-grid [data-panel="equity"] #equityChartTimeAxis{
 position:relative!important;display:block!important;flex:0 0 25px!important;height:25px!important;min-height:25px!important;
 box-sizing:border-box;overflow:hidden;border-top:1px solid rgba(86,112,143,.28);
 background:rgba(9,17,29,.92);color:#91a5bd;font-size:9px;font-variant-numeric:tabular-nums;
 line-height:1;user-select:none;z-index:2;
}
#equityChartTimeAxis .equity-time-tick{
 position:absolute;top:7px;transform:translateX(-50%);white-space:nowrap;color:#91a5bd;
 font-size:9px;pointer-events:none;
}
#equityChartTimeAxis .equity-time-tick.edge-left{transform:none}
#equityChartTimeAxis .equity-time-tick.edge-right{transform:translateX(-100%)}
#equityChartTimeAxis .equity-time-cursor{
 position:absolute;top:2px;transform:translateX(-50%);z-index:2;max-width:48%;overflow:hidden;
 text-overflow:ellipsis;padding:4px 6px;border-radius:4px;background:#176ee7;color:#fff;
 font-size:9px;font-weight:800;white-space:nowrap;box-shadow:0 1px 5px #0006;pointer-events:none;
}




/* V5.8.92: refined compact exchange-style top KPI strip. Presentation only. */
.grid6{
 display:grid!important;
 grid-template-columns:repeat(9,minmax(0,1fr))!important;
 gap:8px!important;
 margin:0 0 12px!important;
 align-items:stretch!important;
}
.grid6>.metric{
 position:relative;
 display:flex!important;
 flex-direction:column!important;
 justify-content:flex-start!important;
 gap:6px!important;
 min-width:0!important;
 min-height:76px!important;
 height:76px!important;
 padding:9px 10px 8px!important;
 overflow:hidden!important;
 border-radius:12px!important;
 background:linear-gradient(155deg,rgba(20,35,55,.98),rgba(12,21,35,.98))!important;
 border:1px solid rgba(104,132,165,.22)!important;
 box-shadow:inset 0 1px 0 rgba(255,255,255,.025),0 5px 15px rgba(0,0,0,.12)!important;
}
.grid6>.metric:before{
 content:"";position:absolute;left:0;top:10px;bottom:10px;width:2px;border-radius:3px;
 background:rgba(125,155,190,.22);opacity:.85;
}
.grid6>.metric .label{
 display:block!important;
 margin:0!important;
 color:#91a5bd!important;
 font-size:9px!important;
 font-weight:700!important;
 letter-spacing:.025em!important;
 line-height:1.15!important;
 white-space:nowrap!important;
 overflow:hidden!important;
 text-overflow:ellipsis!important;
}
.grid6>.metric .value{
 display:block!important;
 margin:0!important;
 color:#e7f0fb;
 font-size:16px!important;
 font-weight:850!important;
 letter-spacing:-.35px!important;
 line-height:1.05!important;
 white-space:nowrap!important;
 overflow:hidden!important;
 text-overflow:ellipsis!important;
 font-variant-numeric:tabular-nums;
}
.grid6>.metric .value small{
 color:#9aacc2!important;
 font-size:9px!important;
 font-weight:700!important;
 letter-spacing:0!important;
}
.grid6>.metric .pnl-percent,
.grid6>.metric .metric-footnote{
 display:block;
 margin: auto 0 0!important;
 min-height:0!important;
 color:#8095ae;
 font-size:8px!important;
 font-weight:600!important;
 line-height:1.1!important;
 white-space:nowrap!important;
 overflow:hidden!important;
 text-overflow:ellipsis!important;
}
.grid6>.metric .pnl-percent.positive{color:#39d5a5!important}
.grid6>.metric .pnl-percent.negative{color:#f27b8d!important}

/* The outcomes card keeps all three counts on one balanced horizontal line. */
.grid6>.metric-outcomes{
 justify-content:center!important;
 gap:7px!important;
 padding:9px 9px 8px!important;
 background:linear-gradient(145deg,rgba(17,39,55,.98),rgba(12,22,36,.99))!important;
 border-color:rgba(74,126,151,.3)!important;
}
.metric-outcomes:before{background:linear-gradient(180deg,#25d7a2,#f2c56c)!important}
.metric-outcomes .label{margin-bottom:0!important}
.outcome-stats-grid{
 display:grid!important;
 grid-template-columns:repeat(3,minmax(0,1fr))!important;
 align-items:center!important;
 gap:5px!important;
 width:100%!important;
 margin:0!important;
}
.outcome-stat{
 display:flex!important;
 flex-direction:row!important;
 align-items:center!important;
 justify-content:space-between!important;
 gap:4px!important;
 min-width:0!important;
 padding:5px 6px!important;
 border:1px solid rgba(120,146,174,.15)!important;
 border-left-width:2px!important;
 border-radius:7px!important;
 background:rgba(7,15,26,.42)!important;
}
.outcome-stat:first-child{padding-left:6px!important;border-left-width:2px!important}
.outcome-stat:last-child{padding-right:6px!important}
.outcome-stat span{
 color:#9aacc2!important;
 font-size:7px!important;
 font-weight:850!important;
 letter-spacing:.07em!important;
 line-height:1!important;
}
.outcome-stat strong{
 color:#eaf2fb!important;
 font-size:13px!important;
 font-weight:900!important;
 letter-spacing:-.15px!important;
 line-height:1!important;
 font-variant-numeric:tabular-nums;
}
.outcome-stat.win{border-left-color:#25d7a2!important;background:rgba(0,214,143,.055)!important}
.outcome-stat.win strong{color:#35d8a8!important}
.outcome-stat.loss{border-left-color:#ff7185!important;background:rgba(255,93,115,.055)!important}
.outcome-stat.loss strong{color:#ff8494!important}
.outcome-stat.be{border-left-color:#d6b66e!important;background:rgba(214,182,110,.055)!important}
.outcome-stat.be strong{color:#e2c47f!important}
.metric-outcomes .metric-footnote:empty{display:none!important}
.metric-outcomes .metric-footnote{font-size:7px!important;color:#d9bd7a!important}

.grid6>.metric-winrate{
 border-color:rgba(43,155,128,.34)!important;
 background:linear-gradient(150deg,rgba(16,54,51,.88),rgba(12,28,42,.98))!important;
}
.grid6>.metric-winrate:before{background:#2bd7a3!important}
.grid6>.metric-winrate .value{color:#43dfb0!important;font-size:18px!important}
.grid6>.metric-closed:before{background:#5ca8ff!important}
.grid6>.metric-closed .value{color:#82b8ff!important;font-size:18px!important}

@media(max-width:1500px) and (min-width:1151px){
 .grid6{grid-template-columns:repeat(6,minmax(0,1fr))!important}
}
@media(max-width:1150px) and (min-width:761px){
 .grid6{grid-template-columns:repeat(4,minmax(0,1fr))!important}
}
@media(max-width:760px){
 .grid6{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:7px!important}
 .grid6>.metric{height:74px!important;min-height:74px!important;padding:8px 9px 7px!important}
 .outcome-stat{padding:5px 5px!important}
 .outcome-stat strong{font-size:12px!important}
}



/* V5.8.94: reference dashboard composition – match the user's approved screenshot. */
.dashboard-grid{
 display:grid!important;
 grid-template-columns:repeat(12,minmax(0,1fr))!important;
 grid-auto-rows:12px!important;
 grid-auto-flow:row dense!important;
 gap:12px!important;
 align-items:stretch!important;
 align-content:start!important;
}
.dashboard-grid>.dash-panel{
 grid-column:span var(--span,6);
 grid-row:span var(--rows,12);
 min-width:0!important;
 min-height:0!important;
 height:100%!important;
 overflow:hidden!important;
}
.dashboard-grid>[data-panel="market"]{--span:6;--rows:12}
.dashboard-grid>[data-panel="positions"]{--span:6;--rows:18}
.dashboard-grid>[data-panel="ai"]{--span:6;--rows:15}
.dashboard-grid>[data-panel="equity"]{--span:6;--rows:9}
@media(max-width:900px){
 .dashboard-grid{grid-template-columns:repeat(6,minmax(0,1fr))!important}
 .dashboard-grid>.dash-panel{grid-column:span 6!important}
 .dashboard-grid>[data-panel="market"]{grid-row:span 14}
 .dashboard-grid>[data-panel="positions"]{grid-row:span 15}
 .dashboard-grid>[data-panel="ai"]{grid-row:span 14}
 .dashboard-grid>[data-panel="equity"]{grid-row:span 10}
}
@media(max-width:600px){
 .dashboard-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:8px!important}
 .dashboard-grid>.dash-panel{grid-column:span 2!important;grid-row:span 12!important}
}


.strategy-warning{padding:10px 12px;border:1px solid #795d24;background:#332915;color:#f5d58b;border-radius:9px;font-size:12px;line-height:1.55}
.strategy-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:9px;margin-top:12px}
.strategy-kpi{padding:12px;border:1px solid var(--line);border-radius:11px;background:#0d1929;min-width:0}
.strategy-kpi small{display:block;color:var(--muted);font-size:10px;margin-bottom:6px}
.strategy-kpi b{display:block;font-size:18px;font-weight:850;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.strategy-auto-pill{display:inline-flex;align-items:center;padding:5px 9px;border-radius:7px;background:#063b2d;border:1px solid #087c5b;color:#5df0b8;font-size:10px;font-weight:850}
.strategy-version{margin-top:12px;padding:12px;border:1px solid var(--line);border-radius:12px;background:linear-gradient(145deg,rgba(17,30,48,.96),rgba(10,18,30,.98))}
.strategy-version-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.strategy-version-head h3{margin:0;font-size:15px}
.strategy-version-meta{color:var(--muted);font-size:11px;line-height:1.5}
.strategy-version-table{min-width:1740px}
.strategy-version-table th,.strategy-version-table td{padding:8px 7px;font-size:10px;vertical-align:middle}
.strategy-version-table thead tr:first-child th{background:#15263b;color:#c5d8ee;text-align:center;border-bottom:1px solid #35506e}
.strategy-version-table thead tr:nth-child(2) th{font-size:9px}
.strategy-version-table td:first-child{min-width:210px}
.strategy-version-table td:nth-child(2){min-width:135px;color:#a8bed6}
.strategy-version-table td.num{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
.strategy-version-table .strategy-name{font-weight:800;color:#e4edf8}
.strategy-rules{white-space:normal;max-width:290px;color:#9eb3cb;font-size:10px}
.strategy-rules summary{cursor:pointer;color:#8dc8ff}
.strategy-rules ul{padding-left:17px;line-height:1.5}
.strategy-inline-toggle{padding:4px 7px;font-size:9px;border-radius:6px;white-space:nowrap}


/* v5.9.4 – compact, readable strategy performance board */
.strategy-version{padding:15px 16px}
.strategy-version-table{min-width:1120px;width:100%;border-collapse:separate;border-spacing:0}
.strategy-version-table th,.strategy-version-table td{padding:11px 10px;font-size:11px;vertical-align:top}
.strategy-version-table thead th{background:#14263b;color:#c6d9ee;border-bottom:1px solid #2a4562;text-align:left;white-space:nowrap}
.strategy-version-table tbody tr:hover{background:rgba(50,91,132,.12)}
.strategy-version-table td:first-child{min-width:245px;width:24%}
.strategy-version-table td:nth-child(2){min-width:130px;width:12%;color:#a8bed6}
.strategy-version-table td:nth-child(3),.strategy-version-table td:nth-child(4){min-width:310px;width:29%}
.strategy-version-table td:last-child{min-width:92px;width:8%}
.strategy-metric-stack{display:grid;grid-template-columns:repeat(3,minmax(78px,1fr));gap:7px;min-width:285px}
.strategy-metric-item{background:rgba(5,15,27,.56);border:1px solid rgba(77,111,145,.24);border-radius:7px;padding:6px 7px;min-width:0}
.strategy-metric-item small{display:block;color:#8da4bd;font-size:9px;margin-bottom:3px}
.strategy-metric-item b{display:block;color:#e3edf8;font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
.strategy-metric-item b.positive{color:#55dfaa}
.strategy-metric-item b.negative{color:#ff858a}
.strategy-strategy-name{font-size:12px;font-weight:850;color:#edf5ff;margin-bottom:3px}
.strategy-research-tag{display:inline-flex;align-items:center;margin:5px 5px 0 0;padding:3px 6px;border-radius:6px;font-size:9px;font-weight:800;letter-spacing:.02em;border:1px solid #49617b;color:#a8c0da;background:#17283b}
.strategy-research-tag.positive{background:#07382c;border-color:#087a5a;color:#65edb8}
.strategy-research-tag.caution{background:#3a2a12;border-color:#85612a;color:#ffd17a}
.strategy-research-tag.neutral{background:#1b2a3d;border-color:#415a76;color:#aac0d7}
.strategy-version-meta-line{display:flex;flex-wrap:wrap;gap:7px;margin:6px 0 12px}
.strategy-meta-chip{padding:5px 8px;border-radius:7px;background:#0b1828;border:1px solid #263d57;color:#a9bfd5;font-size:10px}
.strategy-version-details{margin-top:8px;max-width:100%;white-space:normal}
.strategy-version-details>summary{cursor:pointer;color:#8dc8ff;font-size:10px;display:inline-flex;align-items:center;gap:5px}
.strategy-detail-grid{display:grid;grid-template-columns:minmax(210px,.8fr) minmax(480px,1.8fr);gap:12px;margin-top:10px}
.strategy-detail-panel{background:rgba(6,16,28,.62);border:1px solid rgba(73,107,141,.28);border-radius:8px;padding:10px;min-width:0}
.strategy-detail-panel h4{margin:0 0 8px;font-size:10px;color:#c5d8ec;text-transform:uppercase;letter-spacing:.06em}
.strategy-detail-panel ul{margin:6px 0 0;padding-left:17px;color:#9eb3cb;font-size:10px;line-height:1.55}.strategy-detail-panel li{margin:3px 0}
.strategy-rules ul{margin:6px 0 0;padding-left:17px;line-height:1.55}
.strategy-scenario-table{min-width:620px;width:100%;font-size:9px}
.strategy-scenario-table th,.strategy-scenario-table td{padding:6px 7px;white-space:nowrap}
.strategy-version-summary{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:4px}
.strategy-version-summary .strategy-meta-chip b{color:#edf5ff}
.strategy-version-meta{line-height:1.55}
@media(max-width:900px){.strategy-detail-grid{grid-template-columns:1fr}.strategy-metric-stack{min-width:255px;grid-template-columns:repeat(2,minmax(85px,1fr))}}
.analysis-two-col{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:10px}
.analysis-trade-layout{display:grid;grid-template-columns:minmax(310px,.75fr) minmax(0,1.25fr);gap:12px}
.analysis-trade-list{max-height:520px;overflow:auto}
.analysis-trade-row{cursor:pointer}
.analysis-trade-row:hover,.analysis-trade-row.selected{background:#15304a}
.analysis-trade-timeline{min-height:180px;max-height:650px;overflow:auto;padding:4px}
.analysis-timeline-event{display:grid;grid-template-columns:120px 1fr;gap:10px;padding:10px;border-bottom:1px solid #26384e}
.analysis-timeline-event time{font-size:10px;color:#8ca4bf}
.analysis-timeline-event b{display:block;color:#dce8f6;font-size:10px;margin-bottom:4px}
.analysis-timeline-event span{display:block;color:#b1c3d8;font-size:11px;line-height:1.45}
.analysis-timeline-event small{display:block;color:#7f98b4;font-size:10px;margin-top:4px}
@media(max-width:980px){.analysis-trade-layout,.analysis-two-col{grid-template-columns:1fr}}

.strategy-overview{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:9px;margin-top:12px}
.strategy-stat{padding:11px 12px;border:1px solid var(--line);border-radius:10px;background:#0d1929;min-width:0}
.strategy-stat small{display:block;color:var(--muted);font-size:10px;margin-bottom:6px}
.strategy-stat b{display:block;font-size:14px;overflow-wrap:anywhere}
.strategy-table{min-width:940px}
.strategy-table td,.strategy-table th{padding:8px 9px;font-size:11px}
.strategy-status{display:inline-block;padding:4px 7px;border-radius:6px;font-size:9px;font-weight:900;letter-spacing:.3px;white-space:nowrap}
.strategy-status.active{background:#063b2d;border:1px solid #087c5b;color:#5df0b8}
.strategy-status.testing{background:#173c60;border:1px solid #3177aa;color:#8dc8ff}
.strategy-status.waiting{background:#332915;border:1px solid #795d24;color:#f5d58b}
.strategy-catalog{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:10px;margin-top:12px}
.strategy-item{border:1px solid var(--line);border-radius:11px;background:#0d1929;padding:12px;min-width:0}
.strategy-item.active{border-color:#087c5b}
.strategy-item h3{margin:0 0 6px;font-size:13px}
.strategy-item p{margin:7px 0;color:#b8c8dc;font-size:11px;line-height:1.5}
.strategy-item .strategy-meta{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px}
.strategy-item ul{margin:8px 0 0;padding-left:17px;color:#93a9c2;font-size:11px;line-height:1.55}
.strategy-metrics{margin-top:8px;padding-top:8px;border-top:1px solid #26384e;color:#a8bed6;font-size:10px;line-height:1.6}
.strategy-command{white-space:pre-wrap;overflow-wrap:anywhere;background:#080e18;border:1px solid var(--line);border-radius:8px;padding:12px;color:#b8d5f5;font-size:11px;line-height:1.5}

.version-history-card{border-color:rgba(83,145,205,.28);background:linear-gradient(145deg,rgba(13,27,44,.98),rgba(9,18,31,.99))}
.version-group{border:1px solid rgba(91,139,190,.25);border-radius:12px;margin:10px 0;overflow:hidden;background:rgba(7,15,26,.42)}
.version-group-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 14px;background:linear-gradient(90deg,rgba(34,75,111,.34),rgba(15,29,47,.35));border-bottom:1px solid rgba(91,139,190,.2)}
.version-tag{font-size:13px;font-weight:900;color:#d9ebff;letter-spacing:.02em}
.version-test{padding:12px 14px;border-bottom:1px solid rgba(91,139,190,.14)}
.version-test:last-child{border-bottom:0}
.version-test-title{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
.version-test-title strong{font-size:12px;color:#dce9f8}
.version-test-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(100px,1fr));gap:7px}
.version-test-metric{padding:8px 9px;border:1px solid rgba(110,145,180,.15);border-radius:8px;background:rgba(17,31,49,.7);min-width:0}
.version-test-metric small{display:block;color:#8fa6c0;font-size:9px;margin-bottom:4px}
.version-test-metric b{font-size:13px;color:#e5effb;font-variant-numeric:tabular-nums}
.version-test-note{font-size:10px;color:#8fa6c0;margin-top:8px;line-height:1.45}
.strategy-forward-toggle{padding:5px 8px;border-radius:6px;font-size:10px;white-space:nowrap}
.strategy-forward-toggle.pause{background:#3a202a;border-color:#824052;color:#ff9aaa}
.strategy-forward-toggle.start{background:#063b2d;border-color:#087c5b;color:#5df0b8}
.strategy-item .strategy-forward-action{margin-top:10px}
.strategy-status.paused{background:#332915;border:1px solid #795d24;color:#f5d58b}
.strategy-status.reference{background:#063b2d;border:1px solid #087c5b;color:#5df0b8}


.live-lens-wrap{margin-top:12px;padding:12px;border-top:1px solid rgba(91,139,190,.22);background:rgba(7,15,26,.42);border-radius:0 0 10px 10px}
.live-lens-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}
.live-lens-heading b{display:block;color:#dce9f8;font-size:12px}
.live-lens-heading small{display:block;margin-top:4px;color:#8fa6c0;font-size:10px;line-height:1.4}
.live-scan-badge{white-space:nowrap;border:1px solid #176a59;background:rgba(6,59,45,.55);color:#72e8be;border-radius:20px;padding:4px 8px;font-size:9px;font-weight:800;letter-spacing:.06em}
.live-lens-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:7px;margin-bottom:10px}
.live-lens-kpi{min-width:0;padding:8px 9px;border:1px solid rgba(110,145,180,.16);border-radius:8px;background:rgba(17,31,49,.75)}
.live-lens-kpi b{display:block;color:#dce9f8;font-size:11px;line-height:1.3}
.live-lens-kpi strong{display:block;margin-top:5px;font-size:15px;color:#e9f2fc;font-variant-numeric:tabular-nums}
.live-lens-kpi small{display:block;margin-top:3px;color:#91a7c0;font-size:9px}
.live-lens-tablewrap{max-height:300px;overflow:auto;border:1px solid rgba(110,145,180,.13);border-radius:8px}
.live-lens-tablewrap td:last-child{white-space:normal;min-width:220px;color:#9fb3cb;line-height:1.4}
.live-lens-pill{display:inline-block;margin:1px 3px 1px 0;padding:2px 6px;border-radius:10px;font-size:9px;font-weight:800;border:1px solid transparent}
.live-lens-pill.pass{background:rgba(6,59,45,.7);border-color:#087c5b;color:#65e8b3}
.live-lens-pill.reject{background:rgba(71,38,27,.62);border-color:#86513c;color:#f1b18d}
.live-lens-empty{padding:10px;color:#91a7c0;font-size:10px}
@media(max-width:700px){.live-lens-wrap{padding:8px}.live-lens-heading{align-items:flex-start;flex-direction:column}.live-lens-summary{grid-template-columns:repeat(2,minmax(0,1fr))}}


.dashboard-grid [data-panel="ai"] .cardhead{min-height:30px;margin-bottom:6px}
.live-hull-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 6px 6px;color:#a6bad1;font-size:11px}
.live-hull-tools input,.live-hull-tools select{background:#0b1626;border:1px solid #334964;color:#e3efff;border-radius:6px;padding:6px 8px;font:inherit}
.live-hull-tools input{width:128px}
.live-hull-tools select{cursor:pointer}
.live-hull-tools #decisionCount{font-variant-numeric:tabular-nums}
.live-engine{margin-left:auto;font-size:11px;font-weight:650}
.live-hint{margin:0 6px 7px;font-size:11px;color:#98adc6;line-height:1.45}
.live-hull-tools .pending,.hull-details .pending,.live-decisions-tablewrap .pending{color:#ffd36b}
.hull-details{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(265px,100%),1fr));gap:8px;margin:9px 0}
.hull-details .shared-analysis-tf-card{line-height:1.6;overflow-wrap:anywhere}
.dashboard-grid [data-panel="ai"] .live-decisions-tablewrap{flex:1 1 auto;min-height:0;overflow:auto}
.dashboard-grid .dash-panel .live-decisions-tablewrap table{width:100%!important;font-variant-numeric:tabular-nums}
.live-decisions-tablewrap th{position:sticky;top:0;z-index:2;background:#16263a;color:#aec4db}
#liveTimeSort{padding:0;border:0;background:transparent;color:inherit;font:inherit;white-space:nowrap}
#liveTimeSort::after{content:" ↓";color:#78baff}
[aria-sort="ascending"] #liveTimeSort::after{content:" ↑"}
.live-decisions-tablewrap td{vertical-align:middle;white-space:nowrap}
.live-decisions-tablewrap .live-line{height:19px;display:flex;gap:7px;align-items:center}
.live-decisions-tablewrap .live-line+.live-line{margin-top:3px}
.live-decisions-tablewrap .live-line small,.live-position{color:#a6bad1;font-size:10px}
.live-decisions-tablewrap .live-line .pending{color:#ffd36b}
.live-decisions-tablewrap .live-line .interval{min-width:24px;color:#d5e5f8}
.live-decisions-tablewrap .live-line .pill{min-width:39px;text-align:center;padding:2px 6px}
.live-decisions-tablewrap .live-position{display:block;margin-top:3px;color:#8dc8ff}
.live-decisions-tablewrap .live-price{justify-content:flex-end}
.live-decisions-tablewrap .live-result{color:#cedeef}
.live-decisions-tablewrap .market-analysis-click-row:focus-visible{outline:2px solid #66adff;outline-offset:-2px}

#signalLensLog td:last-child{max-width:560px;white-space:normal;line-height:1.45;color:#9fb3cb}
.ai-lens-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px;margin:12px 0}
.ai-lens-summary-card{min-width:0;border:1px solid rgba(110,145,180,.18);border-radius:9px;padding:9px 10px;background:rgba(17,31,49,.72)}
.ai-lens-summary-card .name{display:block;color:#9fb3cb;font-size:10px;font-weight:800;line-height:1.35}
.ai-lens-summary-card strong{display:block;font-size:16px;margin:4px 0;color:#e5effb;font-variant-numeric:tabular-nums}
.ai-lens-summary-card small{display:block;color:#8fa6c0;font-size:9px;line-height:1.45}
.ai-lens-summary-empty{color:var(--muted,#8fa4bf);font-size:10px;padding:8px}
.ai-unified-tablewrap{max-height:62vh;overflow:auto;border:1px solid rgba(110,145,180,.14);border-radius:9px}
.ai-unified-tablewrap table{min-width:1180px}
.ai-unified-tablewrap th{position:sticky;top:0;z-index:2;background:#14253a}
.ai-unified-tablewrap td{vertical-align:top}
.ai-lens-side{min-width:104px;line-height:1.35}
.ai-lens-side b{display:block;color:#dce9f8;font-size:11px}
.ai-lens-side small{display:block;color:#8fa6c0;font-size:9px;white-space:normal;max-width:180px}
.ai-lens-side .pass{color:#65e8b3}.ai-lens-side .reject{color:#f1b18d}
.ai-tf-cell{min-width:145px;color:#b8cce1;font-size:10px;line-height:1.5}
.ai-reason-cell{min-width:230px;max-width:390px;white-space:normal;color:#9fb3cb;font-size:10px;line-height:1.45}

#signalLensLog td:nth-child(6){font-variant-numeric:tabular-nums}

.trade-intel-panel{margin-top:12px}.trade-intel-kpis{display:grid;grid-template-columns:repeat(6,minmax(110px,1fr));gap:8px;margin:12px 0}.trade-intel-kpi{padding:10px 12px;border:1px solid var(--line,#26364d);border-radius:10px;background:rgba(22,39,61,.55);min-width:0}.trade-intel-kpi small{display:block;color:var(--muted,#8fa4bf);font-size:10px;margin-bottom:5px}.trade-intel-kpi b{font-size:17px;overflow-wrap:anywhere}.trade-intel-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.trade-intel-grid h4{font-size:12px;margin:8px 0;color:var(--text,#e6eefb)}.trade-intel-wf{font-size:11px;line-height:1.55;border:1px solid var(--line,#26364d);border-radius:8px;padding:9px;color:var(--muted,#8fa4bf)}.trade-intel-wf-row{display:flex;justify-content:space-between;gap:8px;padding:5px 0;border-bottom:1px solid rgba(120,145,170,.15)}.trade-intel-agents{display:flex;gap:7px;flex-wrap:wrap;margin-top:12px}.trade-intel-agent{font-size:10px;border:1px solid var(--line,#26364d);border-radius:20px;padding:5px 9px;color:var(--muted,#8fa4bf)}.trade-intel-agent b{color:var(--text,#e6eefb)}@media(max-width:900px){.trade-intel-kpis{grid-template-columns:repeat(3,minmax(0,1fr))}.trade-intel-grid{grid-template-columns:1fr}}@media(max-width:520px){.trade-intel-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:1200px){.monitor-kpis{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:850px){.monitor-grid,.monitor-lower{grid-template-columns:1fr}.monitor-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.monitor-process-list{grid-template-columns:1fr}}
</style></head><body><div class="shell">
<aside class="side"><div class="brand">◈ BYBIT FUTURES<br>Trading Bot</div><div class="subbrand">ALL USDT PERPETUALS • PAPER</div><div class="build-version" title="Versija paimta iš aktyvaus version/ katalogo">BUILD&nbsp; {{ build_version }}</div><div class="badge">◉ PAPER MODE</div><div class="nav active" data-page="dashboardView">▦ &nbsp; Dashboard</div><div class="nav" data-page="strategiesView">◈ &nbsp; Strategijos</div><div class="nav" data-page="tradesView">⇄ &nbsp; Sandorių istorija</div><div class="nav" data-page="logsView">▤ &nbsp; Terminalas</div><div class="nav" data-page="monitoringView">▥ &nbsp; Monitoringas</div><div class="nav" data-page="analysisView">⌁ &nbsp; AI analizė</div><div class="nav" data-page="aiSettingsView">⚙ &nbsp; AI nustatymai</div><div class="nav" data-page="marketsView">◈ &nbsp; Trade nustatymai</div><div class="side-controls"><div id="status" class="status off">● STOPPED</div><button class="primary" id="start">▶ Start</button><button class="stop" id="stop">Ⅱ Pause</button></div><div class="sidefoot">● <span id="sideStatus">Botas sustabdytas</span><br>PAPER leveraged simulation • LONG + SHORT • 15m / 1h / 4h / 1D</div></aside>
<main class="main">
<div id="dashboardView" class="page active">
<section class="grid6">
<div class="card metric"><div class="label">Virtualus kapitalas</div><div class="value" id="capital">200.00 <small>USDT</small></div><div class="pnl-percent" id="capitalBreakdown">Įnešta 200.00 + P/L +0.00 USDT</div></div>
<div class="card metric"><div class="label">Rezervuota MARGIN</div><div class="value blue" id="reservedMargin">0.00 <small>USDT</small></div></div>
<div class="card metric"><div class="label">Bendras P/L</div><div class="value green" id="totalPnl" style="color:#00d68f">+0.00</div><div class="pnl-percent" id="totalPnlPct">+0.00%</div></div>
<div class="card metric"><div class="label">Realizuotas P/L</div><div class="value green" id="realized" style="color:#00d68f">+0.00</div><div class="pnl-percent" id="realizedPnlPct">+0.00%</div></div>
<div class="card metric"><div class="label">Mėnesio ROI</div><div class="value" id="monthlyRoi">—</div></div>
<div class="card metric"><div class="label" title="Boto API sąnaudų įvertis pagal faktinį OpenAI atsakymo tokenų naudojimą ir modelio tarifus. Tai nėra viso OpenAI projekto sąskaita.">Boto API (įvertis)</div><div class="value blue" id="apiCost">$0.0000</div></div>
<div class="card metric metric-outcomes" aria-label="Sandorių rezultatai">
 <div class="label">Sandorių rezultatai</div>
 <div class="outcome-stats-grid">
  <div class="outcome-stat win"><span>WIN</span><strong id="statWins">0</strong></div>
  <div class="outcome-stat loss"><span>LOSS</span><strong id="statLosses">0</strong></div>
  <div class="outcome-stat be"><span>BE</span><strong id="statBreakeven">0</strong></div>
 </div>
 <div class="metric-footnote" id="outcomeHint" aria-live="polite"></div>
</div>
<div class="card metric metric-winrate"><div class="label">Win rate</div><div class="value green" id="winRate">0.0%</div><div class="metric-footnote">WIN / (WIN + LOSS)</div></div>
<div class="card metric metric-closed"><div class="label">Uždaryti sandoriai</div><div class="value blue" id="tradeCount">0</div><div class="metric-footnote">Visi uždaryti sandoriai</div></div>
</section>
<section class="dashboard-grid" id="dashboardGrid">
<div class="card chartcard dash-panel" data-panel="market" style="--span:6;--rows:14"><div class="market-chart-layout no-position" id="marketChartLayout"><div id="chartPositionOverlay" class="chart-position-overlay empty"></div><div class="market-chart-main"><div class="cardhead market-cardhead"><div class="tabs"><select id="chartSymbolSelect" aria-label="Pasirinkti grafiko valiutą" title="Pasirink grafiko valiutą iš sąrašo" style="width:210px;max-width:250px;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:#0d1929;color:var(--text);font-weight:750"><option value="">Įkeliamos rinkos…</option></select><button data-interval="5m">5m</button><button class="selected" data-interval="15m">15m</button><button data-interval="1h">1h</button><button data-interval="4h">4h</button><button data-interval="1d">1d</button><button type="button" class="selected" id="hullToggle" aria-pressed="true" title="Hull Suite">HULL</button><button type="button" class="selected" id="atToggle" aria-pressed="true" title="AlphaTrend">AT</button><button type="button" class="selected" id="stToggle" aria-pressed="true" title="Supertrend · HL2 · Wilder ATR 10 × 3 · tik uždarytos žvakės">ST 10 × 3</button><span id="marketWsStatus" class="market-ws-status connecting" title="Bybit Linear viešo WebSocket būsena">WS CONNECTING</span></div><button class="panel-grip" title="Tempti skydelį">⠿</button></div><div class="chart-wrap"><div id="marketChart" class="chart"></div><div id="indicatorLegend" role="status" aria-live="polite"><span id="hullLegend" hidden></span><span id="atLegend" hidden></span><span id="stLegend" hidden></span></div><div id="marketChartTimeAxis" class="market-chart-time-axis" aria-label="Grafiko laiko ašis"></div></div><div id="tradeLineLegend" class="chart-legend"></div></div></div><div class="resize-y-grip" title="Tempti apatinį kraštą – keisti aukštį"></div><div class="resize-grip" title="Keisti plotį ir aukštį"></div></div>
<div class="card chartcard dash-panel" id="positions-card" data-panel="positions" style="--span:6;--rows:21"><div class="cardhead"><div class="cardtitle">▣ Aktyvūs sandoriai <span class="position-count" id="activePositionsCount">[0/8]</span></div><span class="green" id="unrealized">+0.00 USDT</span><button class="panel-grip" title="Tempti skydelį">⠿</button></div><div class="tablewrap active-trades-scroll"><table><thead><tr><th>Veiksmas</th><th data-sort-key="symbol">Valiuta <span class="sort-indicator">↕</span></th><th data-sort-key="margin">MARGIN <span class="sort-indicator">↕</span></th><th data-sort-key="margin_equity">MARGIN / Equity <span class="sort-indicator">↕</span></th><th data-sort-key="net_pnl">Grynasis P/L <span class="sort-indicator">↕</span></th><th data-sort-key="roi">ROI / MARGIN <span class="sort-indicator">↕</span></th><th data-sort-key="direction">Kryptis <span class="sort-indicator">↕</span></th><th data-sort-key="qty">Dydis <span class="sort-indicator">↕</span></th><th data-sort-key="entry">Entry <span class="sort-indicator">↕</span></th><th data-sort-key="leverage">Svertas <span class="sort-indicator">↕</span></th><th data-sort-key="liquidation_price">Likvidacija <span class="sort-indicator">↕</span></th><th data-sort-key="gross_pnl">Bruto P/L <span class="sort-indicator">↕</span></th><th data-sort-key="estimated_fees">Mokesčiai <span class="sort-indicator">↕</span></th><th data-sort-key="stop">SL <span class="sort-indicator">↕</span></th><th data-sort-key="target">TP <span class="sort-indicator">↕</span></th></tr></thead><tbody id="positions"></tbody></table></div><div class="empty" id="noPositions">Nėra atidarytų pozicijų</div><div class="resize-y-grip" title="Tempti apatinį kraštą – keisti aukštį"></div><div class="resize-grip" title="Keisti plotį ir aukštį"></div></div>
<div class="card tablecard dash-panel" data-panel="ai" style="--span:6;--rows:32">
 <div class="cardhead"><div class="cardtitle">Live analize</div><button class="panel-grip" title="Tempti skydelį">⠿</button></div>
 <div class="live-hull-tools">
  <input id="liveSymbolFilter" type="search" aria-label="Filtruoti pagal simbolį" placeholder="Rinka, pvz. XRP">
  <select id="liveResultFilter" aria-label="Filtruoti rinkas"><option value="all">Visos rinkos</option><option value="new">Nauji patvirtinimai</option><option value="rejected">Atmestos žymos</option><option value="open">Atviros pozicijos</option></select>
  <span id="decisionCount"></span>
  <span id="liveEngine" class="live-engine" role="status"></span>
 </div>
 <div class="live-hint"><b>BUY / SELL</b> – paskutinė žyma · <span style="color:#ffd36b">◷</span> – žvakės duomenys vėluoja · <b>—</b> – nėra įrašo · Supertrend rodo kryptį, paryškinta žyma – naujas posūkis. Tik stebėjimui.</div>
 <div class="tablewrap live-decisions-tablewrap">
  <table class="compact-table"><thead><tr>
   <th aria-sort="descending"><button type="button" id="liveTimeSort" title="Rūšiuoti pagal viršutinį 5m analizės laiką (Lietuvos laiku)">Analizės laikas</button></th><th>Rinka</th><th title="Paskutinės nuskaitytos žvakės uždarymas Lietuvos laiku">Žvakė</th><th style="text-align:right" title="Žvakės uždarymo kaina">Kaina</th>
   <th>HULL</th><th title="Paskutinė žyma ir jos laikas Lietuvos laiku">AlphaTrend</th><th title="Kryptis ir posūkiai užsidarius žvakei · tik stebėjimui">Supertrend</th><th>PAPER sprendimas</th>
  </tr></thead><tbody id="decisions"><tr><td colspan="8">Laukiama indikatorių duomenų…</td></tr></tbody></table>
 </div>
 <div class="resize-y-grip" title="Tempti apatinį kraštą – keisti aukštį"></div><div class="resize-grip" title="Keisti plotį ir aukštį"></div>
</div>

<div class="card chartcard dash-panel" data-panel="equity" style="--span:6;--rows:10"><div class="cardhead"><div class="cardtitle">⌁ Kapitalo kreivė</div><div class="equity-ranges"><button type="button" data-equity-range="15m">15m</button><button type="button" data-equity-range="1h">1h</button><button type="button" data-equity-range="4h">4h</button><button type="button" data-equity-range="1d">1d</button><button type="button" data-equity-range="7d">7d</button><button type="button" data-equity-range="1m" title="30 dienų">1m</button><button type="button" data-equity-range="ALL" class="active">ALL</button></div><button class="panel-grip" title="Tempti skydelį">⠿</button></div><div id="equityChart" class="capitalchart"></div><div id="equityChartTimeAxis" class="equity-chart-time-axis" aria-label="Kapitalo kreivės datos ir laikas"></div><div class="chartinfo chart-range-info" id="equityRangeInfo">Kapitalo istorija įkeliama…</div><div class="resize-y-grip" title="Tempti apatinį kraštą – keisti aukštį"></div><div class="resize-grip" title="Keisti plotį ir aukštį"></div></div>
</section>
<div class="footnote">Duomenų bazė: <span id="dbpath">—</span> · Rinkos kainos: Bybit V5 Linear USDT Perpetual (Last / Mark atskirai) · Tik PAPER trading · isolated simuliacija</div>
</div>

<section id="marketsView" class="page">
<div class="card tablecard" style="margin-bottom:12px">
 <div class="cardhead"><div><div class="cardtitle">⚙ Trade nustatymai</div>
 <div class="analysis-note">Bendras PAPER portfelis. Nustatymus ir poras keisk PAUZAVĘS naujus įėjimus; po pakeitimų spausk „Paleisti / pritaikyti“.</div></div></div>
 <div class="market-grid" style="grid-template-columns:repeat(auto-fit,minmax(180px,1fr))">
  <label class="market-option" style="display:block"><small>Bendras įneštas kapitalas (USDT)</small><input id="cfgCapital" type="number" min="50" max="100000" step="10" value="200" style="display:block;width:100%;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text)"></label>
  <label class="market-option" style="display:block"><small>MARGIN</small><input id="cfgMarginPct" type="number" min="0.5" max="100" step="0.5" value="5" style="display:block;width:100%;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text)"></label>
  <label class="market-option" style="display:block"><small>Svertas (1×–10×)</small><select id="cfgLeverage" style="display:block;width:100%;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text)"><option>1</option><option>2</option><option>3</option><option>4</option><option>5</option><option>7</option><option selected>10</option></select></label>
  <label class="market-option" style="display:block"><small>Maks. atvirų pozicijų skaičius</small><input id="cfgMaxOpenPositions" type="number" min="1" max="50" step="1" value="8" style="display:block;width:100%;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text)"></label>
 </div>
 <div class="analysis-note" id="settingsPreview" style="margin-top:10px">MARGIN skaičiuojamas nuo dabartinio Equity; pozicijos nominalas = MARGIN × svertas.</div>
 <div class="analysis-note" style="margin-top:8px">MARGIN = tavo % × DABARTINIS Equity (pradinis įnašas + realizuotas rezultatas + atvirų pozicijų nerealizuotas P/L, atėmus numatomą uždarymo mokestį). Pozicijos nominalas = MARGIN × svertas. Ši suma reiškia VISUS iki šiol įneštus pinigus. Padidinus, pvz. 200 → 300, sistema įskaitys papildomus +100 USDT į laisvą portfelio cash. Atviros pozicijos ir jau uždirbtas / prarastas P/L nebus resetinami. Mažinimas / pinigų išėmimas per šį lauką negalimas.</div>
 <div class="actions" style="margin-top:12px"><button type="button" class="primary" id="saveSettings">Išsaugoti nustatymus</button><span id="settingsMessage" class="analysis-note" aria-live="polite"></span></div>
</div>

<div class="card tablecard" style="margin-bottom:12px">
 <div class="cardhead"><div><div class="cardtitle">◈ Hull + AlphaTrend PAPER nustatymai</div>
  <div class="analysis-note">HULL 5m / 15m signalai atidaro pozicijas pagrindiniame bendrame PAPER portfelyje. 0 rinkų limitas reiškia visas patikrintas Bybit USDT perpetual rinkas. Pilni skenavimai derinami prie užsidariusių žvakių; 15m fazė atskirta nuo 5m, o ilgesnis minimalus intervalas gali sumažinti skenavimo dažnį.</div></div>
  <span class="strategy-status waiting" id="hullConfigEngineState">Tik PAPER</span>
 </div>
 <div id="hullConfigFields"><div class="analysis-note">Kraunami HULL nustatymai…</div></div>
 <div class="analysis-note" style="margin-top:10px">HMA / AlphaTrend ir įėjimo filtrai taikomi naujiems signalams. Stop ATR, dydžio ir portfelio ribos taikomos naujiems įėjimams; trailing ATR, laiko limitas, mokesčiai ir praslydimas gali paveikti atvirų HULL pozicijų valdymą nuo kitos žvakės. Pakeitimams būtina pristabdyti naujus įėjimus. HULL pozicijos ir jų aktyvūs SL / TP rodomi bendroje „Aktyvūs sandoriai“ ir sandorių istorijos lentelėje.</div>
 <div class="actions" style="margin-top:12px"><button type="button" class="primary" id="saveHullConfig">Išsaugoti HULL nustatymus</button><span id="hullConfigMessage" class="analysis-note" aria-live="polite"></span></div>
</div>

<div class="card tablecard">
 <div class="cardhead"><div><div class="cardtitle">◈ Aktyvios prekybos valiutos</div>
 <div class="analysis-note">Pasirink, kurias Bybit USDT Linear Perpetual poras botas analizuos. Pakeitimus galima išsaugoti PAUZAVUS naujus įėjimus; paleidus botą jie bus pritaikyti.</div></div>
 <span class="muted" id="selectedCount">2 pasirinktos</span></div>
 <div class="actions" style="margin:12px 0 8px;align-items:center">
  <label class="market-option" style="display:flex;align-items:center;gap:9px;min-width:280px"><input type="checkbox" id="scanAllMarkets" checked><span><strong>Analizuoti visas tinkamas rinkas</strong><small>Rekomenduojama · 8 pozicijų limitas riboja tik atidarymą</small></span></label>
 </div>
 <div class="analysis-note" style="margin-bottom:12px">Botas analizuoja visas aktyvias kripto USDT perpetual poras 15m / 1h / 4h intervalais. Kai pasiektas atvirų pozicijų limitas, analizė tęsiama, o nauji įėjimai pažymimi „Blocked: Max opened trades“.</div>
 <div class="actions" style="margin:12px 0 16px">
  <button type="button" id="selectAllMarkets">Pažymėti visas</button>
  <button type="button" id="selectDefaultMarkets">Tik BTC + XRP</button>
  <button type="button" class="primary" id="saveMarkets">Išsaugoti pasirinkimą</button>
 </div>
 <div id="marketSelection" class="market-grid"></div>
 <div id="marketSaveMessage" class="analysis-note" aria-live="polite" style="margin-top:12px"></div>
 <div class="analysis-note" style="margin-top:12px">Visos pasirinktos poros naudoja vieną bendrą virtualų portfelį. Kapitalas nėra dauginamas iš pasirinktų valiutų skaičiaus.</div>
</div>
</section>
<section id="strategiesView" class="page">
 <div class="card tablecard strategy-intro">
  <div class="cardhead">
   <div><div class="cardtitle">◈ Strategijų rezultatai pagal versijas</div>
    <div class="analysis-note">Viena aiški lentelė kiekvienai versijai: rezultatai nuo pirmųjų istorinių duomenų, nuolatinis PAPER stebėjimas ir atskirų išėjimo scenarijų palyginimas.</div>
   </div>
   <span class="strategy-auto-pill" id="strategyAutoStatus">● AUTOMATINIS STEBĖJIMAS</span>
  </div>
  <div class="analysis-note"><b>Pagrindinis PAPER botas:</b> nauji sandoriai naudoja esamą Legacy SL/TP valdymą; 3-stage BE + trailing naujiems įėjimams išjungtas. Išsaugotos senos pozicijos su 3-stage politika toliau valdomos pagal jų įrašytą politiką. HULL 5m / 15m sandoriai taip pat patenka į bendrą portfelį ir rodomi „Aktyvūs sandoriai“ bei sandorių istorijoje.</div>
  <div class="analysis-note" id="strategyAutoMeta">Istorija perskaičiuojama automatiškai aptikus naujus įrašus, Forward PAPER atnaujinamas po kiekvienos apdorotos 15 min. žvakės, o puslapis pats atsinaujina.</div>
  <div class="strategy-kpis" id="strategyKpis"><div class="strategy-kpi"><small>Unikalios strategijos</small><b>—</b></div><div class="strategy-kpi"><small>Istorijos signalai</small><b>—</b></div><div class="strategy-kpi"><small>PAPER uždarytos pozicijos</small><b>—</b></div><div class="strategy-kpi"><small>Strategijų PAPER P/L</small><b>—</b></div><div class="strategy-kpi"><small>Pagrindinio boto sandoriai</small><b>—</b></div><div class="strategy-kpi"><small>Pagrindinio boto P/L</small><b>—</b></div></div>
 </div>
 <div id="strategyVersionGroups"><div class="card tablecard"><div class="analysis-note">Kraunama versijų ir strategijų testų istorija…</div></div></div>
</section>
<section id="analysisView" class="page">
 <div class="card tablecard analysis-head">
  <div class="cardhead"><div><div class="cardtitle">⌁ Vieninga AI rinkų analizė</div><div class="analysis-note">Vienas įrašas kiekvienai rinkai: AI / LOCAL sprendimas, LONG ir SHORT LENS patvirtinimai, 15m / 1h / 4h kryptys ir pagrindinės atmetimo priežastys. Paspausk eilutę, kad atidarytum bendrą detalų tos valiutos vertinimą.</div></div><span class="muted" id="analysisCount">0 rinkų</span></div>
  <div class="analysis-note" id="lensReviewMeta">Laukiama analizės duomenų…</div>
  <div class="ai-lens-summary" id="signalLensSummary"><div class="ai-lens-summary-empty">Kraunami penkių filtrų rezultatai…</div></div>
  <div class="tablewrap ai-unified-tablewrap"><table class="strategy-table"><thead><tr><th>Laikas</th><th>Rinka</th><th>Šaltinis</th><th>Sprendimas</th><th>Pasitikėjimas</th><th>Kaina</th><th>Būsena</th><th>LONG LENS</th><th>SHORT LENS</th><th>15m / 1h / 4h</th><th>Analizė / priežastis</th></tr></thead><tbody id="fullDecisions"><tr><td colspan="11">Laukiama pirmo analizės ciklo…</td></tr></tbody></table></div>
  <details class="analysis-entry-analysis" id="analysisEntryAnalysis" style="margin-top:12px">
   <summary><span>Išsami pasirinktos valiutos analizė · 15m / 1h / 4h</span><small data-analysis-fold-label>Paspausk rinkos eilutę arba įvesk simbolį</small></summary>
   <div class="shared-analysis-picker"><input id="analysisSymbolInput" type="text" placeholder="BTCUSDT" autocomplete="off" aria-label="Valiutos simbolis"><button type="button" class="primary" id="analysisSymbolLoad">Analizuoti</button></div>
   <div id="analysisSharedPanel"><div class="muted">Paspausk rinkos eilutę arba įvesk simbolį.</div></div>
  </details>
 </div>
 <div class="card tablecard trade-intel-panel">
  <div class="cardhead"><div><div class="cardtitle">Prekybos diagnostika · įėjimai, MAE/MFE, režimai ir rizika</div><div class="analysis-note">Vietiniai deterministiniai specialistai. Balas yra paaiškinamas reitingas, ne laimėjimo tikimybė. Senų sandorių rodikliai nerodomi, jei trūksta duomenų.</div></div><span class="muted" id="tradeIntelUpdated">Kraunama…</span></div>
  <div class="trade-intel-kpis" id="tradeIntelKpis"><div class="trade-intel-kpi"><small>Uždaryti sandoriai</small><b>—</b></div><div class="trade-intel-kpi"><small>Grynasis P/L</small><b>—</b></div><div class="trade-intel-kpi"><small>Win Rate</small><b>—</b></div><div class="trade-intel-kpi"><small>Profit Factor</small><b>—</b></div><div class="trade-intel-kpi"><small>MAE/MFE duomenys</small><b>—</b></div><div class="trade-intel-kpi"><small>Atvira stop rizika</small><b>—</b></div></div>
  <div class="trade-intel-grid">
   <div><h4>SHORT RSI įėjimo grupės</h4><div class="tablewrap"><table class="strategy-table"><thead><tr><th>RSI</th><th>Sandoriai</th><th>WR</th><th>PF</th><th>Net P/L</th></tr></thead><tbody id="tradeIntelRsi"><tr><td colspan="5">Laukiama…</td></tr></tbody></table></div><div class="analysis-note" id="tradeIntelRsiSource">Istorinių RSI šaltinis bus parodytas atnaujinus ataskaitą.</div></div>
   <div><h4>Įėjimo ADX grupės · LONG / SHORT</h4><div class="tablewrap"><table class="strategy-table"><thead><tr><th>Kryptis · ADX</th><th>Sandoriai</th><th>WR</th><th>PF</th><th>Net P/L</th></tr></thead><tbody id="tradeIntelAdx"><tr><td colspan="5">Laukiama…</td></tr></tbody></table></div><div class="analysis-note" id="tradeIntelAdxSource">ADX šaltinis bus parodytas atnaujinus ataskaitą.</div></div>
   <div><h4>Pelningumas pagal rinkos režimą</h4><div class="tablewrap"><table class="strategy-table"><thead><tr><th>Režimas</th><th>Sandoriai</th><th>WR</th><th>PF</th><th>Net P/L</th></tr></thead><tbody id="tradeIntelRegime"><tr><td colspan="5">Laukiama…</td></tr></tbody></table></div></div>
   <div><h4>Įėjimo kokybės grupės</h4><div class="tablewrap"><table class="strategy-table"><thead><tr><th>Balas</th><th>Sandoriai</th><th>WR</th><th>PF</th><th>Net P/L</th></tr></thead><tbody id="tradeIntelQuality"><tr><td colspan="5">Laukiama…</td></tr></tbody></table></div></div>
   <div><h4>Nuoseklus OUT-OF-SAMPLE stebėjimas</h4><div id="tradeIntelWalkForward" class="trade-intel-wf">Laukiama pakankamos imties…</div></div>
  </div>
  <div class="trade-intel-agents" id="tradeIntelAgents"></div>
  <div class="analysis-note" id="tradeIntelMethod">MAE/MFE kaupiami iš nuo atnaujinimo momento surinktų 15m OHLC žvakių. Senų sandorių intrabar istorija nebus išgalvota.</div>
 </div>
</section>

<section id="monitoringView" class="page">
 <div class="card tablecard monitoring-head">
  <div class="cardhead">
   <div><div class="cardtitle">▥ Sistemos monitoringas</div><div class="analysis-note">Faktiniai Linux /proc matavimai. Boto procesas atskirtas nuo Dashboard proceso ir visos sistemos.</div></div>
   <div class="actions"><span class="monitor-live-badge" id="monitorLiveBadge">RENKAMI DUOMENYS</span><button type="button" id="monitorRefreshBtn">Atnaujinti</button></div>
  </div>
  <div class="monitor-meta" id="monitorMeta">Matavimai kas 15 s · saugomi 30 dienų · istorija nepriklauso nuo atidaryto puslapio.</div>
 </div>
 <div class="monitor-kpis">
  <div class="card metric"><div class="label">Boto CPU · % vieno vCPU</div><div class="value" id="monBotCpu">—</div><div class="metric-footnote" id="monBotCpuSub">Dabartinis matavimas</div></div>
  <div class="card metric"><div class="label">Boto RAM · RSS</div><div class="value" id="monBotRam">—</div><div class="metric-footnote" id="monBotRamSub">Dabartinis matavimas</div></div>
  <div class="card metric"><div class="label">Dashboard RAM · RSS</div><div class="value" id="monDashRam">—</div><div class="metric-footnote">Flask / grafiko serveris</div></div>
  <div class="card metric"><div class="label">Boto + Dashboard RAM</div><div class="value" id="monCombinedRam">—</div><div class="metric-footnote" id="monCombinedRamSub">Procesų suma</div></div>
  <div class="card metric"><div class="label">Host RAM naudojimas</div><div class="value" id="monHostRam">—</div><div class="metric-footnote" id="monHostRamSub">Visa Lenovo sistema</div></div>
  <div class="card metric"><div class="label">Host CPU</div><div class="value" id="monHostCpu">—</div><div class="metric-footnote" id="monHostCpuSub">Visos sistemos apkrova</div></div>
 </div>
 <div class="monitor-grid">
  <div class="card tablecard">
   <div class="cardhead"><div><div class="cardtitle">CPU apkrova</div><div class="analysis-note">Boto CPU rodomas % vieno loginio CPU branduolio. Gali viršyti 100 %, jei procesas naudoja kelis branduolius.</div></div><div class="monitor-range"><button data-monitor-hours="1">1h</button><button data-monitor-hours="6">6h</button><button class="active" data-monitor-hours="24">24h</button><button data-monitor-hours="168">7d</button></div></div>
   <canvas id="monitorCpuChart" class="monitor-chart" aria-label="CPU apkrovos istorija"></canvas>
   <div class="monitor-legend"><span class="legend-bot">● Botas</span><span class="legend-dashboard">● Dashboard</span><span class="legend-total">● Botas + Dashboard</span></div>
  </div>
  <div class="card tablecard">
   <div class="cardhead"><div><div class="cardtitle">RAM naudojimas</div><div class="analysis-note">RSS – realiai rezidentinė proceso atmintis. VPS įvertinimui svarbus boto ir Dashboard pikas kartu su OS rezervu.</div></div></div>
   <canvas id="monitorRamChart" class="monitor-chart" aria-label="RAM naudojimo istorija"></canvas>
   <div class="monitor-legend"><span class="legend-bot">● Botas</span><span class="legend-dashboard">● Dashboard</span><span class="legend-total">● Procesų suma</span></div>
  </div>
 </div>
 <div class="monitor-grid monitor-lower">
  <div class="card tablecard">
   <div class="cardtitle">VPS talpos įvertinimas</div>
   <div class="monitor-fit" id="monitorVpsFit"><b>RENKAMI DUOMENYS</b><span>Reikia bent 15 minučių matavimų.</span></div>
   <div class="monitor-stat-grid">
    <div><small>Boto + Dashboard CPU p95 · 24h</small><b id="monCpuP95">—</b></div>
    <div><small>Boto CPU pikas · 24h</small><b id="monCpuPeak">—</b></div>
    <div><small>Boto RAM pikas · 24h</small><b id="monBotRamPeak">—</b></div>
    <div><small>Procesų RAM pikas · 24h</small><b id="monCombinedPeak">—</b></div>
    <div><small>Matavimų kiekis</small><b id="monSamples">—</b></div>
    <div><small>Matavimo laikotarpis</small><b id="monPeriod">—</b></div>
   </div>
   <div class="analysis-note">1 vCPU / 2 GB rekomendacija yra preliminari, ne garantija. VPS CPU sparta ir OS rezervas gali skirtis nuo Lenovo. Sprendimą priimk po 48–72 val. pilno skenavimo.</div>
  </div>
  <div class="card tablecard">
   <div class="cardtitle">Procesai ir skenavimas</div>
   <div class="monitor-process-list">
    <div><span>Bot PID</span><b id="monBotPid">—</b></div><div><span>Bot threads / FD</span><b id="monBotThreads">—</b></div>
    <div><span>Dashboard PID</span><b id="monDashPid">—</b></div><div><span>Dashboard threads / FD</span><b id="monDashThreads">—</b></div>
    <div><span>Bot uptime</span><b id="monBotUptime">—</b></div><div><span>Dashboard uptime</span><b id="monDashUptime">—</b></div>
    <div><span>Disk laisva / visas</span><b id="monDiskSpace">—</b></div><div><span>Trading DB dydis</span><b id="monDbSize">—</b></div>
    <div><span>Bot I/O · skaitymas / rašymas</span><b id="monBotIo">—</b></div><div><span>Scanner workers / batch</span><b id="monWorkers">—</b></div>
    <div><span>Paskutinio skenavimo laikas</span><b id="monScanAt">—</b></div><div><span>Patikrintos rinkos</span><b id="monScanned">—</b></div>
    <div><span>Skenavimo trukmė</span><b id="monScanDuration">—</b></div><div><span>API vėlavimas / klaidos</span><b id="monApi">Nematuojama</b></div>
   </div>
  </div>
 </div>
 <div class="card tablecard">
  <div class="cardhead"><div><div class="cardtitle">Naujausi matavimai</div><div class="analysis-note">Paskutiniai 20 15 sekundžių matavimų.</div></div><span class="muted" id="monitorDbInfo">Istorija saugoma atskirai nuo prekybos DB.</span></div>
  <div class="tablewrap monitor-table-wrap"><table class="strategy-table"><thead><tr><th>Laikas</th><th>Bot CPU</th><th>Bot RAM</th><th>Dashboard RAM</th><th>Host CPU</th><th>Host RAM</th><th>Scanner</th></tr></thead><tbody id="monitorRecent"><tr><td colspan="7">Laukiama matavimų…</td></tr></tbody></table></div>
 </div>
</section>

<section id="aiSettingsView" class="page">
<div class="card tablecard" style="margin-bottom:12px">
 <div class="cardhead"><div><div class="cardtitle">⚙ AI analizės nustatymai</div><div class="analysis-note">Nustatymai taikomi kitą kartą paleidus botą. Keitimui pirmiausia sustabdyk botą.</div></div></div>
 <div class="market-grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr));margin-bottom:12px">
  <label class="market-option" style="display:block"><small>Prekybos strategijos režimas</small>
   <select id="tradingMode" class="ai-input" style="width:100%;padding:10px">
    <option value="LOCAL">LOCAL – tik vietinė strategija</option>
    <option value="HYBRID">HYBRID – LOCAL signalai + AI atrinktų galimybių patikra</option>
    <option value="AI">AI – AI analizė + LOCAL filtrai ir rizikos kontrolė</option>
   </select>
  </label>
</div>
<div class="market-grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">
  <label class="market-option"><input id="aiEnabled" type="checkbox" checked><span><strong>Įjungti OpenAI analizę</strong><small>Jei išjungta, botas naudos tik vietinius filtrus.</small></span></label>
  <label class="market-option"><input id="aiManagePositions" type="checkbox" checked><span><strong>AI atvirų pozicijų valdymas</strong><small>AI gali siūlyti SL/TP korekcijas ir EXIT.</small></span></label>
  <label class="market-option" style="display:block"><small>Dienos išlaidų limitas (USD)</small><input id="aiDailyBudget" type="number" min="0" max="3" step="0.05" value="3.00" class="ai-input"></label>
  <label class="market-option" style="display:block"><small>Viso laikotarpio išlaidų limitas (USD)</small><input id="aiLifetimeBudget" type="number" min="0" max="5" step="0.10" value="4.50" class="ai-input"></label>
  <label class="market-option" style="display:block"><small>Maks. atsakymo ilgis (tokenai)</small><input id="aiMaxTokens" type="number" min="150" max="2000" step="50" value="650" class="ai-input"></label>
  <label class="market-option" style="display:block"><small>Maks. AI užklausų per valandą</small><input id="aiCallsHour" type="number" min="1" max="600" step="1" value="30" class="ai-input"></label>
 </div>
 <div class="analysis-note" style="margin-top:12px">Saugikliai: 0 USD išlaidų limitas sustabdo naujas AI užklausas. Vietinė SL/TP apsauga veikia nepriklausomai. Jei AI atvirų pozicijų valdymas išjungtas arba biudžetas pasiektas, AI nebevaldo pozicijų.</div>
 <div class="actions" style="margin-top:12px"><button type="button" class="primary" id="saveAISettings">Išsaugoti AI nustatymus</button><span id="aiSettingsMessage" class="analysis-note" aria-live="polite"></span></div>
</div>
<div class="card tablecard"><div class="cardtitle">OpenAI naudojimas</div><div class="analysis-note">Šie skaičiai yra tik šio boto apskaita pagal jo API atsakymų tokenus ir įdiegtą kainų lentelę. Jie nėra tavo visos OpenAI paskyros sąskaita ar oficialūs paskyros limitai. Tikruosius paskyros limitus tikrink OpenAI Platform → Usage / Limits.</div><div id="aiUsageSummary" class="analysis-note" style="margin-top:12px">Laukiama duomenų…</div><div id="aiBudgetStatus" class="analysis-note" style="margin-top:8px"></div></div>
</section>
<section id="tradesView" class="page">
<div class="card tablecard"><div class="cardhead"><div class="cardtitle">⇄ Sandorių istorija <span class="click-hint">· paspausk sandorį, kad matytum įėjimą/išėjimą grafike</span></div><span class="muted" id="tradeHistoryCount">0 sandorių</span></div>
<div class="tablewrap history-wrap"><table class="history-table"><thead><tr><th>Būsena / trukmė</th><th>Rinka</th><th>Atidarymo data</th><th>Uždarymo data</th><th>Įėjimas</th><th>Last / Exit</th><th>Qty · Svertas · MARGIN</th><th>Grynasis P/L</th><th>Rezultatas R</th><th>SL / TP</th><th>Trailing</th><th>Priežastis</th></tr></thead><tbody id="tradeHistory"></tbody></table></div></div>
</section>
<section id="logsView" class="page">
<div class="card tablecard"><div class="cardhead"><div class="cardtitle">▤ Terminalas</div><span class="muted">Gyvi boto pranešimai</span></div><div class="logbox" id="logs" style="height:65vh">Dashboard paruoštas. Paleisk botą mygtuku „Paleisti“.</div></div>
</section>
</main></div>
<script>
let symbol='BTCUSDT', interval='15m', marketChart, candleSeries, equityChart, equitySeries;
let marketChartViewKey='', marketChartLastTime=0, marketRequestSeq=0, marketChartCandles=[];
let marketChartCursorTime=null;
// One native browser WebSocket multiplexes all dashboard market-data consumers.
let bybitMarketWS=null, bybitWsReconnectTimer=null, bybitWsHeartbeatTimer=null, bybitWsWatchdogTimer=null;
let bybitWsReconnectDelay=1000, bybitWsShouldRun=true, bybitWsLastMessageAt=0, bybitWsReqSeq=0;
let bybitWsActiveTopics=new Set(), bybitTickerCache=new Map();
let tradeDetailLiveContext=null, tradeDetailLiveSeries=null, tradeDetailLiveLastTime=0;
let activePriceLines=[]; let tradeOverlaySeries=[]; let activePositions=[]; let lastMarketPrice=0;
let activePositionSort={key:'symbol',direction:1};
let equityRange='ALL', equityRequestSeq=0, equityLastRefreshAt=0, equityResizeObserver=null, equityResizeRaf=0;
let equityChartRows=[], equityChartCursorTime=null;
function formatChartDate(ts){
 const d=new Date(Number(ts)*1000);
 if(!Number.isFinite(d.getTime())) return '—';
 return d.toLocaleString('lt-LT',{timeZone:'Europe/Vilnius',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'});
}
// Lightweight Charts spaces rows equally. Pad sparse time buckets with
// whitespace (no invented prices) so quiet periods keep their actual width.
function equityTimeline(points,data){
 const start=data.window_start,end=data.window_end,step=data.step;
 if(!points.length||!Number.isInteger(start)||!Number.isInteger(end)||!Number.isInteger(step)||step<1||end<start)return points;
 const rows=[];
 let i=0;
 for(let t=start;t<=end;t+=step){
  const last=Math.min(end,t+step-1);
  const first=i;
  while(i<points.length&&points[i].time<=last)i++;
  const group=points.slice(first,i);
  if(!group.length){
   rows.push({time:t});
   if(last>t)rows.push({time:last});
  }else if(group.length===1&&last>t){
   if(group[0].time-t>last-group[0].time)rows.push({time:t},group[0]);
   else rows.push(group[0],{time:last});
  }else rows.push(...group);
 }
 if(rows[0].time>start)rows.unshift({time:start});
 if(rows[rows.length-1].time<end)rows.push({time:end});
 return rows;
}
function fitEquityTimeline(){
 if(!equityChart||!equityChartRows.length)return;
 const scale=equityChart.timeScale();
 // Leave two pixels for rounding and price-axis width changes.
 const chartWidth=document.getElementById('equityChart').clientWidth;
 const pad=Math.ceil(2*equityChartRows.length/Math.max(100,chartWidth-70));
 if(equityChartRows.length>1)scale.setVisibleLogicalRange({from:-pad,to:equityChartRows.length-1+pad});
 else scale.fitContent();
}
async function loadEquityRange(range, silent=false){
 const allowed=['15m','1h','4h','1d','7d','1m','ALL'];
 equityRange=allowed.includes(range)?range:'ALL';
 const requestId=++equityRequestSeq;
 const label=document.getElementById('equityRangeInfo');
 document.querySelectorAll('[data-equity-range]').forEach(btn=>{
  const active=btn.dataset.equityRange===equityRange;
  btn.classList.toggle('active',active);
  btn.setAttribute('aria-pressed',active?'true':'false');
  btn.disabled=false;
 });
 if(label && !silent) label.textContent=`${equityRange} · Kraunama kapitalo istorija…`;
 equityLastRefreshAt=Date.now();
 try{
  const response=await fetch(`/api/equity-history?range=${encodeURIComponent(equityRange)}`,{cache:'no-store',headers:{'Cache-Control':'no-cache'}});
  const data=await response.json();
  if(!response.ok || data.ok!==true) throw new Error(data.error||`HTTP ${response.status}`);
  if(requestId!==equityRequestSeq) return;
  const points=(Array.isArray(data.points)?data.points:[])
   .map(p=>({time:Math.floor(Number(p.time)),value:Number(p.value)}))
   .filter(p=>Number.isFinite(p.time)&&Number.isFinite(p.value))
   .sort((a,b)=>a.time-b.time);
  // Deduplicate timestamps without inventing timestamps or values.
  const unique=[];
  for(const point of points){
   if(unique.length && unique[unique.length-1].time===point.time) unique[unique.length-1]=point;
   else unique.push(point);
  }
  if(!equitySeries || !equityChart) throw new Error('Kapitalo grafikas dar neinicijuotas.');
  equityChartCursorTime=null;
  equityChartRows=equityTimeline(unique,data);
  equitySeries.setData(equityChartRows);
  equitySeries.setMarkers(unique.length===1?[{time:unique[0].time,position:'inBar',color:'#00d68f',shape:'circle',size:1}]:[]);
  fitEquityTimeline();
  equityChart.priceScale('right').applyOptions({autoScale:true,scaleMargins:{top:0.12,bottom:0.12}});
  if(label){
   if(unique.length>=2){
    const from=data.window_start??unique[0].time,to=data.window_end??unique[unique.length-1].time;
    const history=unique[0].time>from?' · Įrašai nuo '+formatChartDate(unique[0].time):'';
    const name=equityRange==='1m'?'1m (30 d.)':equityRange;
    label.textContent=`${name} · ${formatChartDate(from)} — ${formatChartDate(to)}${history} · ${unique.length.toLocaleString('lt-LT')} taškų`;
   }else if(unique.length===1){
    label.textContent=`${equityRange} · 1 įrašas: ${formatChartDate(unique[0].time)} · ${data.message||'daugiau istorinių taškų nėra'}`;
   }else{
    const last=data.last_snapshot?` Paskutinis DB įrašas: ${formatChartDate(data.last_snapshot.time)} (${Number(data.last_snapshot.value).toFixed(2)} USDT).`:'';
    label.textContent=`${equityRange} · ${data.message||'Duomenų šiame laikotarpyje nėra.'}${last}`;
   }
  }
  requestAnimationFrame(()=>{if(requestId===equityRequestSeq){fitEquityTimeline();renderEquityChartTimeAxis();}});
 }catch(error){
  if(requestId!==equityRequestSeq) return;
  if(label) label.textContent=`${equityRange} · Kapitalo istorijos klaida: ${error.message}`;
  console.error('Equity history load failed:',error);
 }
}
function fmtPrice(v){
 const n=Number(v); if(!Number.isFinite(n)) return '—';
 const digits=n>=1000?2:n>=1?4:n>=0.01?6:8;
 return n.toLocaleString('en-US',{minimumFractionDigits:0,maximumFractionDigits:digits});
}
function clearTradeLines(){
 activePriceLines.forEach(line=>{try{candleSeries.removePriceLine(line)}catch(e){}});
 activePriceLines=[];
 tradeOverlaySeries.forEach(series=>{try{marketChart.removeSeries(series)}catch(e){}});
 tradeOverlaySeries=[];
 document.getElementById('tradeLineLegend').innerHTML='';
}

function renderChartPosition(price){
 const box=document.getElementById('chartPositionOverlay');
 const layout=document.getElementById('marketChartLayout');
 const p=activePositions.find(x=>x.symbol===symbol && Number(x.qty)>0);
 if(!p){box.classList.add('empty');if(layout)layout.classList.add('no-position');box.innerHTML='';return;}
 box.classList.remove('empty');if(layout)layout.classList.remove('no-position');
 const liveQuote=bybitTickerCache.get(String(p.symbol||'').toUpperCase())||{};
 const entry=Number(p.entry)||0, qty=Number(p.qty)||0, last=Number(price)||Number(liveQuote.lastPrice)||Number(p.last_price)||entry, mark=Number(liveQuote.markPrice)||Number(p.mark_price)||0;
 const margin=Number(p.margin)||0, lev=Number(p.leverage)||1, entryFee=Number(p.entry_fee)||0;
 const dir=String(p.direction||'LONG').toUpperCase(), sign=dir==='LONG'?1:-1;
 const notional=qty*entry, feeRate=Number(window.currentFeeRate)||0.00055, pnl=sign*qty*(last-entry)-entryFee-qty*last*feeRate, pct=margin>0?pnl/margin*100:0;
 const stopPrice=Number(p.stop)||0, targetPrice=Number(p.target)||0;
 // Estimates include entry and estimated exit taker fees; funding/slippage may change the final result.
 const slNet=stopPrice>0?sign*qty*(stopPrice-entry)-entryFee-qty*stopPrice*feeRate:NaN;
 const tpNet=targetPrice>0?sign*qty*(targetPrice-entry)-entryFee-qty*targetPrice*feeRate:NaN;
 const capBase=Number(window.currentPortfolioCapital)||200, marginPct=capBase>0?margin/capBase*100:0;
 const cls=pnl>=0?'green':'red', pnlColor=pnl>=0?'#00d68f':'#ff5d73';
 const liqDistance=Number(p.liquidation_distance_pct);
 const liqText=Number.isFinite(liqDistance)?liqDistance.toFixed(2)+'%':'—';
 const tpLabel=targetPrice>0?fmtPrice(targetPrice):'TRAILING ACTIVE';
 const slText=stopPrice>0?fmtPrice(stopPrice):'—';
 const pnlText=(pnl>=0?'+':'')+pnl.toFixed(4)+' USDT';
 const roiText=(pct>=0?'+':'')+pct.toFixed(2)+'%';
 box.innerHTML=`<div class="pos-heading">
   <span class="pos-direction ${dir==='LONG'?'long':'short'}">${dir}</span>
   <span class="pos-symbol">${p.symbol}</span>
   <span class="pos-live">● LIVE</span>
 </div>
 <div class="pos-performance">
   <div class="pos-performance-main"><div class="pos-caption">Nerealizuotas P/L</div><div class="pos-pnl ${cls}">${pnlText}</div></div>
   <div class="pos-roi ${pnl<0?'negative':''}">${roiText}</div>
 </div>
 <div class="pos-grid">
   <div class="pos-stat"><span class="label">Entry</span><span class="value">${fmtPrice(entry)}</span></div>
   <div class="pos-stat"><span class="label">Last</span><span class="value">${fmtPrice(last)}</span></div>
   <div class="pos-stat"><span class="label">Mark</span><span class="value">${mark>0?fmtPrice(mark):'—'}</span></div>
   <div class="pos-stat"><span class="label">Kiekis</span><span class="value">${qty.toFixed(6)}</span></div>
   <div class="pos-stat"><span class="label">Nominalas</span><span class="value">${money(notional)} USDT</span></div>
   <div class="pos-stat"><span class="label">MARGIN · Svertas</span><span class="value">${money(margin)} USDT · ${lev}×</span></div>
   <div class="pos-stat"><span class="label">Aktyvus SL</span><span class="value risk">${slText}</span></div>
   <div class="pos-stat"><span class="label">TP / būsena</span><span class="value good">${tpLabel}</span></div>
   <div class="pos-stat"><span class="label">Likvidacija</span><span class="value risk">${fmtPrice(p.liquidation_price)}</span></div>
   <div class="pos-stat"><span class="label">Atstumas iki LIQ</span><span class="value">${liqText}</span></div>
 </div>
 <div class="pos-footer"><b style="color:#ff8796">SL neto ${Number.isFinite(slNet)?(slNet>=0?'+':'')+slNet.toFixed(3)+' USDT':'—'}</b> &nbsp;·&nbsp; <b style="color:#60e5b3">TP neto ${Number.isFinite(tpNet)?(tpNet>=0?'+':'')+tpNet.toFixed(3)+' USDT':'—'}</b><br>Apytikslis rezultatas po taker mokesčių; funding ir praslydimas neįtraukti.</div>`;
}

function showTradeLines(items){
 clearTradeLines();
 const colors={entry:'#4da3ff',stop:'#ff5d73',target:'#00d68f',exit:'#f5bd4f',liquidation:'#ff9f43'};
 const labels={entry:'ENTRY / Įėjimas',stop:'STOP LOSS',target:'TAKE PROFIT',exit:'EXIT / Išėjimas',liquidation:'LIKVIDACIJA (Mark Price)'};
 const valid=(items||[]).filter(x=>Number.isFinite(Number(x.price))&&Number(x.price)>0);
 for(const item of valid){
  activePriceLines.push(candleSeries.createPriceLine({
   price:Number(item.price),color:colors[item.kind]||'#fff',lineWidth:2,lineStyle:0,
   axisLabelVisible:true,title:labels[item.kind]||item.kind
  }));
 }
 document.getElementById('tradeLineLegend').innerHTML=valid
  .map(x=>`<span><b style="color:${colors[x.kind]||'#fff'}">━ ${labels[x.kind]||x.kind}:</b> ${fmtPrice(x.price)}</span>`).join('');
 if(marketChart&&valid.length){
  // Recalculate the same right-axis used by candlesticks after adding ENTRY/SL/TP lines.
  marketChart.priceScale('right').applyOptions({autoScale:true,mode:0});
 }
}
async function focusTrade(sym, lines, ts){
 symbol=sym; interval='15m';syncBybitSubscriptions();
 document.querySelectorAll('[data-interval]').forEach(x=>x.classList.toggle('selected',x.dataset.interval===interval));
 renderMarketButtons(); await loadMarket();
 showTradeLines(lines);
 if(ts){
  const t=Math.floor(new Date(ts).getTime()/1000);
  if(Number.isFinite(t)) marketChart.timeScale().setVisibleRange({from:t-60*60*24,to:t+60*60*24});
 }
 document.getElementById('dashboardView').scrollIntoView({behavior:'smooth',block:'start'});
}
function money(n){return (Number(n)||0).toFixed(2)}
function levelPnl(level,entry,qty,side){
 const l=Number(level),e=Number(entry),q=Number(qty);
 if(level===null||level===undefined||level===''||!Number.isFinite(l)||!Number.isFinite(e)||!Number.isFinite(q)||q<=0)return '—';
 const value=(String(side||'LONG').toUpperCase()==='SHORT'?(e-l):(l-e))*q;
 const cls=value>=0?'positive':'negative',sign=value>=0?'+':'−';
 return `<span class="${cls}">${sign}${money(Math.abs(value))} USDT</span>`;
}
function levelPct(level,entry,qty,side,margin){
 const l=Number(level),e=Number(entry),q=Number(qty),m=Number(margin);
 if(level===null||level===undefined||level===''||!Number.isFinite(l)||!Number.isFinite(e)||e<=0||!Number.isFinite(q)||q<=0||!Number.isFinite(m)||m<=0)return '—';
 const pnl=(String(side||'LONG').toUpperCase()==='SHORT'?(e-l):(l-e))*q;
 const pct=pnl/m*100;
 const cls=pct>=0?'positive':'negative',sign=pct>=0?'+':'−';
 return `<span class="${cls}">${sign}${Math.abs(pct).toFixed(2)}%</span>`;
}
function riskLevelCell(sl,tp,entry,qty,side,margin){
 return `<div class="risk-cell" title="Procentas – orientacinis rezultatas nuo pozicijos MARGIN; USDT – bruto rezultatas be komisinių ir praslydimo">
 <div class="risk-line"><span>SL ${fmtPrice(sl)}</span><span>(${levelPnl(sl,entry,qty,side)} | ${levelPct(sl,entry,qty,side,margin)})</span></div>
 <div class="risk-line"><span>TP ${fmtPrice(tp)}</span><span>(${levelPnl(tp,entry,qty,side)} | ${levelPct(tp,entry,qty,side,margin)})</span></div></div>`;
}
function fmtTime(s){if(!s)return '—';let d=new Date(s);return isNaN(d)?s:d.toLocaleString('lt-LT',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
function fmtDateTime(s){if(!s)return '—';const d=new Date(s);if(Number.isNaN(d.getTime()))return '—';return d.toLocaleString('lt-LT',{timeZone:'Europe/Vilnius',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});}
function fmtChartCursorTime(value){
 let d=null;
 if(typeof value==='number'&&Number.isFinite(value))d=new Date(value*1000);
 else if(value&&typeof value==='object'&&Number.isFinite(Number(value.year))&&Number.isFinite(Number(value.month))&&Number.isFinite(Number(value.day)))d=new Date(Date.UTC(Number(value.year),Number(value.month)-1,Number(value.day)));
 else if(typeof value==='string')d=new Date(value);
 if(!d||Number.isNaN(d.getTime()))return '—';
 return d.toLocaleString('lt-LT',{timeZone:'Europe/Vilnius',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
}
function chartTimeDate(value){
 if(typeof value==='number'&&Number.isFinite(value))return new Date(value*1000);
 if(value&&typeof value==='object'&&Number.isFinite(Number(value.year))&&Number.isFinite(Number(value.month))&&Number.isFinite(Number(value.day)))return new Date(Date.UTC(Number(value.year),Number(value.month)-1,Number(value.day)));
 if(typeof value==='string'){const d=new Date(value);return Number.isNaN(d.getTime())?null:d;}
 return null;
}
function fmtTradingViewAxisTick(value,tickMarkType){
 const d=chartTimeDate(value); if(!d||Number.isNaN(d.getTime()))return '';
 const parts=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(d);
 const part=k=>(parts.find(p=>p.type===k)||{}).value||'';
 const yy=part('year'),mm=part('month'),dd=part('day'),hh=part('hour'),mi=part('minute');
 // Lightweight Charts v4 TickMarkType: Year=0, Month=1, DayOfMonth=2, Time=3, TimeWithSeconds=4.
 if(tickMarkType===0)return yy;
 if(tickMarkType===1)return `${mm}.${yy.slice(-2)}`;
 if(tickMarkType===2)return `${dd}.${mm}`;
 return `${hh}:${mi}`;
}
function fmtTradingViewCrosshairTime(value){
 const d=chartTimeDate(value); if(!d||Number.isNaN(d.getTime()))return '—';
 const parts=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(d);
 const part=k=>(parts.find(p=>p.type===k)||{}).value||'';
 return `${part('day')}.${part('month')}.${part('year')} ${part('hour')}:${part('minute')}`;
}
function renderMarketChartTimeAxis(){
 const host=document.getElementById('marketChartTimeAxis');
 if(!host||!marketChart||!candleSeries)return;
 const rows=marketChartCandles;
 host.innerHTML='';
 if(!rows.length)return;
 let range=null;
 try{range=marketChart.timeScale().getVisibleLogicalRange();}catch(e){}
 if(!range||!Number.isFinite(range.from)||!Number.isFinite(range.to)||range.to<=range.from){
  range={from:Math.max(0,rows.length-60),to:rows.length-1};
 }
 const width=host.clientWidth||0;
 if(width<80)return;
 const candidates=[];
 const slots=5;
 for(let i=0;i<slots;i++){
  const logical=range.from+(range.to-range.from)*(i/(slots-1));
  const idx=Math.max(0,Math.min(rows.length-1,Math.round(logical)));
  const row=rows[idx];
  if(!row)continue;
  let x=null;
  try{x=marketChart.timeScale().timeToCoordinate(row.time);}catch(e){}
  if(!Number.isFinite(x)||x<0||x>width)continue;
  if(candidates.length&&x-candidates[candidates.length-1].x<64)continue;
  candidates.push({x,time:row.time});
 }
 candidates.forEach((item,i)=>{
  const el=document.createElement('span');el.className='market-time-tick';
  if(item.x<28)el.classList.add('edge-left');else if(item.x>width-28)el.classList.add('edge-right');
  el.style.left=`${Math.max(2,Math.min(width-2,item.x))}px`;
  const d=chartTimeDate(item.time);
  if(d){
   const parts=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(d);
   const get=k=>(parts.find(p=>p.type===k)||{}).value||'';
   el.textContent=`${get('day')}.${get('month')} ${get('hour')}:${get('minute')}`;
  }else el.textContent=fmtTradingViewAxisTick(item.time,3);
  host.appendChild(el);
 });
 if(marketChartCursorTime){
  const x=Number(marketChartCursorTime.x),tm=marketChartCursorTime.time;
  if(Number.isFinite(x)&&x>=0&&x<=width){
   const cursor=document.createElement('span');cursor.className='market-time-cursor';
   cursor.style.left=`${Math.max(30,Math.min(width-30,x))}px`;
   cursor.textContent=fmtTradingViewCrosshairTime(tm);
   host.appendChild(cursor);
  }
 }
}
function renderEquityChartTimeAxis(){
 const host=document.getElementById('equityChartTimeAxis');
 if(!host||!equityChart||!equitySeries)return;
 const rows=equityChartRows||[];
 host.innerHTML='';
 if(!rows.length)return;
 const width=equityChart.timeScale().width()||host.clientWidth||0;
 if(width<100)return;
 const candidates=[];
 const slots=Math.min(5,Math.max(2,Math.floor(width/85)),rows.length);
 for(let i=0;i<slots;i++){
  const idx=Math.round((rows.length-1)*i/Math.max(1,slots-1));
  const row=rows[idx];if(!row)continue;
  let x=null;
  try{x=equityChart.timeScale().timeToCoordinate(row.time);}catch(e){}
  if(!Number.isFinite(x))x=width*(i/Math.max(1,slots-1));
  if(x< -1||x>width+1)continue;
  if(candidates.length&&x-candidates[candidates.length-1].x<76)continue;
  candidates.push({x,time:row.time});
 }
 candidates.forEach(item=>{
  const el=document.createElement('span');el.className='equity-time-tick';
  if(item.x<30)el.classList.add('edge-left');else if(item.x>width-30)el.classList.add('edge-right');
  el.style.left=`${Math.max(2,Math.min(width-2,item.x))}px`;
  const d=chartTimeDate(item.time);
  if(d){
   const parts=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(d);
   const get=k=>(parts.find(p=>p.type===k)||{}).value||'';
   el.textContent=`${get('day')}.${get('month')} ${get('hour')}:${get('minute')}`;
  }else el.textContent=fmtTradingViewAxisTick(item.time,3);
  host.appendChild(el);
 });
 if(equityChartCursorTime){
  const x=Number(equityChartCursorTime.x),tm=equityChartCursorTime.time;
  if(Number.isFinite(x)&&x>=0&&x<=width){
   const cursor=document.createElement('span');cursor.className='equity-time-cursor';
   cursor.style.left=`${Math.max(35,Math.min(width-35,x))}px`;
   cursor.textContent=fmtTradingViewCrosshairTime(tm);host.appendChild(cursor);
  }
 }
}
function attachEquityChartTimeAxis(){
 if(!equityChart||equityChart.__equityTimeAxisAttached)return;
 equityChart.__equityTimeAxisAttached=true;
 try{equityChart.timeScale().subscribeVisibleLogicalRangeChange(()=>renderEquityChartTimeAxis());}catch(e){}
 try{equityChart.subscribeCrosshairMove(param=>{
  if(param&&param.time!==undefined&&param.time!==null&&param.point&&Number.isFinite(param.point.x)){
   equityChartCursorTime={time:param.time,x:param.point.x};
  }else equityChartCursorTime=null;
  renderEquityChartTimeAxis();
 });}catch(e){}
 const host=document.getElementById('equityChart');
 if(host)host.addEventListener('mouseleave',()=>{equityChartCursorTime=null;renderEquityChartTimeAxis();});
}
function attachMarketChartTimeAxis(){
 if(!marketChart||marketChart.__marketTimeAxisAttached)return;
 marketChart.__marketTimeAxisAttached=true;
 try{marketChart.timeScale().subscribeVisibleLogicalRangeChange(()=>renderMarketChartTimeAxis());}catch(e){}
 marketChart.subscribeCrosshairMove(param=>{
  if(param&&param.time!==undefined&&param.time!==null&&param.point&&Number.isFinite(param.point.x)){
   marketChartCursorTime={time:param.time,x:param.point.x};
  }else marketChartCursorTime=null;
  renderMarketChartTimeAxis();
 });
 const host=document.getElementById('marketChart');
 if(host)host.addEventListener('mouseleave',()=>{marketChartCursorTime=null;renderMarketChartTimeAxis();});
}
// All indicator overlays use the closed candles from one market response.
// Trade markers stay on the candlestick series and cannot be replaced here.
const chartLayers={hull:true,at:true,st:true};
let indicatorBars=[],repaintIndicators=null,indicatorRefreshTimer=0,stOptions={};
function updateChartIndicators(bars,settings,hullSettings){
 if(settings){
  stOptions=settings;
  const btn=document.getElementById('stToggle');
  btn.textContent=`ST ${settings.st_period} × ${settings.st_multiplier}`;
  btn.title=`Supertrend · ${settings.st_source} · ${settings.st_change_atr?'Wilder':'SMA'} ATR · tik uždarytos žvakės`;
 }
 if(hullSettings){
  const cfg=hullSettings;
  document.getElementById('hullToggle').title=`HULL · HMA ${cfg.hull_hma_length} × ${cfg.hull_hma_multiplier} · Close`;
  document.getElementById('atToggle').title=`AlphaTrend · periodas ${cfg.hull_alpha_period} · ATR × ${cfg.hull_alpha_multiplier} · MFI`;
 }
 indicatorBars=bars.filter(b=>b.is_closed);
 renderIndicatorLegend();
 repaintIndicators?.();
}
function renderIndicatorLegend(){
 const last=indicatorBars.at(-1),st=last?.supertrend;
 function show(key,visible,text,color){
  const el=document.getElementById(key+'Legend');
  el.hidden=!chartLayers[key]||!visible;
  el.textContent=el.hidden?'':text;
  el.style.color=color;
 }
 show('hull',last?.hull_direction,`HULL ${last?.hull_direction}  ${fmtPrice(last?.hull)}`,
      last?.hull_direction==='UP'?'#45e8cf':last?.hull_direction==='DOWN'?'#ff8baf':'#a6bad1');
 show('at',last?.alpha_trend,`AT ${last?.alpha_last_label||''}  ${fmtPrice(last?.alpha_trend)}`,'#8dc1ff');
 show('st',st,`ST ${st?.direction}  ${fmtPrice(st?.value)}${st?.signal?' · '+st.signal:''}`,
      st?.direction==='UP'?'#23dfa3':'#ff7381');
}
function drawIndicatorLabels(ctx,size,marks,candles){
 ctx.font='bold 10px system-ui';ctx.textAlign='center';ctx.textBaseline='middle';
 const placed=[];
 for(const {x,y,up,color,label} of marks){
  ctx.fillStyle=color;ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fill();
  if(!label)continue;
  const width=Math.ceil(ctx.measureText(label).width)+10;
  const cx=Math.max(width/2+1,Math.min(size.width-width/2-1,x));
  const sign=up?1:-1;
  // Prefer empty space above or below the whole candle cluster under the label.
  const near=candles.filter(c=>Math.abs(cx-c.x)<width/2+5);
  const below=Math.max(y,...near.map(c=>c.low))+14;
  const above=Math.min(y,...near.map(c=>c.high))-14;
  const edge=up?below:above,other=up?above:below;
  let cy;
  for(const candidate of [edge,edge+sign*19,other,other-sign*19,edge+sign*38,y+sign*16,y-sign*16]){
   if(candidate<10||candidate>size.height-10)continue;
   if(placed.some(p=>Math.abs(p.cx-cx)<(p.width+width)/2+2&&Math.abs(p.cy-candidate)<18))continue;
   cy=candidate;break;
  }
  if(cy===undefined)continue;
  placed.push({cx,cy,width});
  ctx.strokeStyle=color;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(cx,cy);ctx.stroke();
  ctx.beginPath();ctx.roundRect(cx-width/2,cy-8,width,16,4);
  ctx.fillStyle=label.startsWith('AT')?(up?'#215ab0':'#a44b14'):(up?'#047954':'#be3048');ctx.fill();
  ctx.fillStyle='#fff';ctx.fillText(label,cx,cy);
 }
}
function drawChartIndicators({context:ctx,mediaSize:size}){
 const scale=marketChart.timeScale(),marks=[],candles=[];
 const priceY=p=>Number.isFinite(p)?candleSeries.priceToCoordinate(p):null;
 ctx.save();ctx.lineJoin='round';ctx.lineCap='round';
 let prev=null;
 for(const bar of indicatorBars){
  const x=scale.timeToCoordinate(bar.time);
  if(x==null){prev=null;continue;}
  if(x>size.width&&prev?.x>size.width)break;
  if(x>=0&&x<=size.width)candles.push({x,high:priceY(bar.high),low:priceY(bar.low)});
  const st=bar.supertrend;
  const point={x,st:st?.direction};
  if(chartLayers.st&&st){
   point.level=priceY(st.value);
   point.mid=priceY((bar.open+bar.high+bar.low+bar.close)/4);
  }
  if(chartLayers.hull){point.hull=priceY(bar.hull);point.lag=priceY(bar.hull_lag);}
  if(chartLayers.at){point.alpha=priceY(bar.alpha_trend);point.alphaLag=priceY(bar.alpha_lag);}
  function line(key,color,width){
   if(prev?.[key]==null||point[key]==null)return;
   ctx.beginPath();ctx.moveTo(prev.x,prev[key]);ctx.lineTo(x,point[key]);
   ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
  }
  function band(a,b,color){
   if(prev?.[a]==null||prev[b]==null||point[a]==null||point[b]==null)return;
   ctx.beginPath();ctx.moveTo(prev.x,prev[a]);ctx.lineTo(x,point[a]);
   ctx.lineTo(x,point[b]);ctx.lineTo(prev.x,prev[b]);ctx.closePath();
   ctx.fillStyle=color;ctx.fill();
  }
  if(x>=0&&chartLayers.st&&st){
   const up=st.direction==='UP',color=up?'#00ce8c':'#ff5269';
   if(prev?.st===st.direction){
    if(stOptions.st_highlight!==false)band('mid','level',up?'#00ce8c1f':'#ff52691f');
    line('level',color,1.8);
   }
   if(st.signal&&x<=size.width&&point.level!=null)
    marks.push({x,y:point.level,up,color,label:stOptions.st_show_signals===false?'':'ST '+st.signal});
  }
  if(x>=0&&chartLayers.hull){
   const color=bar.hull_direction==='UP'?'#37e7cc':bar.hull_direction==='DOWN'?'#ff80a6':'#a6bad1';
   band('hull','lag',color+'55');line('lag',color+'ad',1);line('hull',color,2);
  }
  if(x>=0&&chartLayers.at){
   band('alpha','alphaLag',bar.alpha_trend>bar.alpha_lag?'#559fff38':'#fdb44b38');
   line('alphaLag','#ffb74f',1.25);line('alpha','#619fff',2);
   if(bar.alpha_signal&&x<=size.width&&point.alpha!=null){
    const up=bar.alpha_signal==='BUY';
    marks.push({x,y:point.alpha,up,color:up?'#619fff':'#ffb74f',label:'AT '+bar.alpha_signal});
   }
  }
  prev=point;
 }
 drawIndicatorLabels(ctx,size,marks,candles);
 ctx.restore();
}
function attachChartIndicators(){
 const painter={draw(target){
  if(indicatorBars.length&&Object.values(chartLayers).some(Boolean))target.useMediaCoordinateSpace(drawChartIndicators);
 }};
 const views=[{renderer:()=>painter}];
 candleSeries.attachPrimitive({
  attached({requestUpdate}){repaintIndicators=requestUpdate;},
  paneViews(){return views;},
  autoscaleInfo(from,to){
   let minValue=Infinity,maxValue=-Infinity;
   const scale=marketChart.timeScale();
   function include(value){
    if(!Number.isFinite(value))return;
    minValue=Math.min(minValue,value);maxValue=Math.max(maxValue,value);
   }
   for(const b of indicatorBars){
    const x=scale.timeToCoordinate(b.time);
    if(x==null)continue;
    const index=scale.coordinateToLogical(x);
    if(index==null||index<from||index>to)continue;
    if(chartLayers.st)include(b.supertrend?.value);
    if(chartLayers.hull){include(b.hull);include(b.hull_lag);}
    if(chartLayers.at){include(b.alpha_trend);include(b.alpha_lag);}
   }
   return minValue<=maxValue?{priceRange:{minValue,maxValue}}:null;
  }
 });
 for(const key of Object.keys(chartLayers)){
  const button=document.getElementById(key+'Toggle');
  const storageKey='chart.indicator.'+key;
  try{chartLayers[key]=localStorage.getItem(storageKey)!=='off';}catch{}
  function sync(){
   button.classList.toggle('selected',chartLayers[key]);
   button.setAttribute('aria-pressed',String(chartLayers[key]));
  }
  sync();
  button.addEventListener('click',()=>{
   chartLayers[key]=!chartLayers[key];sync();
   try{localStorage.setItem(storageKey,chartLayers[key]?'on':'off');}catch{}
   renderIndicatorLegend();repaintIndicators?.();
  });
 }
}
function refreshIndicatorsAfterClose(){
 const key=marketChartViewKey,seq=marketRequestSeq;
 clearTimeout(indicatorRefreshTimer);
 indicatorRefreshTimer=setTimeout(async()=>{
  if(!key||key!==marketChartViewKey||seq!==marketRequestSeq)return;
  try{
   const r=await fetch(`/api/market?symbol=${encodeURIComponent(symbol)}&interval=${encodeURIComponent(interval)}`,{cache:'no-store'});
   if(!r.ok)throw Error('HTTP '+r.status);
   const d=await r.json();
   if(seq!==marketRequestSeq||key!==marketChartViewKey||key!==d.symbol+':'+d.interval)return;
   const rows=d.candles.filter(b=>b.is_closed);
   if(rows.length){
    const earlier=indicatorBars.filter(b=>b.time<rows[0].time);
    updateChartIndicators([...earlier,...rows].slice(-1200),d.st_settings,d.hull_settings);
   }
  }catch(e){console.warn('Market indicator refresh failed',e);}
 },1200);
}
function initCharts(){
 if(!window.LightweightCharts){const el=document.getElementById('marketChart');if(el)el.textContent='Grafikų biblioteka nepasiekiama (reikia interneto).';return}
 const marketEl=document.getElementById('marketChart');
 const equityEl=document.getElementById('equityChart');
 marketChart=LightweightCharts.createChart(marketEl,{width:Math.max(1,marketEl.clientWidth),height:Math.max(160,marketEl.clientHeight||270),layout:{background:{color:'#101a29'},textColor:'#91a2b9'},localization:{locale:'lt-LT',timeFormatter:fmtTradingViewCrosshairTime},grid:{vertLines:{color:'#1e2d40'},horzLines:{color:'#1e2d40'}},rightPriceScale:{borderColor:'#25364d',scaleMargins:{top:0.18,bottom:0.12}},timeScale:{visible:false,borderVisible:false,timeVisible:false,secondsVisible:false,rightOffset:2},crosshair:{mode:0,vertLine:{labelVisible:true},horzLine:{labelVisible:true}}});
 candleSeries=marketChart.addCandlestickSeries({upColor:'#00c98b',downColor:'#ff5d73',borderUpColor:'#00c98b',borderDownColor:'#ff5d73',wickUpColor:'#00c98b',wickDownColor:'#ff5d73'});
 attachMarketChartTimeAxis();
 attachChartIndicators();
 equityChart=LightweightCharts.createChart(equityEl,{width:Math.max(1,equityEl.clientWidth),height:Math.max(110,equityEl.clientHeight||145),layout:{background:{color:'#101a29'},textColor:'#91a2b9'},grid:{vertLines:{color:'#1e2d40'},horzLines:{color:'#1e2d40'}},rightPriceScale:{borderColor:'#25364d',autoScale:true},timeScale:{visible:false,timeVisible:true,secondsVisible:false,borderColor:'#25364d',rightOffset:0,minBarSpacing:0.01},handleScroll:false,handleScale:false});
 equitySeries=equityChart.addAreaSeries({lineColor:'#00d68f',topColor:'rgba(0,214,143,.28)',bottomColor:'rgba(0,214,143,0)',lineWidth:2,priceLineVisible:false,lastValueVisible:true});
 attachEquityChartTimeAxis();
 const resizeCharts=()=>{
  if(equityResizeRaf) cancelAnimationFrame(equityResizeRaf);
  equityResizeRaf=requestAnimationFrame(()=>{
   equityResizeRaf=0;
   const mw=Math.max(1,Math.floor(marketEl.getBoundingClientRect().width));
   const mh=Math.max(160,Math.floor(marketEl.getBoundingClientRect().height||270));
   const ew=Math.max(1,Math.floor(equityEl.getBoundingClientRect().width));
   const eh=Math.max(110,Math.floor(equityEl.getBoundingClientRect().height||145));
   marketChart.applyOptions({width:mw,height:mh});
   renderMarketChartTimeAxis();
   equityChart.applyOptions({width:ew,height:eh});
   fitEquityTimeline();
   renderEquityChartTimeAxis();
  });
 };
 if(window.ResizeObserver){
  equityResizeObserver=new ResizeObserver(resizeCharts);
  equityResizeObserver.observe(marketEl);
  equityResizeObserver.observe(equityEl);
  const marketPanel=marketEl.closest('.dash-panel');
  const equityPanel=equityEl.closest('.dash-panel');
  if(marketPanel) equityResizeObserver.observe(marketPanel);
  if(equityPanel) equityResizeObserver.observe(equityPanel);
 }else{
  window.addEventListener('resize',resizeCharts,{passive:true});
 }
 resizeCharts();
}
function bybitIntervalCode(label){return ({'15m':'15','1h':'60','4h':'240','1d':'D','1m':'1','3m':'3','5m':'5'})[String(label)]||'15';}
function bybitIntervalSeconds(label){return ({'15m':900,'1h':3600,'4h':14400,'1d':86400,'1m':60,'3m':180,'5m':300})[String(label)]||900;}
function setMarketWsStatus(state,detail=''){
 const el=document.getElementById('marketWsStatus');if(!el)return;
 const labels={live:'● BYBIT LIVE',connecting:'◌ WS CONNECTING',offline:'● WS RECONNECTING'};
 el.className='market-ws-status '+state;el.textContent=labels[state]||'WS';el.title=detail||'Bybit Linear public market stream';
}
function currentBybitTopics(){
 const topics=new Set();
 if(symbol){topics.add(`tickers.${String(symbol).toUpperCase()}`);topics.add(`kline.${bybitIntervalCode(interval)}.${String(symbol).toUpperCase()}`);}
 (activePositions||[]).forEach(p=>{if(Number(p.qty)>0&&p.symbol)topics.add(`tickers.${String(p.symbol).toUpperCase()}`);});
 if(tradeDetailLiveContext&&tradeDetailLiveContext.symbol){
  const sym=String(tradeDetailLiveContext.symbol).toUpperCase();
  topics.add(`tickers.${sym}`);topics.add(`kline.${bybitIntervalCode(tradeDetailLiveContext.interval)}.${sym}`);
 }
 return topics;
}
function sendBybitTopicOperation(op,topics){
 if(!bybitMarketWS||bybitMarketWS.readyState!==WebSocket.OPEN||!topics.length)return;
 for(let i=0;i<topics.length;i+=50){
  const args=topics.slice(i,i+50);
  try{bybitMarketWS.send(JSON.stringify({req_id:`dash-${++bybitWsReqSeq}`,op,args}));}
  catch(e){console.warn('Bybit WS subscription send failed:',e);}
 }
}
function syncBybitSubscriptions(){
 if(!bybitMarketWS||bybitMarketWS.readyState!==WebSocket.OPEN)return;
 const wanted=currentBybitTopics();
 const remove=[...bybitWsActiveTopics].filter(t=>!wanted.has(t));
 const add=[...wanted].filter(t=>!bybitWsActiveTopics.has(t));
 if(remove.length){sendBybitTopicOperation('unsubscribe',remove);remove.forEach(t=>bybitWsActiveTopics.delete(t));}
 if(add.length){sendBybitTopicOperation('subscribe',add);add.forEach(t=>bybitWsActiveTopics.add(t));}
}
function marketBarFromWs(item){
 const start=Number(item.start);if(!Number.isFinite(start)||start<=0)return null;
 const out={time:Math.floor(start/1000),open:Number(item.open),high:Number(item.high),low:Number(item.low),close:Number(item.close),volume:Number(item.volume||0),is_closed:Boolean(item.confirm)};
 return [out.open,out.high,out.low,out.close].every(Number.isFinite)?out:null;
}
function applyMainWsCandle(bar){
 if(!bar||!candleSeries||!marketChart||!symbol)return;
 const latest=marketChartCandles.length?marketChartCandles[marketChartCandles.length-1]:null;
 if(latest&&bar.time<latest.time)return;
 try{candleSeries.update({time:bar.time,open:bar.open,high:bar.high,low:bar.low,close:bar.close});}
 catch(e){return;}
 if(latest&&latest.time===bar.time)marketChartCandles[marketChartCandles.length-1]={...latest,...bar};
 else marketChartCandles.push(bar);
 if(marketChartCandles.length>1200)marketChartCandles=marketChartCandles.slice(-1200);
 marketChartLastTime=bar.time;renderMarketChartTimeAxis();
 if((bar.is_closed&&!latest?.is_closed)||(latest&&bar.time>latest.time))refreshIndicatorsAfterClose();
}
function applyTickerToCurrentBars(sym,quote){
 const last=Number(quote?.lastPrice);if(!(last>0))return;
 const nowSec=Math.floor(Date.now()/1000);
 if(String(sym).toUpperCase()===String(symbol).toUpperCase()&&marketChartCandles.length){
  const bar=marketChartCandles[marketChartCandles.length-1], seconds=bybitIntervalSeconds(interval);
  if(bar.time<=nowSec&&nowSec<bar.time+seconds){
   const updated={...bar,close:last,high:Math.max(Number(bar.high),last),low:Math.min(Number(bar.low),last)};
   applyMainWsCandle(updated);
  }
  lastMarketPrice=last;renderChartPosition(last);
 }
 if(tradeDetailLiveContext&&tradeDetailLiveSeries&&String(tradeDetailLiveContext.symbol).toUpperCase()===String(sym).toUpperCase()){
  const seconds=bybitIntervalSeconds(tradeDetailLiveContext.interval);
  const t=tradeDetailLiveLastTime;
  if(t>0&&t<=nowSec&&nowSec<t+seconds){
   const chartBar={time:t,open:undefined,high:undefined,low:undefined,close:last};
   // Keep the detail chart's existing OHLC state, only extending the current candle.
   const prev=tradeDetailLiveBar;
   if(prev&&prev.time===t){chartBar.open=prev.open;chartBar.high=Math.max(prev.high,last);chartBar.low=Math.min(prev.low,last);}
   if(chartBar.open!==undefined){try{tradeDetailLiveSeries.update(chartBar);tradeDetailLiveBar=chartBar;scheduleTradeEntryMarkerRender();}catch(e){}}
  }
 }
 updateTradeDetailQuote(sym,quote);
}
let tradeDetailLiveBar=null;
function updateTradeDetailQuote(sym,quote){
 const drawer=document.getElementById('tradeDrawer');
 if(!drawer||!drawer.classList.contains('open')||!tradeDetailLiveContext||String(tradeDetailLiveContext.symbol).toUpperCase()!==String(sym).toUpperCase())return;
 const el=document.getElementById('tdLiveQuote');if(!el)return;
 const last=Number(quote?.lastPrice),mark=Number(quote?.markPrice);
 el.textContent=`BYBIT WS LIVE · LAST ${last>0?fmtPrice(last):'—'} · MARK ${mark>0?fmtPrice(mark):'—'} · ${new Date().toLocaleTimeString('lt-LT',{timeZone:'Europe/Vilnius'})}`;
}
function handleBybitWsMessage(raw){
 let msg;try{msg=JSON.parse(raw.data);}catch(e){return;}
 bybitWsLastMessageAt=Date.now();
 if(msg.op==='pong')return;
 if(msg.success===false){console.warn('Bybit WS response:',msg.ret_msg||msg.retMsg||msg);return;}
 const topic=String(msg.topic||'');if(!topic)return;
 if(topic.startsWith('tickers.')){
  const rows=Array.isArray(msg.data)?msg.data:[msg.data];
  rows.filter(Boolean).forEach(row=>{
   const sym=String(row.symbol||topic.split('.')[1]||'').toUpperCase();if(!sym)return;
   const prev=bybitTickerCache.get(sym)||{};
   const quote={...prev};
   if(row.lastPrice!==undefined&&row.lastPrice!=='')quote.lastPrice=Number(row.lastPrice);
   if(row.markPrice!==undefined&&row.markPrice!=='')quote.markPrice=Number(row.markPrice);
   quote.updatedAt=Number(msg.ts||Date.now());bybitTickerCache.set(sym,quote);
   applyTickerToCurrentBars(sym,quote);
  });
  return;
 }
 if(topic.startsWith('kline.')){
  const parts=topic.split('.');if(parts.length<3)return;
  const apiInterval=parts[1],sym=parts[2];
  (Array.isArray(msg.data)?msg.data:[]).forEach(item=>{
   const bar=marketBarFromWs(item);if(!bar)return;
   const label=({'15':'15m','60':'1h','240':'4h','D':'1d','1':'1m','3':'3m','5':'5m'})[apiInterval]||'';
   if(sym===String(symbol).toUpperCase()&&label===interval)applyMainWsCandle(bar);
   if(tradeDetailLiveContext&&sym===String(tradeDetailLiveContext.symbol).toUpperCase()&&label===tradeDetailLiveContext.interval&&tradeDetailLiveSeries){
    try{tradeDetailLiveSeries.update({time:bar.time,open:bar.open,high:bar.high,low:bar.low,close:bar.close});tradeDetailLiveLastTime=bar.time;tradeDetailLiveBar=bar;scheduleTradeEntryMarkerRender();}catch(e){}
    const quote=bybitTickerCache.get(sym);if(quote)updateTradeDetailQuote(sym,quote);
   }
  });
 }
}
function scheduleBybitWsReconnect(){
 if(!bybitWsShouldRun||bybitWsReconnectTimer)return;
 const delay=bybitWsReconnectDelay;bybitWsReconnectDelay=Math.min(30000,Math.round(bybitWsReconnectDelay*1.8));
 setMarketWsStatus('offline',`Ryšys nutrūko. Bandoma prisijungti po ${Math.ceil(delay/1000)} s.`);
 bybitWsReconnectTimer=setTimeout(()=>{bybitWsReconnectTimer=null;startBybitWebSocket();},delay);
}
function startBybitWebSocket(){
 if(!bybitWsShouldRun)return;
 if(bybitMarketWS&&(bybitMarketWS.readyState===WebSocket.OPEN||bybitMarketWS.readyState===WebSocket.CONNECTING))return;
 setMarketWsStatus('connecting','Jungiamasi prie Bybit USDT Linear Perpetual viešo WebSocket.');
 let ws;
 try{ws=new WebSocket('wss://stream.bybit.com/v5/public/linear');}catch(e){scheduleBybitWsReconnect();return;}
 bybitMarketWS=ws;
 ws.onopen=()=>{
  bybitWsReconnectDelay=1000;bybitWsActiveTopics.clear();bybitWsLastMessageAt=Date.now();
  setMarketWsStatus('live','Bybit Linear WebSocket prijungtas.');syncBybitSubscriptions();
  if(bybitWsHeartbeatTimer)clearInterval(bybitWsHeartbeatTimer);
  if(bybitWsWatchdogTimer)clearInterval(bybitWsWatchdogTimer);
  bybitWsHeartbeatTimer=setInterval(()=>{
   if(bybitMarketWS&&bybitMarketWS.readyState===WebSocket.OPEN){try{bybitMarketWS.send(JSON.stringify({op:'ping'}));}catch(e){}}
  },20000);
  // Pong is also a message; close a silent/stalled socket so the reconnect path can recover it.
  bybitWsWatchdogTimer=setInterval(()=>{
   if(bybitMarketWS&&bybitMarketWS.readyState===WebSocket.OPEN&&bybitWsLastMessageAt&&Date.now()-bybitWsLastMessageAt>50000){
    try{bybitMarketWS.close(4000,'market stream idle timeout');}catch(e){}
   }
  },10000);
 };
 ws.onmessage=handleBybitWsMessage;
 ws.onerror=()=>{setMarketWsStatus('offline','Bybit WebSocket ryšio klaida; automatiškai jungiamasi iš naujo.');};
 ws.onclose=()=>{
  if(bybitWsHeartbeatTimer){clearInterval(bybitWsHeartbeatTimer);bybitWsHeartbeatTimer=null;}
  if(bybitWsWatchdogTimer){clearInterval(bybitWsWatchdogTimer);bybitWsWatchdogTimer=null;}
  bybitWsActiveTopics.clear();if(bybitMarketWS===ws)bybitMarketWS=null;scheduleBybitWsReconnect();
 };
}
function stopBybitWebSocket(){
 bybitWsShouldRun=false;
 if(bybitWsReconnectTimer){clearTimeout(bybitWsReconnectTimer);bybitWsReconnectTimer=null;}
 if(bybitWsHeartbeatTimer){clearInterval(bybitWsHeartbeatTimer);bybitWsHeartbeatTimer=null;}
 if(bybitWsWatchdogTimer){clearInterval(bybitWsWatchdogTimer);bybitWsWatchdogTimer=null;}
 if(bybitMarketWS){try{bybitMarketWS.close();}catch(e){}bybitMarketWS=null;}
}
window.addEventListener('beforeunload',stopBybitWebSocket);

function applyMainCachedQuote(){
 const q=bybitTickerCache.get(String(symbol||'').toUpperCase());if(q&&Number(q.lastPrice)>0){lastMarketPrice=Number(q.lastPrice);renderChartPosition(lastMarketPrice);}
}

async function loadMarket(){
 const requestedSymbol=String(symbol||'BTCUSDT').toUpperCase();
 const requestedInterval=interval;
 const requestId=++marketRequestSeq;
 try{
  const url=`/api/market?symbol=${encodeURIComponent(requestedSymbol)}&interval=${encodeURIComponent(requestedInterval)}`;
  let r=await fetch(url,{cache:'no-store',headers:{'Cache-Control':'no-cache'}});
  let d=await r.json();
  if(!r.ok)throw Error(d.error);
  // Ignore responses started for a previous symbol/interval. Without this guard,
  // a slow BTC request can arrive after switching to BCH and overwrite BCH's data.
  if(requestId!==marketRequestSeq || requestedSymbol!==symbol || requestedInterval!==interval) return;
  if(d.symbol && String(d.symbol).toUpperCase()!==requestedSymbol){
   throw Error(`Bybit atsakė kitu simboliu: ${d.symbol}, prašyta ${requestedSymbol}`);
  }
  const responseCandles=Array.isArray(d.candles)?d.candles:[];
  const precision=Number(d.price)>=1000?2:Number(d.price)>=1?4:Number(d.price)>=0.01?6:8;
  const minMove=1/Math.pow(10,precision);
  candleSeries.applyOptions({priceFormat:{type:'price',precision,minMove}});
  const candleData=responseCandles.map(c=>({time:Number(c.time),open:Number(c.open),high:Number(c.high),low:Number(c.low),close:Number(c.close)}))
   .filter(c=>Number.isFinite(c.time)&&c.time>0&&[c.open,c.high,c.low,c.close].every(Number.isFinite))
   .sort((a,b)=>a.time-b.time);
  const viewKey=`${requestedSymbol}:${requestedInterval}`;
  const latestCandle=candleData[candleData.length-1];
  const intervalSeconds=bybitIntervalSeconds(requestedInterval);
  const symbolOrIntervalChanged=marketChartViewKey!==viewKey;
  const needsFullLoad=symbolOrIntervalChanged || !marketChartLastTime || !latestCandle || latestCandle.time<marketChartLastTime || latestCandle.time-marketChartLastTime>intervalSeconds;
  if(needsFullLoad){
   // A new symbol/interval gets a clean series, fresh autoscale and a fresh time range.
   candleSeries.setData(candleData);
   candleSeries._lastCandles=candleData;
   marketChartCandles=candleData.slice();
   renderMarketChartTimeAxis();
   marketChartViewKey=viewKey;
   marketChartLastTime=latestCandle?latestCandle.time:0;
   marketChart.priceScale('right').applyOptions({autoScale:true,mode:0});
   marketChart.timeScale().fitContent();
   requestAnimationFrame(renderMarketChartTimeAxis);
  }else if(latestCandle){
   // Lightweight Charts update() replaces the current bar or appends the next one
   // without resetting the user's zoom/scroll as repeated setData() would.
   candleSeries.update(latestCandle);
   if(marketChartCandles.length&&marketChartCandles[marketChartCandles.length-1].time===latestCandle.time)marketChartCandles[marketChartCandles.length-1]=latestCandle;else marketChartCandles.push(latestCandle);
   renderMarketChartTimeAxis();
   if(typeof marketChart.timeScale().scrollToRealTime==='function')marketChart.timeScale().scrollToRealTime();
   marketChartLastTime=latestCandle.time;
  }
  updateChartIndicators(responseCandles,d.st_settings,d.hull_settings);
  const p=Number(d.last_price||d.price)||0;
  lastMarketPrice=p;
  const cachedQuote=bybitTickerCache.get(requestedSymbol)||{};
  const mk=Number(cachedQuote.markPrice||d.mark_price)||0;
  // WebSocket delivers the current Last/Mark values; REST is history bootstrap only.
  // Keep marker annotations compact: B/S entry, TP milestone, BE and trailing adjustments / exits.
  if(candleSeries&&typeof candleSeries.setMarkers==='function'){
   const validMarkers=(Array.isArray(d.trade_markers)?d.trade_markers:[]).filter(m=>Number.isFinite(Number(m.time))&&Number(m.time)>0);
   candleSeries.setMarkers(validMarkers.map(m=>({time:Number(m.time),position:m.position||'aboveBar',color:m.color||'#9aaec4',shape:m.shape||'circle',text:String(m.text||'')})));
  }
  // Last/Mark remain in the compact left position sidebar.
  renderChartPosition(p);
  const pos=activePositions.find(x=>x.symbol===requestedSymbol && Number(x.qty)>0);
  if(pos) showTradeLines([{kind:'entry',price:pos.entry},{kind:'stop',price:pos.stop},{kind:'target',price:pos.target},{kind:'liquidation',price:pos.liquidation_price}]);
  else clearTradeLines();
  syncBybitSubscriptions();applyMainCachedQuote();
 }catch(e){
  // Ignore a failed stale response; never let it replace the currently selected chart.
  if(requestId!==marketRequestSeq || requestedSymbol!==symbol || requestedInterval!==interval) return;
  const el=document.getElementById('marketChart');
  if(el)el.innerHTML='<div style="padding:12px;color:#ff8796;font-size:11px">Grafiko klaida: '+String(e.message||e).replace(/[<>&]/g,' ')+'</div>';
  console.error('Market chart error:',e);
 }
}

let assetList=[];
function renderMarketButtons(){
 const select=document.getElementById('chartSymbolSelect');
 if(!select) return;
 const popular=['BTCUSDT','ETHUSDT','SOLUSDT','XRPUSDT','BNBUSDT','DOGEUSDT','ADAUSDT','TRXUSDT','LINKUSDT','AVAXUSDT','TONUSDT','SUIUSDT','LTCUSDT','BCHUSDT','DOTUSDT','NEARUSDT','APTUSDT','UNIUSDT','ETCUSDT','FILUSDT'];
 const bySymbol=new Map(assetList.map(a=>[a.symbol,a]));
 const preferred=popular.filter(x=>bySymbol.has(x));
 const remaining=assetList.filter(a=>!preferred.includes(a.symbol)).sort((a,b)=>a.symbol.localeCompare(b.symbol));
 const option=a=>`<option value="${a.symbol}">${a.name}/USDT</option>`;
 select.innerHTML='<option value="" disabled>Pasirinkti valiutą…</option>'+
  (preferred.length?'<optgroup label="Populiariausios rinkos">'+preferred.map(x=>option(bySymbol.get(x))).join('')+'</optgroup>':'')+
  '<optgroup label="Visos USDT poros (A–Z)">'+remaining.map(option).join('')+'</optgroup>';
 if(!bySymbol.has(symbol)) symbol=preferred[0]||assetList[0]?.symbol||'BTCUSDT';
 select.value=symbol;
 if(select.dataset.bound!=='1'){
  select.dataset.bound='1';
  select.addEventListener('change',()=>{
   const value=select.value;
   if(value && value!==symbol){
    symbol=value;
    // Invalidate all in-flight responses and immediately remove the previous
    // instrument's candles, markers and price scale while the new market loads.
    marketRequestSeq++;
    updateChartIndicators([]);
    marketChartViewKey=''; marketChartLastTime=0; lastMarketPrice=0; marketChartCandles=[]; marketChartCursorTime=null; renderMarketChartTimeAxis();
    clearTradeLines();
    if(candleSeries){candleSeries.setData([]);if(typeof candleSeries.setMarkers==='function')candleSeries.setMarkers([]);}
    if(marketChart){marketChart.priceScale('right').applyOptions({autoScale:true,mode:0});}
    renderChartPosition(0);syncBybitSubscriptions();
    loadMarket();
   }
  });
 }
}
function renderMarketSelection(selected){
 const chosen=new Set(selected);
 document.getElementById('marketSelection').innerHTML=assetList.map(a=>`<label class="market-option"><input type="checkbox" value="${a.symbol}" ${chosen.has(a.symbol)?'checked':''}><span><strong>${a.name}</strong><small>${a.symbol.replace('USDT','')}/USDT</small></span><span class="ticker">${a.ticker}</span></label>`).join('');
 updateSelectedCount();
 document.querySelectorAll('#marketSelection input').forEach(c=>c.addEventListener('change',updateSelectedCount));
 applyMarketScanMode();
}
function applyMarketScanMode(){
 const all=document.getElementById('scanAllMarkets')?.checked!==false;
 document.querySelectorAll('#marketSelection input').forEach(c=>{c.disabled=all;c.closest('label')?.classList.toggle('disabled',all);});
 const note=document.getElementById('selectedCount');if(note&&all)note.textContent=assetList.length+' rinkų · VISOS';
 else updateSelectedCount();
}
function updateSelectedCount(){
 const n=document.querySelectorAll('#marketSelection input:checked').length;
 document.getElementById('selectedCount').textContent=n+' pasirinkta';
}
function updateSettingsPreview(){
 const targetDeposit=Number(document.getElementById('cfgCapital').value)||200;
 const currentDeposit=Number(window.currentDepositedCapital)||targetDeposit;
 const depositDelta=targetDeposit-currentDeposit;
 const equity=Number(window.currentVirtualEquity)||currentDeposit;
 const expectedEquity=equity+Math.max(0,depositDelta);
 const pct=Number(document.getElementById('cfgMarginPct').value)||5;
 const l=Number(document.getElementById('cfgLeverage').value)||10;
 const maxOpen=Number(document.getElementById('cfgMaxOpenPositions').value)||8;
 const openNow=Number(window.currentOpenPositionsCount)||0;
 const margin=expectedEquity*pct/100, notional=margin*l, movePnl=notional*0.01;
 const depositText=depositDelta>0.005?`Papildomas įnašas +${depositDelta.toFixed(2)} USDT → Equity po įskaitymo ≈ ${expectedEquity.toFixed(2)} USDT.`:
  depositDelta< -0.005?`Įnašo mažinimas (${depositDelta.toFixed(2)} USDT) šiame lauke negalimas.`:
  `Iš viso įnešta ${currentDeposit.toFixed(2)} USDT; papildomas įnašas 0.00 USDT.`;
 document.getElementById('settingsPreview').textContent=`${depositText} Equity dabar ${equity.toFixed(2)} USDT × MARGIN ${pct.toFixed(2)}% = rezervuojamas MARGIN ${margin.toFixed(2)} USDT; ${l}× svertas → nominalas ${notional.toFixed(2)} USDT. 1% kainos pokytis ≈ ${movePnl.toFixed(2)} USDT bruto P/L. Atviros pozicijos: ${openNow}/${maxOpen}.`;
}
['cfgCapital','cfgMarginPct','cfgLeverage','cfgMaxOpenPositions'].forEach(id=>document.getElementById(id).addEventListener('input',updateSettingsPreview));
document.getElementById('saveSettings').onclick=async()=>{
 const msg=document.getElementById('settingsMessage');
 try{
  const payload={starting_capital:Number(document.getElementById('cfgCapital').value),margin_pct:Number(document.getElementById('cfgMarginPct').value),leverage:Number(document.getElementById('cfgLeverage').value),max_open_positions:Number(document.getElementById('cfgMaxOpenPositions').value)};
  const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Nepavyko išsaugoti');
  msg.textContent=(d.message||'Nustatymai išsaugoti.')+(d.requires_restart?' MARGIN ir svertas bus pritaikyti paleidus botą.': ' MARGIN ir svertas bus taikomi naujiems įėjimams.');
  await loadMarketConfig();
  const statusResponse=await fetch('/api/status',{cache:'no-store',headers:{'Cache-Control':'no-cache'}});
  const statusData=await statusResponse.json();
  if(statusData.portfolio){
   window.currentVirtualEquity=Number(statusData.portfolio.equity)||window.currentVirtualEquity;
   window.currentDepositedCapital=Number(statusData.portfolio.starting_capital)||Number(d.total_contributed)||0;
   updateSettingsPreview();
  }
 }catch(e){msg.textContent=e.message}
};
async function loadMarketConfig(){
 try{
  const r=await fetch('/api/status',{cache:'no-store',headers:{'Cache-Control':'no-cache'}});const d=await r.json();
  assetList=d.assets||[];renderMarketButtons();renderMarketSelection(d.selected_symbols||[]);
  const scanAll=document.getElementById('scanAllMarkets');if(scanAll){scanAll.checked=(d.scan_mode||'ALL')!=='SELECTED';applyMarketScanMode();}
  const c=d.settings||{starting_capital:200,margin_pct:5,leverage:10,max_open_positions:8};
  window.currentVirtualEquity=Number(d.portfolio?.equity)||Number(c.starting_capital)||200;
  window.currentDepositedCapital=Number(d.portfolio?.starting_capital)||Number(c.starting_capital)||200;
  window.currentOpenPositionsCount=(d.state||[]).filter(p=>Number(p.qty||0)>0).length;
  document.getElementById('cfgCapital').value=c.starting_capital;
  document.getElementById('cfgMarginPct').value=c.margin_pct;
  document.getElementById('cfgLeverage').value=String(c.leverage);
  document.getElementById('cfgMaxOpenPositions').value=String(c.max_open_positions||8);
  updateSettingsPreview();
 }catch(e){document.getElementById('marketSaveMessage').textContent='Nepavyko gauti valiutų sąrašo: '+e.message}
}
document.getElementById('scanAllMarkets').onchange=applyMarketScanMode;
document.getElementById('selectAllMarkets').onclick=()=>{document.querySelectorAll('#marketSelection input').forEach(c=>c.checked=true);document.getElementById('scanAllMarkets').checked=false;applyMarketScanMode()};
document.getElementById('selectDefaultMarkets').onclick=()=>{document.querySelectorAll('#marketSelection input').forEach(c=>c.checked=['BTCUSDT','XRPUSDT'].includes(c.value));document.getElementById('scanAllMarkets').checked=false;applyMarketScanMode()};
document.getElementById('saveMarkets').onclick=async()=>{
 const symbols=[...document.querySelectorAll('#marketSelection input:checked')].map(c=>c.value);
 const msg=document.getElementById('marketSaveMessage');
 try{
  const scanMode=document.getElementById('scanAllMarkets').checked?'ALL':'SELECTED';
  const r=await fetch('/api/markets',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbols,scan_mode:scanMode})});
  const d=await r.json();if(!r.ok)throw Error(d.error||'Nepavyko išsaugoti');
  msg.textContent=(d.scan_mode==='ALL'?'Išsaugota: visos tinkamos rinkos ('+d.symbols.length+')':'Išsaugota: '+d.symbols.map(s=>s.replace('USDT','')).join(', '))+(d.requires_restart?'. Spausk Paleisti / pritaikyti, kad pakeitimai įsigaliotų.':'. Dabar gali paleisti botą.');
  applyMarketScanMode();symbol=d.symbols.includes(symbol)?symbol:d.symbols[0];renderMarketButtons();loadMarket();
 }catch(e){msg.textContent=e.message}
};

document.querySelectorAll('[data-interval]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-interval]').forEach(x=>x.classList.remove('selected'));b.classList.add('selected');if(interval!==b.dataset.interval){
  interval=b.dataset.interval;marketChartViewKey='';marketChartCandles=[];marketChartLastTime=0;
  updateChartIndicators([]);candleSeries?.setMarkers([]);candleSeries?.setData([]);renderMarketChartTimeAxis();
 }clearTradeLines();syncBybitSubscriptions();loadMarket()});
function positionSortValue(p,key,equity){
 const margin=Number(p.margin)||0, qty=Number(p.qty)||0, entry=Number(p.entry)||0;
 const mark=Number(p.last_price)||entry, sign=String(p.direction||'LONG').toUpperCase()==='LONG'?1:-1;
 const gross=Number(p.gross_pnl ?? sign*qty*(mark-entry));
 const fees=Number(p.estimated_fees ?? ((Number(p.entry_fee)||0)+(Number(p.estimated_exit_fee)||0)));
 const pnl=Number(p.net_pnl ?? (gross-fees));
 switch(key){
  case 'symbol': return String(p.symbol||'').toUpperCase();
  case 'margin': return margin;
  case 'margin_equity': return Number(equity)>0?margin/Number(equity)*100:0;
  case 'net_pnl': return pnl;
  case 'roi': {const initialMargin=Number(p.initial_margin)||margin;return initialMargin>0?pnl/initialMargin*100:0;}
  case 'direction': return String(p.direction||'').toUpperCase();
  case 'qty': return qty;
  case 'entry': return entry;
  case 'leverage': return Number(p.leverage)||0;
  case 'liquidation_price': return Number(p.liquidation_price)||0;
  case 'gross_pnl': return gross;
  case 'estimated_fees': return fees;
  case 'stop': return Number(p.stop)||0;
  case 'target': return Number(p.target)||0;
  default: return String(p.symbol||'');
 }
}
function sortActivePositions(rows,equity){
 const key=activePositionSort.key, direction=activePositionSort.direction;
 return rows.slice().sort((a,b)=>{
  const av=positionSortValue(a,key,equity), bv=positionSortValue(b,key,equity);
  let cmp;
  if(typeof av==='number' && typeof bv==='number') cmp=av-bv;
  else cmp=String(av).localeCompare(String(bv),undefined,{numeric:true,sensitivity:'base'});
  if(cmp===0) cmp=String(a.symbol||'').localeCompare(String(b.symbol||''));
  return cmp*direction;
 });
}
function updateActiveSortHeaders(){
 document.querySelectorAll('#positions-card thead th[data-sort-key]').forEach(th=>{
  const selected=th.dataset.sortKey===activePositionSort.key;
  th.setAttribute('aria-sort',selected?(activePositionSort.direction===1?'ascending':'descending'):'none');
  const indicator=th.querySelector('.sort-indicator');
  if(indicator)indicator.textContent=selected?(activePositionSort.direction===1?'↑':'↓'):'↕';
 });
}
document.querySelectorAll('#positions-card thead th[data-sort-key]').forEach(th=>{
 th.addEventListener('click',()=>{
  const key=th.dataset.sortKey;
  if(activePositionSort.key===key) activePositionSort.direction*=-1;
  else {activePositionSort.key=key;activePositionSort.direction=(['symbol','direction'].includes(key)?1:-1);}
  updateActiveSortHeaders();
  refresh();
 });
});
updateActiveSortHeaders();
let refreshInFlight=false;
async function refresh(){
 if(refreshInFlight)return;
 refreshInFlight=true;
 try{let r=await fetch('/api/status',{cache:'no-store',headers:{'Cache-Control':'no-cache'}});let d=await r.json();if(!r.ok)throw Error(d.error);
 const engineState=d.engine_state||(d.running?(d.trading_paused?'PAUSED':'RUNNING'):'STOPPED');
 const statusEl=document.getElementById('status');
 statusEl.textContent=engineState==='RUNNING'?'● RUNNING':engineState==='PAUSED'?'● PAUSED':'● STOPPED';
 statusEl.className='status'+(engineState==='STOPPED'?' off':engineState==='PAUSED'?' paused':'');
 document.getElementById('sideStatus').textContent=engineState==='RUNNING'?'Botas prekiauja':engineState==='PAUSED'?'Pauzė: nauji įėjimai išjungti; atviros pozicijos valdomos':'Botas sustabdytas';
 document.getElementById('start').textContent=engineState==='PAUSED'?'▶ Start':'▶ Start';
 document.getElementById('start').disabled=engineState==='RUNNING';
 document.getElementById('stop').textContent=engineState==='PAUSED'?'Ⅱ Pause active':'Ⅱ Pause';
 document.getElementById('stop').disabled=engineState!=='RUNNING';
  window.currentPortfolioCapital=Number(d.portfolio?.equity)||Number(d.portfolio?.starting_capital)||200;
  window.currentVirtualEquity=window.currentPortfolioCapital;
  window.currentOpenPositionsCount=(d.state||[]).filter(p=>Number(p.qty||0)>0).length;
  if(document.getElementById('settingsPreview')) updateSettingsPreview();
  window.currentFeeRate=Number(d.fee_model?.rate)||0.00055;
  const total=Number(d.total_pnl)||0, unreal=Number(d.unrealized_pnl)||0;
  const currentEquity=Number(d.portfolio?.equity ?? d.settings?.starting_capital ?? 200);
  const contributedCapital=Number(d.portfolio?.starting_capital ?? d.settings?.starting_capital ?? 200);
  document.getElementById('capital').innerHTML=money(currentEquity)+' <small>USDT</small>';
  const breakdownEl=document.getElementById('capitalBreakdown');
  if(breakdownEl)breakdownEl.textContent=`Įnešta ${money(contributedCapital)} + P/L ${(total>=0?'+':'')}${money(total)} USDT`;
  document.getElementById('reservedMargin').innerHTML=money(d.portfolio?.reserved_margin ?? 0)+' <small>USDT</small>';
  const totalEl=document.getElementById('totalPnl');
  totalEl.textContent=(total>=0?'+':'')+money(total)+' USDT';
  totalEl.style.color=total>=0?'#00d68f':'#ff5d73';
  const realizedValue=Number(d.realized_pnl)||0;
  const realizedEl=document.getElementById('realized');
  realizedEl.textContent=(realizedValue>=0?'+':'')+money(realizedValue)+' USDT';
  realizedEl.style.color=realizedValue>=0?'#00d68f':'#ff5d73';
  const startingCapital=Number(d.portfolio?.starting_capital ?? d.settings?.starting_capital)||200;
  const totalPct=startingCapital>0?total/startingCapital*100:0;
  const realizedPct=startingCapital>0?realizedValue/startingCapital*100:0;
  const setPnlPct=(id,value)=>{const el=document.getElementById(id);el.textContent=(value>=0?'+':'−')+Math.abs(value).toFixed(2)+'%';el.className='pnl-percent '+(value>=0?'positive':'negative');};
  setPnlPct('totalPnlPct',totalPct);
  setPnlPct('realizedPnlPct',realizedPct);
  // Display the user's chosen monthly metric: sum of each closed trade's net ROI.
  // Each trade ROI uses that trade's own used margin as denominator.
  const monthlyRoiRaw=d.monthly_trade_roi_sum_pct;
  const monthlyRoi=Number(monthlyRoiRaw);
  const monthlyRoiEl=document.getElementById('monthlyRoi');
  if(monthlyRoiRaw!==null&&monthlyRoiRaw!==undefined&&Number.isFinite(monthlyRoi)){monthlyRoiEl.textContent=(monthlyRoi>=0?'+':'−')+Math.abs(monthlyRoi).toFixed(2)+'%';monthlyRoiEl.style.color=monthlyRoi>=0?'#00d68f':'#ff5d73';}
  else{monthlyRoiEl.textContent='—';monthlyRoiEl.style.color='var(--muted,#8fa4bf)';}
  const unrealEl=document.getElementById('unrealized');
  unrealEl.textContent=(unreal>=0?'+':'')+money(unreal)+' USDT';
  unrealEl.style.color=unreal>=0?'#00d68f':'#ff5d73';
 document.getElementById('apiCost').textContent='$'+Number(d.api_cost).toFixed(4);
 document.getElementById('winRate').textContent=Number(d.win_rate).toFixed(1)+'%';
 document.getElementById('tradeCount').textContent=d.closed_trades;
 document.getElementById('dbpath').textContent=d.db;
 let open=sortActivePositions(d.state.filter(s=>Number(s.qty)>0), d.portfolio?.equity); activePositions=open;
 const activeLimit=Math.max(1,Number(d.settings?.max_open_positions)||8);
 const activeCountEl=document.getElementById('activePositionsCount');
 if(activeCountEl) activeCountEl.textContent=`[${open.length}/${activeLimit}]`;
 updateActiveSortHeaders();syncBybitSubscriptions();
 document.getElementById('noPositions').style.display=open.length?'none':'grid';
 document.getElementById('positions').innerHTML=open.map((s,i)=>{
  const dec=(d.decisions||[]).find(x=>x.symbol===s.symbol);
  const mark=Number(s.last_price)||Number(dec?.price)||Number(s.entry)||0;
  const qty=Number(s.qty)||0, entry=Number(s.entry)||0;
  const invested=Number(s.margin)||0;
  const entryFee=Number(s.entry_fee)||0;
  const exitFee=Number(s.estimated_exit_fee ?? qty*mark*window.currentFeeRate);
  const dir=String(s.direction||'LONG').toUpperCase(), sign=dir==='LONG'?1:-1;
  const gross=Number(s.gross_pnl ?? sign*qty*(mark-entry));
  const fees=Number(s.estimated_fees ?? (entryFee+exitFee));
  const pnl=Number(s.net_pnl ?? (gross-fees));
  const roiMargin=Number(s.initial_margin)||invested;
  const pct=roiMargin>0?pnl/roiMargin*100:0;
  const lev=Number(s.leverage)||1;
  const liqPrice=Number(s.liquidation_price);
  const liqDistance=Number(s.liquidation_distance_pct);
  const liqStatus=String(s.liquidation_status||'DATA_UNAVAILABLE').toUpperCase();
  const liqClass=({SAFE:'liq-safe',WATCH:'liq-watch',HIGH:'liq-high',CRITICAL:'liq-critical',LIQUIDATING:'liq-danger',LEVERAGE_EXCEEDS_TIER_MAX:'liq-danger',STOP_LIQUIDATION_CONFLICT:'liq-danger',TIER_ESTIMATE:'liq-watch',DATA_UNAVAILABLE:'liq-unknown'})[liqStatus]||'liq-unknown';
  const liqLabel=({SAFE:'SAUGU',WATCH:'STEBĖTI',HIGH:'DIDELĖ RIZIKA',CRITICAL:'KRITINĖ',LIQUIDATING:'LIKVIDUOJAMA',LEVERAGE_EXCEEDS_TIER_MAX:'VIRŠYTAS TIER SVERTAS',STOP_LIQUIDATION_CONFLICT:'SL / LIQ KONFLIKTAS',TIER_ESTIMATE:'APYTIKSLIS TIER',DATA_UNAVAILABLE:'DUOMENŲ NĖRA'})[liqStatus]||liqStatus;
  const liqCell=Number.isFinite(liqPrice)&&liqPrice>0?`<div class="liq-cell"><b>${fmtPrice(liqPrice)}</b><small class="${liqClass}">${liqLabel} · ${Number.isFinite(liqDistance)?liqDistance.toFixed(2)+'%':'—'}</small><small>Mark ${fmtPrice(s.liquidation_mark_price)} · Tier ${s.liquidation_risk_tier_id??'—'} · MMR ${Number.isFinite(Number(s.liquidation_mmr))?(Number(s.liquidation_mmr)*100).toFixed(3)+'%':'—'}</small></div>`:`<div class="liq-cell"><span class="${liqClass}">${liqLabel}</span><small>${String(s.liquidation_detail||'Laukiama Bybit Mark Price / Risk Limit duomenų').replace(/[<>&]/g,' ')}</small></div>`;
  const capitalBase=Number(d.portfolio?.equity)||Number(d.portfolio?.starting_capital)||200;
  const marginPct=capitalBase>0?invested/capitalBase*100:0;
  const cls=pnl>=0?'green':'red', pnlColor=pnl>=0?'#00d68f':'#ff5d73';
  const direction=String(s.direction||'LONG').toUpperCase();
  const directionClass=direction==='SHORT'?'direction-short':'direction-long';
  const sourceLabel=String(s.strategy_source||'MAIN').startsWith('HULL_ALPHA')
   ? `<small class="muted" style="display:block">HULL ${strategyEsc(s.strategy_timeframe||'')} · MAIN PAPER</small>`:'';
  return `<tr class="click-row" data-open-index="${i}" title="Paspausk – parodyti sandorį grafike"><td><button class="close-position" data-close-symbol="${s.symbol}" style="padding:4px 8px;font-size:10px;background:#6c2433;border-color:#a53b50;color:#fff">CLOSE</button> <button class="edit-position" data-edit-symbol="${s.symbol}" style="padding:4px 7px;font-size:10px">EDIT</button></td><td><b>${s.symbol}</b>${sourceLabel}</td><td>${money(invested)} <small>USDT</small></td><td>${marginPct.toFixed(1)}%</td><td class="${cls}" style="color:${pnlColor}">${pnl>=0?'+':''}${money(pnl)} USDT</td><td class="${cls}" style="color:${pnlColor}">${pct>=0?'+':''}${pct.toFixed(2)}%</td><td><b class="${directionClass}">${direction}</b></td><td>${qty.toFixed(4)}<small class="muted" style="display:block">Nominalas: ${money(qty*entry)} USDT</small></td><td>${fmtPrice(entry)}</td><td><span class="lev-badge">${lev.toFixed(1)}×</span></td><td>${liqCell}</td><td class="${gross>=0?'green':'red'}">${gross>=0?'+':''}${money(gross)}</td><td class="muted">−${money(fees)}</td><td>${fmtPrice(s.stop)}</td><td>${fmtPrice(s.target)}</td></tr>`;
 }).join('');
 if(marketChart){renderChartPosition(lastMarketPrice);const cp=open.find(x=>x.symbol===symbol);if(cp)showTradeLines([{kind:'entry',price:cp.entry},{kind:'stop',price:cp.stop},{kind:'target',price:cp.target},{kind:'liquidation',price:cp.liquidation_price}]);else clearTradeLines();}
 open.forEach((s,i)=>{const row=document.querySelector(`[data-open-index="${i}"]`);if(row)row.onclick=()=>{document.querySelectorAll('#positions tr').forEach(x=>x.style.outline='');row.style.outline='1px solid #4da3ff';focusTrade(s.symbol,[{kind:'entry',price:s.entry},{kind:'stop',price:s.stop},{kind:'target',price:s.target},{kind:'liquidation',price:s.liquidation_price}]);};});
 document.querySelectorAll('.edit-position').forEach(btn=>btn.onclick=async(ev)=>{
  ev.stopPropagation();
  const sym=btn.dataset.editSymbol, pos=open.find(x=>x.symbol===sym);
  const notional=(Number(pos?.qty)||0)*(Number(pos?.entry)||0);
  const levRaw=prompt(`${sym} · Svertas (1–10×). Pozicijos nominalas ${money(notional)} USDT ir kiekis liks tokie patys; keisis tik rezervuotas MARGIN.`,String(Number(pos?.leverage)||1));
  if(levRaw===null)return;
  try{
   const rr=await fetch('/api/position/edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:sym,leverage:Number(levRaw)})});
   const out=await rr.json();if(!rr.ok)throw Error(out.error||'Nepavyko pakeisti pozicijos');
   await refresh();
  }catch(err){alert(err.message)}
 });
 document.querySelectorAll('.close-position').forEach(btn=>btn.onclick=async(ev)=>{
  ev.stopPropagation();
  const sym=btn.dataset.closeSymbol;
  if(!confirm(`${sym}: uždaryti visą aktyvią PAPER poziciją rinkos kaina? Bus apskaičiuoti slippage ir Bybit taker mokesčiai.`))return;
  btn.disabled=true; btn.textContent='WAIT…';
  try{
   const rr=await fetch('/api/position/close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({symbol:sym})});
   const out=await rr.json(); if(!rr.ok)throw Error(out.error||'Nepavyko pateikti uždarymo prašymo');
   alert(out.message||`${sym}: uždarymo prašymas pateiktas.`);
   await refresh();
  }catch(err){alert(err.message);btn.disabled=false;btn.textContent='CLOSE'}
 });
 let dec=d.decisions||[];liveAnalysisDecisions=dec;
 updateLivePortfolio(engineState,d.state||[]);
 document.getElementById('analysisCount').textContent=dec.length+' įrašų';
 renderUnifiedAnalysisTable();
 const openRows=(d.state||[]).filter(p=>Number(p.qty||0)>0);
  window.__tradeOpenRows=openRows;
 const closedRows=d.trades||[];
 const durationText=(a,b)=>{if(!a)return '—';const x=Date.parse(a),y=b?Date.parse(b):Date.now();if(!Number.isFinite(x)||!Number.isFinite(y)||y<x)return '—';const m=Math.floor((y-x)/60000),days=Math.floor(m/1440),hours=Math.floor((m%1440)/60),mins=m%60;return days?`${days}d ${hours}h`:(hours?`${hours}h ${mins}m`:`${mins}m`)};
 const pctText=(p,m)=>Number(m)>0?`${Number(p)/Number(m)*100>=0?'+':''}${(Number(p)/Number(m)*100).toFixed(2)}%`:'—';
 const rText=(p,qty,entry,initial)=>{const risk=Number(qty||0)*Math.abs(Number(entry||0)-Number(initial||0));return risk>0?`${(Number(p||0)/risk)>=0?'+':''}${(Number(p||0)/risk).toFixed(2)}R`:'—'};
 document.getElementById('tradeHistoryCount').textContent=`${openRows.length} aktyvūs · ${closedRows.length} uždaryti`;
 const openHtml=openRows.map((p,i)=>{
   const pnl=Number(p.net_pnl||0),dir=String(p.direction||'LONG').toUpperCase(),margin=Number(p.margin||0);
   const roiMargin=Number(p.initial_margin)||margin;
   const sourceLabel=String(p.strategy_source||'MAIN').startsWith('HULL_ALPHA')
    ? `<span class="sub">HULL ${strategyEsc(p.strategy_timeframe||'')} · MAIN PAPER</span>`:'';
   const r=rText(p.gross_pnl,p.initial_qty||p.qty,p.entry,p.initial_stop);
   return `<tr class="click-row" data-open-index="${i}" title="Paspausk aktyvią poziciją – atidaryti Trade Details">
   <td><span class="status-open">● OPEN</span><span class="sub">${durationText(p.entry_ts,null)}</span></td>
   <td><span class="mainval">${p.symbol||''}</span><span class="sub ${dir==='LONG'?'side-long':'side-short'}">${dir}</span>${sourceLabel}</td>
   <td class="date-cell" title="Pozicijos atidarymo laikas">${fmtDateTime(p.entry_ts)}</td>
   <td class="date-cell muted" title="Pozicija dar atidaryta">—</td>
   <td class="mainval">${fmtPrice(p.entry)}</td>
   <td class="mainval">${fmtPrice(p.last_price||p.entry)}</td>
   <td>${Number(p.qty||0).toFixed(5)}<span class="sub">Nominalas ${money((Number(p.qty)||0)*(Number(p.entry)||0))} USDT</span><span class="sub">${Number(p.leverage||1).toFixed(1)}x · MARGIN ${money(margin)} USDT</span></td>
   <td class="${pnl>=0?'positive':'negative'}"><strong class="history-pnl-value">${pnl>=0?'+':''}${money(pnl)} USDT</strong><span class="sub ${pnl>=0?'positive':'negative'}">${pctText(pnl,roiMargin)}</span></td>
   <td class="${pnl>=0?'positive':'negative'}">${r}</td>
   <td>${riskLevelCell(p.stop,p.target,p.entry,p.qty,dir,margin)}</td>
   <td>${Number(p.tp_activated||0)===1?'<span class="positive">● ACTIVE</span><span class="sub">1.5 ATR · po TP</span>':'<span class="muted">—</span><span class="sub">neaktyvuotas</span>'}</td>
   <td><span class="reason-tag">${p.analysis_status||'POSITION ACTIVE'}</span><span class="sub">${p.tp_activated?'TP reached · trailing':'SL/TP protection active'}</span></td></tr>`;
 }).join('');
 const closedHtml=closedRows.map((t,i)=>{
   const pnl=Number(t.pnl||0),margin=Number(t.margin||0),dir=String(t.direction||'LONG').toUpperCase();
   const r=rText(pnl,t.qty,t.entry,t.initial_stop);
   const sourceLabel=String(t.strategy_source||'MAIN').startsWith('HULL_ALPHA')
    ? `<span class="sub">HULL ${strategyEsc(t.strategy_timeframe||'')} · MAIN PAPER</span>`:'';
   const riskLevels=(t.entry_stop||t.target)?riskLevelCell(t.entry_stop,t.target,t.entry,t.qty,dir,margin):'—<span class="sub">senesniam sandoriui duomenų nėra</span>';
   const sizeMeta=margin>0?`${Number(t.leverage||1).toFixed(1)}x · ${money(margin)} USDT`:'istoriniai duomenys';
   return `<tr class="click-row" data-trade-index="${i}" title="Uždarytas sandoris – paspausk, kad parodytum įėjimą/išėjimą grafike">
   <td><span class="status-closed">CLOSED</span><span class="sub">${durationText(t.entry_ts,t.exit_ts)}</span></td>
   <td><span class="mainval">${t.symbol||''}</span><span class="sub ${dir==='LONG'?'side-long':'side-short'}">${dir}</span>${sourceLabel}</td>
   <td class="date-cell" title="Pozicijos atidarymo laikas">${fmtDateTime(t.entry_ts)}</td>
   <td class="date-cell" title="Pozicijos uždarymo laikas">${fmtDateTime(t.exit_ts)}</td>
   <td class="mainval">${fmtPrice(t.entry)}</td>
   <td class="mainval">${fmtPrice(t.exit)}</td>
   <td>${Number(t.qty||0).toFixed(5)}<span class="sub">${sizeMeta}</span></td>
   <td class="${pnl>=0?'positive':'negative'}"><strong class="history-pnl-value">${pnl>=0?'+':''}${money(pnl)} USDT</strong><span class="sub ${pnl>=0?'positive':'negative'}">${pctText(pnl,margin)}</span></td>
   <td class="${pnl>=0?'positive':'negative'}">${r}</td>
   <td class="risk-cell">${riskLevels}</td>
   <td>${String(t.reason||"").toUpperCase().includes("TRAILING_STOP")?'<span class="positive">● TRAILING STOP</span>':'<span class="muted">—</span><span class="sub">neužfiksuota</span>'}</td>
   <td><span class="reason-tag">${t.reason||'—'}</span></td></tr>`;
 }).join('');
 document.getElementById('tradeHistory').innerHTML=openHtml+closedHtml;
 closedRows.forEach((t,i)=>{const row=document.querySelector(`[data-trade-index="${i}"]`);if(row)row.onclick=()=>openTradeDetails(t.id);});
 openRows.forEach((p,i)=>{const row=document.querySelector(`[data-open-index="${i}"]`);if(row)row.onclick=()=>openTradeDetails(p.symbol,true);});
 const statNum=value=>{const n=Number(value);return Number.isFinite(n)?Math.max(0,n):0;};
 const wins=statNum(d.wins),losses=statNum(d.losses),be=statNum(d.breakevens),closed=statNum(d.closed_trades);
 const winRate=Number.isFinite(Number(d.win_rate))?Number(d.win_rate):0;
 document.getElementById('statWins').textContent=String(wins);
 document.getElementById('statLosses').textContent=String(losses);
 document.getElementById('statBreakeven').textContent=String(be);
 document.getElementById('winRate').textContent=winRate.toFixed(1)+'%';
 document.getElementById('tradeCount').textContent=String(closed);
 const unclassified=statNum(d.unclassified_closed);
 document.getElementById('outcomeHint').textContent=unclassified?`+ ${unclassified} neklasifikuoti`:'';
 document.getElementById('logs').innerHTML=d.logs.map(x=>`<div class="logline ${x.message.includes('ERROR')?'error':''}"><span style="color:#627994">${x.time}</span> ${x.message.replaceAll('<','&lt;')}</div>`).join('')||'Laukiama boto žurnalo…';
  if(Date.now()-equityLastRefreshAt>15000){loadEquityRange(equityRange,true);}
 }catch(e){document.getElementById('logs').textContent='DB / API klaida: '+e.message}
 finally{refreshInFlight=false}
}
document.getElementById('start').onclick=async()=>{const r=await fetch('/api/start',{method:'POST'});const d=await r.json();if(!r.ok)alert(d.error||'Nepavyko paleisti boto');else if(d.restarted)alert('PAPER variklis perkrautas su išsaugotais nustatymais. Atviros pozicijos atkurtos iš DB.');refresh()};
document.getElementById('stop').onclick=async()=>{const r=await fetch('/api/stop',{method:'POST'});const d=await r.json();if(!r.ok)alert(d.error||'Nepavyko pristabdyti');refresh()};


function strategyEsc(value){
 return String(value??'').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
}
function strategyNum(value,digits=2,suffix=''){
 if(value===null||value===undefined||value==='')return '—';
 const n=Number(value);return Number.isFinite(n)?n.toFixed(digits)+suffix:'—';
}
function strategyDate(value){
 if(!value)return '—';const d=new Date(value);return Number.isNaN(d.getTime())?String(value):d.toLocaleString('lt-LT',{timeZone:'Europe/Vilnius'});
}
function strategyMetric(value,digits=2,suffix=''){
 if(value===null||value===undefined||value==='')return '—';
 const n=Number(value);if(!Number.isFinite(n))return String(value)==='Infinity'?'∞':'—';return n.toFixed(digits)+suffix;
}
function strategyPf(value){if(value===null||value===undefined||value==='')return '—';if(String(value)==='∞'||Number(value)===Infinity)return '∞';return strategyMetric(value,2);}
function strategyPnl(value){if(value===null||value===undefined||value==='')return '—';const n=Number(value);return Number.isFinite(n)?`${n>=0?'+':''}${n.toFixed(2)} USDT`:'—';}
function strategyStatus(row){
 const state=String(row.state||'LAUKIA DUOMENŲ');
 const cls=state==='GYVA LOGIKA'?'active':state==='TESTUOJAMA'?'testing':state==='PAUZUOTA'?'paused':'waiting';
 return `<span class="strategy-status ${cls}">${strategyEsc(state)}</span>`;
}
const hullSettingGroups=[
 {title:'Bendri indikatoriai ir HULL 5m',fields:[
  {key:'hull_hma_length',label:'HMA ilgis',min:2,max:200,step:1},
  {key:'hull_hma_multiplier',label:'HMA daugiklis',min:0.1,max:5,step:0.1},
  {key:'hull_alpha_multiplier',label:'AlphaTrend ATR daugiklis',min:0.1,max:5,step:0.1},
  {key:'hull_alpha_period',label:'AlphaTrend periodas',min:2,max:300,step:1},
  {key:'hull_5m_symbol_limit',label:'5m rinkų limitas (0 = visos)',min:0,max:1000,step:1},
  {key:'hull_5m_poll_seconds',label:'5m min. intervalas tarp ciklų, sekundės',min:20,max:600,step:5},
  {key:'hull_5m_max_entry_delay_seconds',label:'5m signalo galiojimas, sekundės',min:30,max:600,step:5},
  {key:'hull_5m_max_entry_gap_atr',label:'5m maks. įėjimo nuokrypis, ATR',min:0.05,max:2,step:0.05},
  {key:'hull_5m_require_mtf_alignment',label:'Reikalauti 15m / 1h / 4h sutapimo',type:'checkbox'},
  {key:'hull_5m_target_r',label:'5m TP, R',min:0.25,max:10,step:0.25},
  {key:'hull_5m_margin_pct',label:'5m MARGIN, % equity',min:0.1,max:25,step:0.1},
  {key:'hull_5m_leverage',label:'5m svertas',min:1,max:10,step:0.5},
  {key:'hull_5m_max_hold_hours',label:'5m maks. laikymo laikas, val.',min:0.25,max:168,step:0.25}
 ]},
 {title:'Supertrend · 5m / 15m ir rinkos grafikas · tik stebėjimui',fields:[
  {key:'st_period',label:'ATR periodas',min:1,max:299,step:1},
  {key:'st_multiplier',label:'ATR daugiklis',min:0.1,max:100,step:0.1},
  {key:'st_source',label:'Kainos šaltinis',type:'select',choices:['HL2','OPEN','HIGH','LOW','CLOSE','HLC3','OHLC4']},
  {key:'st_change_atr',label:'Wilder ATR (išjungus – SMA)',type:'checkbox'},
  {key:'st_show_signals',label:'BUY / SELL žymos grafike',type:'checkbox'},
  {key:'st_highlight',label:'Spalvinti tendencijos zoną',type:'checkbox'}
 ]},
 {title:'HULL 15m TP ir pozicijos dydis',fields:[
  {key:'hull_15m_symbol_limit',label:'15m rinkų limitas (0 = visos)',min:0,max:1000,step:1},
  {key:'hull_15m_poll_seconds',label:'15m min. intervalas tarp ciklų, sekundės',min:30,max:600,step:5},
  {key:'hull_15m_max_entry_delay_seconds',label:'15m signalo galiojimas, sekundės',min:30,max:900,step:5},
  {key:'hull_15m_breakeven_roi_pct',label:'Perkelti SL į breakeven nuo ROI, % MARGIN',min:0,max:1000,step:5},
  {key:'hull_15m_tp_roi_pct',label:'TP, neto ROI nuo MARGIN, %',min:20,max:1000,step:5},
  {key:'hull_15m_tp_fraction',label:'Uždaryti TP dalį, 0.05–0.95',min:0.05,max:0.95,step:0.05},
  {key:'hull_15m_margin_pct',label:'15m MARGIN, % equity',min:0.1,max:25,step:0.1},
  {key:'hull_15m_leverage',label:'15m svertas',min:1,max:10,step:0.5},
  {key:'hull_15m_max_hold_hours',label:'15m maks. laikymo laikas, val. (0 = neribotas)',min:0,max:168,step:0.25}
 ]},
 {title:'Bendra abiejų HULL portfelių rizika',fields:[
  {key:'hull_stop_atr',label:'Pradinis SL, ATR',min:0.2,max:10,step:0.1},
  {key:'hull_post_tp_trail_atr',label:'TP aktyvavus: trailing, ATR',min:0.2,max:10,step:0.1},
  {key:'hull_max_stop_price_pct',label:'Maks. stop plotis nuo kainos, %',min:0.1,max:20,step:0.1},
  {key:'hull_max_open_positions',label:'Maks. atvirų pozicijų portfelyje',min:1,max:20,step:1},
  {key:'hull_max_total_margin_pct',label:'Maks. bendra rezervuota MARGIN, % equity',min:0.1,max:50,step:0.1},
  {key:'hull_fee_rate',label:'Taker mokestis, dalis',min:0,max:0.01,step:0.00005},
  {key:'hull_slippage',label:'Praslydimas, dalis',min:0,max:0.01,step:0.00005},
  {key:'hull_cooldown_minutes',label:'Po uždarymo pauzė, minutės',min:0,max:1440,step:5}
 ]}
];
let hullSettingsDirty=false;
function renderHullSettingFields(settings){
 const host=document.getElementById('hullConfigFields');if(!host)return;
 host.innerHTML=hullSettingGroups.map(group=>`<div style="border:1px solid var(--line);border-radius:10px;padding:12px;margin-top:10px">
  <h4 style="margin:0 0 10px">${strategyEsc(group.title)}</h4>
  <div class="market-grid" style="grid-template-columns:repeat(auto-fit,minmax(190px,1fr))">
   ${group.fields.map(field=>{
    const value=settings[field.key];
    if(field.type==='select')return `<label class="market-option" style="display:block"><small>${strategyEsc(field.label)}</small><select id="hullCfg-${field.key}">${field.choices.map(v=>`<option ${v===value?'selected':''}>${v}</option>`).join('')}</select></label>`;
    if(field.type==='checkbox')return `<label class="market-option" style="display:flex;align-items:center;gap:9px"><input id="hullCfg-${field.key}" type="checkbox" ${value?'checked':''}><span>${strategyEsc(field.label)}</span></label>`;
    return `<label class="market-option" style="display:block"><small>${strategyEsc(field.label)}</small><input id="hullCfg-${field.key}" type="number" min="${field.min}" max="${field.max}" step="${field.step}" value="${strategyEsc(value)}" style="display:block;width:100%;margin-top:7px;padding:10px;border-radius:8px;background:#081321;border:1px solid var(--line);color:var(--text)"></label>`;
   }).join('')}
  </div>
 </div>`).join('');
 host.querySelectorAll('input,select').forEach(input=>input.addEventListener('input',()=>{hullSettingsDirty=true;}));
}
function updateHullConfigEngineState(data){
 const state=document.getElementById('hullConfigEngineState');
 const save=document.getElementById('saveHullConfig');
 if(!state)return;
 const running=Boolean(data.engine_running),paused=Boolean(data.trading_paused);
 state.className=`strategy-status ${!running?'waiting':paused?'paused':'active'}`;
 state.textContent=!running?'Variklis sustabdytas':paused?'Pauzuota · galima keisti':'Veikia · pirmiausia pauzuok';
 if(save)save.disabled=running&&!paused;
}
function applyHullSettings(data){
 updateHullConfigEngineState(data);
 if(data.config?.settings&&!hullSettingsDirty)renderHullSettingFields(data.config.settings);
}
async function loadHullSettings(){
 const message=document.getElementById('hullConfigMessage');
 try{
  const response=await fetch('/api/hull-paper',{cache:'no-store'}),data=await response.json();
  if(!response.ok||data.ok!==true)throw new Error(data.error||`HTTP ${response.status}`);
  applyHullSettings(data);
  if(message&&!hullSettingsDirty)message.textContent='';
 }catch(error){
  const host=document.getElementById('hullConfigFields');
  if(host)host.innerHTML=`<div class="analysis-note">HULL nustatymai nepasiekiami: ${strategyEsc(error.message)}</div>`;
 }
}
function hullSettingsPayload(){
 const settings={};
 hullSettingGroups.forEach(group=>group.fields.forEach(field=>{
  const input=document.getElementById(`hullCfg-${field.key}`);
  if(!input)return;
  settings[field.key]=field.type==='checkbox'?input.checked:field.type==='select'?input.value:Number(input.value);
 }));
 return settings;
}
document.getElementById('saveHullConfig')?.addEventListener('click',async()=>{
 const button=document.getElementById('saveHullConfig'),message=document.getElementById('hullConfigMessage');
 button.disabled=true;message.textContent='Saugoma…';
 try{
  const response=await fetch('/api/hull-paper/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({settings:hullSettingsPayload()})});
  const data=await response.json();
  if(!response.ok||data.ok!==true)throw new Error(data.error||`HTTP ${response.status}`);
  hullSettingsDirty=false;renderHullSettingFields(data.config.settings);loadMarket();
  message.textContent=data.message||'Nustatymai išsaugoti.';
 }catch(error){
  message.textContent=error.message;
 }finally{
  button.disabled=false;
  const response=await fetch('/api/hull-paper',{cache:'no-store'}).catch(()=>null);
  if(response){const data=await response.json().catch(()=>null);if(data?.ok)updateHullConfigEngineState(data);}
 }
});
async function loadStrategies(){
 const host=document.getElementById('strategyVersionGroups');if(!host)return;
 const openDetails=new Set([...host.querySelectorAll('details[data-strategy-details][open]')].map(x=>x.dataset.strategyDetails));
 try{
  const response=await fetch('/api/strategies',{cache:'no-store',headers:{'Cache-Control':'no-cache'}});
  const data=await response.json();if(!response.ok||data.ok!==true)throw new Error(data.error||`HTTP ${response.status}`);
  const overview=data.overview||{},groups=Array.isArray(data.version_groups)?data.version_groups:[];
  const num=(v)=>Number(v||0).toLocaleString('lt-LT');
  const safePnlClass=(v)=>Number(v||0)>=0?'positive':'negative';
  const stats=(m,kind)=>{
   m=m||{};
   const cells=[
    ['Signalai',num(m.signals)],
    [kind==='forward'?'Uždaryta':'Užbaigta',num(m.completed)],
    [kind==='forward'?'Atvira':'Nepilni',num(m.incomplete)],
    ['Win Rate',strategyMetric(m.win_rate,1,'%')],
    ['Vid. ROI',strategyMetric(m.avg_roi,2,'%')],
    ['Profit Factor',strategyPf(m.profit_factor)],
    ['Net P/L',strategyPnl(m.pnl)]
   ];
   if(kind==='forward')cells.push(['Max Drawdown',strategyMetric(m.max_dd,2,'%')]);
   return `<div class="strategy-metric-stack">${cells.map(([label,value])=>`<div class="strategy-metric-item"><small>${label}</small><b class="${label==='Net P/L'?safePnlClass(m.pnl):''}">${strategyEsc(value)}</b></div>`).join('')}</div>`;
  };
  document.getElementById('strategyKpis').innerHTML=[
   ['Unikalios strategijos',num(overview.strategy_count)],
   ['Istoriniai signalai',num(overview.history_signals)],
   ['PAPER uždarytos pozicijos',num(overview.forward_closed)],
   ['Strategijų PAPER P/L',strategyPnl(overview.forward_pnl)],
   ['Pagrindinio boto sandoriai',num(overview.paper_trades)],
   ['Pagrindinio boto P/L',strategyPnl(overview.paper_pnl)]
  ].map(([label,value])=>`<div class="strategy-kpi"><small>${label}</small><b>${strategyEsc(value)}</b></div>`).join('');
  const meta=document.getElementById('strategyAutoMeta');
  const scan=data.scan||{};
  const scanText=scan.running?'istorija perskaičiuojama…':(scan.finished_at?`paskutinis perskaičiavimas ${strategyDate(scan.finished_at)}${scan.error?' · klaida: '+scan.error:''}`:'laukiama pirmojo nuskaitymo');
  if(meta)meta.textContent=`Automatinis atnaujinimas kas 15 s · ${scanText} · istorija ${strategyDate(overview.history_first_ts)} – ${strategyDate(overview.history_last_ts)} (${num(overview.history_samples)} įrašų / ${num(overview.symbols)} porų) · PAPER stebėjimas ${strategyDate(overview.forward_first_ts)} – ${strategyDate(overview.forward_last_ts)}. Pagrindinio boto P/L rodomas atskirai ir nepriskiriamas eksperimentinėms strategijoms.`;
  if(!groups.length){host.innerHTML='<div class="card tablecard"><div class="analysis-note">Versijų istorija dar tuščia. Pirmasis duomenų nuskaitymas bus įrašytas automatiškai.</div></div>';return;}
  const historyGroup=(g)=>{
   const rows=Array.isArray(g.strategies)?g.strategies:[];
   const histMeta=g.history_meta||{},fwdMeta=g.forward_meta||{};
   const body=rows.map(row=>{
    const h=row.historical||{},f=row.forward||{};
    const toggle=row.locked?'<span class="muted">Pagrindinio boto logika</span>':`<button class="strategy-inline-toggle strategy-forward-toggle ${row.enabled?'pause':'start'}" data-forward-toggle="${strategyEsc(row.key)}" data-enabled="${row.enabled?'1':'0'}">${row.enabled?'Pauzė':'Įjungti'}</button>`;
    const scenarioRows=(h.scenarios||[]).map(sc=>{
     const exitDetail=sc.target_roi_pct===null
       ?`TP aktyvuota: ${num(sc.tp_activated)} · pradinis SL: ${num(sc.initial_stop_hits)} · trailing SL: ${num(sc.trailing_stop_hits)}`
       :`TP: ${num(sc.wins)} · SL: ${num(sc.losses)} · nepilni: ${num(sc.incomplete)} · platus SL: ${num(sc.wide_stop)}`;
     return `<tr><td><b>${strategyEsc(sc.scenario||'Scenarijus')}</b></td><td class="num">${num(sc.signals)}</td><td class="num">${num(sc.completed)}</td><td class="num">${strategyMetric(sc.win_rate,1,'%')}</td><td class="num">${strategyMetric(sc.avg_roi,2,'%')}</td><td class="num">${strategyPf(sc.profit_factor)}</td><td class="num ${Number(sc.pnl||0)>=0?'green':'red'}">${strategyPnl(sc.pnl)}</td><td>${strategyEsc(exitDetail)}</td></tr>`;
    }).join('');
    const scenarioHtml=scenarioRows
      ?`<div class="tablewrap"><table class="strategy-table strategy-scenario-table"><thead><tr><th>Išėjimo scenarijus</th><th>Signalai</th><th>Užbaigta</th><th>Win Rate</th><th>Vid. ROI</th><th>PF</th><th>Net P/L</th><th>Rezultato sudėtis</th></tr></thead><tbody>${scenarioRows}</tbody></table></div>`
      :'<div class="analysis-note">Scenarijų suvestinė atsiras po istorinio perskaičiavimo.</div>';
    const rules=(row.rules||[]).length?`<ul>${row.rules.map(x=>`<li>${strategyEsc(x)}</li>`).join('')}</ul>`:'<div class="muted">Taisyklės neaprašytos.</div>';
    const research=`<span class="strategy-research-tag ${strategyEsc(row.research_kind||'neutral')}">${strategyEsc(row.research_badge||'Vertinama')}</span>`;
    const nameCell=`<div class="strategy-strategy-name">${strategyEsc(row.name||row.key)}</div><div class="muted" style="font-size:9px">${strategyEsc(row.key)}</div><div style="margin-top:5px">${strategyStatus(row)}</div>${research}<details class="strategy-version-details" data-strategy-details="${strategyEsc(g.version)}:${strategyEsc(row.key)}"><summary>Taisyklės ir scenarijų rezultatai</summary><div class="strategy-detail-grid"><div class="strategy-detail-panel"><h4>Strategijos logika</h4>${rules}</div><div class="strategy-detail-panel"><h4>Išėjimo scenarijų palyginimas</h4>${scenarioHtml}</div></div></details>`;
    return `<tr>
     <td>${nameCell}</td>
     <td>${strategyEsc(row.category_label||'Įėjimo strategija')}<br><span class="muted">${strategyEsc(row.side||'LONG + SHORT')}</span></td>
     <td>${stats(h,'history')}</td>
     <td>${stats(f,'forward')}</td>
     <td>${toggle}</td>
    </tr>`;
   }).join('');
   const histRange=`${strategyDate(histMeta.first_ts)} – ${strategyDate(histMeta.last_ts)}`;
   const forwardRange=`${strategyDate(fwdMeta.first_candle_ts)} – ${strategyDate(fwdMeta.last_candle_ts)}`;
   return `<div class="card strategy-version">
    <div class="strategy-version-head"><div><h3>VERSIJA ${strategyEsc(g.version)}</h3><div class="strategy-version-meta">Pradėta: ${strategyDate(g.first_seen_at)} · atnaujinta: ${strategyDate(g.updated_at)}</div></div><span class="strategy-status ${g.version===data.version?'active':'reference'}">${g.version===data.version?'AKTYVI VERSIJA':'ANKSTESNĖ VERSIJA'}</span></div>
    <div class="strategy-version-meta-line"><span class="strategy-meta-chip">Visa istorija: <b>${histRange}</b></span><span class="strategy-meta-chip"><b>${num(histMeta.samples||0)}</b> rinkos įrašų · <b>${num(histMeta.symbols||0)}</b> porų</span><span class="strategy-meta-chip">Nuolatinis PAPER: <b>${forwardRange}</b></span><span class="strategy-meta-chip"><b>${num(fwdMeta.symbols_observed||0)}</b> stebimų porų</span></div>
    <div class="tablewrap"><table class="strategy-table strategy-version-table"><thead><tr><th>Strategija / vertinimas</th><th>Tipas / kryptis</th><th>Visa istorija</th><th>Nuolatinis PAPER</th><th>Valdymas</th></tr></thead><tbody>${body||'<tr><td colspan="5">Šioje versijoje nėra užregistruotų strategijų.</td></tr>'}</tbody></table></div>
    <div class="strategy-version-meta" style="margin-top:10px">Istoriniai rezultatai paremti snapshot duomenimis, o ne pilnu OHLC žvakių archyvu. Išėjimo scenarijų palyginime matomi +40 %, +80 %, +130 % ROI ir 2R → BE → 1,5 ATR trailing modeliai. Teigiamas istorinis rezultatas nėra pelningumo garantija; eksperimentinės strategijos lieka izoliuotame PAPER stebėjime.</div>
   </div>`;
  };
  host.innerHTML=groups.map(historyGroup).join('');
  host.querySelectorAll('details[data-strategy-details]').forEach(x=>{if(openDetails.has(x.dataset.strategyDetails))x.open=true;});
 }catch(error){
  host.innerHTML=`<div class="card tablecard"><div class="negative">Nepavyko įkelti strategijų: ${strategyEsc(error.message)}</div></div>`;
  console.error('Strategy page error:',error);
 }
}

async function setForwardStrategy(button){
 const key=button.dataset.forwardToggle,enabled=button.dataset.enabled!=='1';button.disabled=true;
 try{
  const response=await fetch('/api/strategies/toggle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key,enabled})});
  const result=await response.json();if(!response.ok||result.ok!==true)throw new Error(result.error||'Nepavyko pakeisti testo būsenos');
  await loadStrategies();
 }catch(error){button.disabled=false;alert(error.message);}
}
document.getElementById('strategyVersionGroups')?.addEventListener('click',event=>{
 const button=event.target.closest('[data-forward-toggle]');if(button)setForwardStrategy(button);
});

let analysisSelectedTradeId=null;
let livePositions=new Map();
let liveAnalysisDecisions=[];
let liveAnalysisReviews=[];

let liveHullFrames={},liveHullLoading=false;
let selectedMarketAnalysisSymbol='';
const sharedLensLabels={LENS_LIQUIDITY_SWEEP:'Liquidity Sweep',LENS_FAILED_BREAKOUT:'Failed Breakout',LENS_BREAKOUT_RETEST:'Breakout + Retest',LENS_FVG_ORDER_BLOCK:'FVG + Order Block',LENS_VWAP_ANALYSIS:'VWAP Analysis',LENS_RELATIVE_STRENGTH:'Relative Strength',LENS_BTC_CORRELATION:'BTC Correlation',LENS_CVD_DIVERGENCE:'CVD Divergence',LENS_OPEN_INTEREST:'Open Interest',LENS_VOLATILITY_SQUEEZE:'Volatility Squeeze',LENS_MEAN_REVERSION:'Mean Reversion',LENS_TREND_PULLBACK:'Trend Pullback',LENS_MARKET_STRUCTURE_SHIFT:'Market Structure Shift',LENS_LIQUIDATION_CASCADE:'Liquidation Cascade',LENS_STATISTICAL_MOMENTUM:'Statistical Momentum'};
const sharedLensOrder=Object.keys(sharedLensLabels).reduce((order,key,index)=>{order[key]=index;return order;},{});
const hullAnalysisFormat=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const hullClock=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const hullCloseFormat=new Intl.DateTimeFormat('lt-LT',{timeZone:'Europe/Vilnius',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
function hullCloseTime(ts,format=hullCloseFormat){
 const ms=Date.parse(ts||'');
 // Bybit stores the last millisecond before the interval boundary.
 return Number.isFinite(ms)?format.format(ms+(ms%1000===999?1:0)):'—';
}
function hullSideText(value){
 const text=({UP:'↑ UP',DOWN:'↓ DOWN',FLAT:'→ Lygu',BUY:'BUY',SELL:'SELL'})[value]||'—';
 const color=value==='BUY'||value==='UP'?'green':value==='SELL'||value==='DOWN'?'red':'muted';
 return `<b class="${color}">${strategyEsc(text)}</b>`;
}
function hullState(x,tf){
 const pending=!!x.label&&x.label_ts===x.candle_ts;
 const fresh=!!x.confirmed&&x.confirmed_ts===x.candle_ts;
 const lagging=Date.now()-Date.parse(x.candle_ts)>Number.parseInt(tf,10)*60000+1000;
 return {pending,fresh,lagging};
}
function hullOutcome(x){
 const reason=x.reason||'';
 if(x.status==='HULL_FILTERED'){
  if(/is stale/i.test(reason))return 'Atmesta · per vėlu';
  if(/historical/i.test(reason))return 'Atmesta · sena žvakė';
  if(/higher-timeframe conflict/i.test(reason))return 'Atmesta · tendencijos';
  if(/Hull direction/i.test(reason))return 'Atmesta · HULL nesutapo';
  if(/live price moved/i.test(reason))return 'Atmesta · kaina pakito';
  return 'Atmesta pagal filtrus';
 }
 if(x.status==='BLOCKED'){
  if(/trading paused/i.test(reason))return 'Neatidaryta · pauzė';
  if(/cooldown/i.test(reason))return 'Neatidaryta · po uždarymo';
  if(/max opened trades|capacity/i.test(reason))return 'Neatidaryta · limitas';
  return 'Įėjimas užblokuotas';
 }
 return ({OPENED:x.confirmed==='BUY'?'Atidaryta LONG':'Atidaryta SHORT',POSITION_MANAGED:'Valdyta pozicija',POSITION_CLOSED_NO_REENTRY:'Pozicija uždaryta'})[x.status]||'';
}
function renderHullDetails(frames){
 const rows=['5m','15m'].map(tf=>{
  const x=frames?.[tf];
  if(!x)return `<div class="shared-analysis-tf-card">${tf} · nėra duomenų</div>`;
  const {pending,fresh,lagging}=hullState(x,tf);
  const hullValue=x.hull==null?'—':fmtPrice(x.hull),alphaValue=x.alpha_trend==null?'—':fmtPrice(x.alpha_trend);
  const outcome=hullOutcome(x);
  return `<div class="shared-analysis-tf-card"><b>${tf} · ${hullCloseTime(x.candle_ts)} ${lagging?'<span class="pending">· duomenys vėluoja</span>':''}</b>
   <div>HULL ${hullSideText(x.hull_direction)} · ${hullValue}</div>
   <div>Supertrend ${hullSideText(x.st_direction)} · ${x.st_value==null?'—':fmtPrice(x.st_value)}</div>
   <small>Paskutinis posūkis ${hullSideText(x.st_label)} · ${hullCloseTime(x.st_label_ts)}</small>
   <div>AlphaTrend ${hullSideText(x.label)} · ${alphaValue}</div>
   <small>Žyma ${hullCloseTime(x.label_ts)} ${pending?'· laukiama kitos žvakės':''}<br>
   Paskutinis patvirtinimas ${hullSideText(x.confirmed)} · ${hullCloseTime(x.confirmed_ts)} ${fresh?'· šioje žvakėje':''}
   ${outcome?`<br>PAPER · ${outcome} · ${strategyEsc(x.reason||'')}`:''}</small></div>`;
 }).join('');
 return `<div class="hull-details">${rows}</div>`;
}
function renderSharedMarketAnalysis(bundle,mode='LATEST'){
 const hullHtml=mode==='LATEST'?renderHullDetails(bundle?.hull_indicators):'';
 const a=bundle?.analysis||{};
 if(!a.available){
  const snap=bundle?.snapshot||null;
  const fmtSnap=(v)=>v===null||v===undefined||v===''?'—':Number.isFinite(Number(v))?Number(v).toFixed(4):'—';
  return `<div class="shared-analysis-panel"><div class="shared-analysis-meta"><b>${strategyEsc(bundle?.symbol||a.symbol||'—')}</b><span>Šiam laikui nėra išsaugotų LENS filtrų</span></div>${hullHtml}<div class="shared-analysis-decision">Istorinių patvirtinimų neišgalvojame.${snap?`<br><b>Pagrindinės DB snapshot:</b> ${strategyEsc(strategyDate(snap.ts)||'—')} · kaina ${fmtSnap(snap.price)} · RSI ${fmtSnap(snap.rsi)} · ADX ${fmtSnap(snap.adx)} · MACD ${fmtSnap(snap.macd_hist)} · ATR ${fmtSnap(snap.atr)} · Volume ${fmtSnap(snap.volume_ratio)}x<br>${strategyEsc(snap.gate_reason||snap.rationale||'')}`:' Nėra ir pagrindinės DB snapshot šiam laikui.'}</div></div>`;
 }
 const fmt=(v,d=1)=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'—':Number(v).toFixed(d);
 const tf=a.timeframes||{},dec=bundle.decision||null,snap=bundle.snapshot||null,dirs=a.directions||{};
 const timeCards=['15m','1h','4h'].map(k=>{
  const x=tf[k]||{},trend=String(x.trend||'UNKNOWN').toUpperCase();
  const c=trend==='BULLISH'?'shared-analysis-pass':trend==='BEARISH'?'shared-analysis-reject':'';
  return `<div class="shared-analysis-tf-card"><b>${k} · <span class="${c}">${strategyEsc(trend)}</span></b><small>Close ${fmt(x.close,6)} · EMA20 ${fmt(x.ema20,6)} · EMA50 ${fmt(x.ema50,6)}<br>RSI ${fmt(x.rsi)} · ADX ${fmt(x.adx)} · MACD ${fmt(x.macd_hist,5)} · Volume ${fmt(x.volume_ratio,2)}x</small></div>`;
 }).join('');
 const directionCards=['LONG','SHORT'].map(dir=>{
  const d=dirs[dir]||{filters:[],passed:0,evaluated:0};
  const filters=(d.filters||[]).slice().sort((x,y)=>(sharedLensOrder[x.key]??99)-(sharedLensOrder[y.key]??99));
  return `<div class="shared-analysis-direction"><div class="shared-analysis-direction-head"><b class="${dir==='LONG'?'shared-analysis-pass':'shared-analysis-reject'}">${dir}</b><span>${Number(d.passed||0)}/${Number(d.evaluated||0)} PASS</span></div>${filters.map(f=>`<details class="shared-analysis-filter"><summary><b>${strategyEsc(f.name||sharedLensLabels[f.key]||f.key)}</b><span class="${f.passed?'shared-analysis-pass':'shared-analysis-reject'}">${f.passed?'PASS':'REJECT'} · ${fmt(f.score,0)}%</span></summary><small>${strategyEsc(f.reason||'Paaiškinimas neišsaugotas.')}</small></details>`).join('')||'<div class="muted">Šiai krypčiai nėra išsaugotų filtrų.</div>'}</div>`;
 }).join('');
 const decisionHtml=dec?`<details class="shared-analysis-extra"><summary><b>Sprendimų žurnalas · ${strategyEsc(dec.source||"PAPER")}</b><span>${strategyEsc(dec.action||'—')} · ${['AI','LOCAL'].includes(dec.source)&&dec.confidence!=null?fmt(Number(dec.confidence)*100,0)+'% · ':''}${strategyEsc(strategyDate(dec.ts)||'')}</span></summary><div class="shared-analysis-decision">${strategyEsc(dec.reason||'Sprendimo paaiškinimas neišsaugotas.')}</div></details>`:'';
 const snapshotHtml=snap?`<details class="shared-analysis-extra"><summary><b>Rinkos snapshot</b><span>${strategyEsc(strategyDate(snap.ts)||'—')} · ${fmt(snap.price,6)}</span></summary><div class="shared-analysis-decision">RSI ${fmt(snap.rsi)} · ADX ${fmt(snap.adx)} · MACD ${fmt(snap.macd_hist,5)} · ATR ${fmt(snap.atr,6)} · Volume ${fmt(snap.volume_ratio,2)}x<br>${strategyEsc(snap.gate_reason||snap.rationale||'')}</div></details>`:'';
 const lensNotice=a.lens_version==='1.0'
  ?'<div class="shared-analysis-decision">Išsaugotas Lens 1.0 įėjimo įvertinimas: po 5 filtrus kiekvienai krypčiai. Lens 2.0 įėjimo metu nebuvo įvertintas (0/15 išsaugotų), todėl jo rezultatų nepriskiriame atgaline data.</div>'
  :a.lens_version==='INCOMPLETE'
   ?'<div class="shared-analysis-decision">Įėjimo Lens paketas nepilnas. Rodomi tik faktiškai išsaugoti filtrai; trūkstami filtrai nelaikomi įvertintais.</div>':'';
 const versionLabel=a.lens_version?` · Lens ${strategyEsc(a.lens_version)}`:'';
 return `<div class="shared-analysis-panel"><div class="shared-analysis-meta"><b>${strategyEsc(a.symbol||bundle.symbol||'—')}</b><span>${mode==='ENTRY'?'Analizė sandorio atidarymo metu':'Naujausia išsaugota analizė'}${versionLabel} · ${strategyEsc(strategyDate(a.candle_ts)||'—')}</span><span>LONG ${Number(dirs.LONG?.passed||0)}/${Number(dirs.LONG?.evaluated??15)} · SHORT ${Number(dirs.SHORT?.passed||0)}/${Number(dirs.SHORT?.evaluated??15)}</span></div>${lensNotice}${hullHtml}<div class="shared-analysis-tf">${timeCards}</div><div class="shared-analysis-directions">${directionCards}</div>${decisionHtml}${snapshotHtml}</div>`;
}
async function loadSharedMarketAnalysis(symbol,atTs,targetId,mode='LATEST'){
 const target=document.getElementById(targetId);if(!target)return;
 const sym=String(symbol||'').trim().toUpperCase();if(!sym){target.innerHTML='<div class="muted">Pasirink valiutą.</div>';return;}
 target.innerHTML='<div class="muted">Kraunama bendra 15m / 1h / 4h analizė…</div>';
 try{const url='/api/market-analysis/'+encodeURIComponent(sym)+(atTs?'?at='+encodeURIComponent(atTs):'');const response=await fetch(url,{cache:'no-store'});const bundle=await response.json();if(!response.ok||bundle.ok!==true)throw new Error(bundle.error||`HTTP ${response.status}`);target.innerHTML=renderSharedMarketAnalysis(bundle,mode);const fold=target.closest('details'),label=fold?.querySelector('[data-analysis-fold-label]'),a=bundle.analysis||{},dirs=a.directions||{};if(label&&a.available)label.textContent=`${sym} · 15m / 1h / 4h · LONG ${Number(dirs.LONG?.passed||0)}/${Number(dirs.LONG?.evaluated??15)} · SHORT ${Number(dirs.SHORT?.passed||0)}/${Number(dirs.SHORT?.evaluated??15)}`;return bundle;}catch(error){target.innerHTML=`<div class="negative">Analizės nepavyko gauti: ${strategyEsc(error.message)}</div>`;const fold=target.closest('details'),label=fold?.querySelector('[data-analysis-fold-label]');if(label)label.textContent=`${sym} · analizės nepavyko gauti`;return null;}
}
function loadTradeEntryAnalysis(trade){
 const a=trade?.entry_lens_analysis;
 const target=document.getElementById('tdSharedMarketAnalysis');
 if(!a?.available||!target)return loadSharedMarketAnalysis(trade.symbol,trade.entry_ts,'tdSharedMarketAnalysis','ENTRY');
 const bundle={symbol:trade.symbol,analysis:a};
 target.innerHTML=renderSharedMarketAnalysis(bundle,'ENTRY');
 const label=target.closest('details')?.querySelector('[data-analysis-fold-label]'),dirs=a.directions||{};
 if(label)label.textContent=`${trade.symbol} · Lens ${a.lens_version||'?' } · LONG ${Number(dirs.LONG?.passed||0)}/${Number(dirs.LONG?.evaluated??15)} · SHORT ${Number(dirs.SHORT?.passed||0)}/${Number(dirs.SHORT?.evaluated??15)}`;
 return bundle;
}
async function openSharedMarketAnalysis(symbol){
 const sym=String(symbol||'').toUpperCase();if(!sym)return;selectedMarketAnalysisSymbol=sym;
 const fold=document.getElementById('analysisEntryAnalysis');if(fold)fold.open=true;
 const input=document.getElementById('analysisSymbolInput');if(input)input.value=sym;
 const nav=document.querySelector('.nav[data-page="analysisView"]');if(nav&&!nav.classList.contains('active'))nav.click();
 await loadSharedMarketAnalysis(sym,null,'analysisSharedPanel','LATEST');
}
function updateLivePortfolio(engine,positions){
 const banner=document.getElementById('liveEngine');
 banner.className='live-engine '+(engine==='RUNNING'?'green':'pending');
 banner.textContent=({PAUSED:'Ⅱ Nauji įėjimai pristabdyti',RUNNING:'● PAPER veikia',STOPPED:'PAPER sustabdytas'})[engine]||'';
 const next=new Map(positions.filter(p=>Number(p.qty)>0).map(p=>[p.symbol,[p.direction,p.strategy_timeframe].filter(Boolean).join(' · ')]));
 if(next.size!==livePositions.size||[...next].some(([sym,value])=>livePositions.get(sym)!==value)){
  livePositions=next;
  renderLiveAnalysisTable();
 }
}
function liveInterval(tf,x){
 const {pending,fresh,lagging}=hullState(x,tf);
 // An unconfirmed label must never inherit the preceding signal's PAPER decision.
 const matches=x.label&&x.label===x.confirmed&&x.confirmed_ts>x.label_ts;
 const result=matches?hullOutcome(x):'';
 const recent=fresh&&!lagging&&matches;
 const rejected=matches&&['BLOCKED','HULL_FILTERED'].includes(x.status);
 const line=(content,title='',cls='')=>`<div class="live-line ${cls}" title="${strategyEsc(title)}">${content}</div>`;
 const analyzedAt=Date.parse(x.analyzed_at||'');
 const close=hullCloseTime(x.candle_ts,hullClock);
 const labelTime=hullCloseTime(x.label_ts);
 const label=x.label==='BUY'||x.label==='SELL'?`<span class="pill ${x.label}">${x.label}</span>`:'—';
 const stFlip=x.st_label_ts&&x.st_label_ts===x.candle_ts&&['BUY','SELL'].includes(x.st_label);
 const stCell=stFlip?`<span class="pill ${x.st_label}">${x.st_label}</span>`:hullSideText(x.st_direction);
 const stTip=`Supertrend ${x.st_direction||'—'} · ${x.st_value==null?'—':fmtPrice(x.st_value)} · ${x.st_label||'—'} ${hullCloseTime(x.st_label_ts)}`;
 const decision=pending?'Laukiama patvirtinimo':result||'—';
 const reason=matches?`${hullCloseTime(x.confirmed_ts)} · ${x.reason||'Sprendimas neužfiksuotas'}`:'';
 return {
  recent,rejected,analyzedAt,
  analysis:line(Number.isFinite(analyzedAt)?hullAnalysisFormat.format(analyzedAt):'—',
                tf+(Number.isFinite(analyzedAt)?' · analizė Lietuvos laiku':' · analizės laikas neužfiksuotas')),
  cells:[
   line(`<b class="interval">${tf}</b> ${close}${lagging?' <span class="pending" aria-label="Duomenys vėluoja">◷</span>':''}`,hullCloseTime(x.candle_ts)+(lagging?' · duomenys vėluoja':'')),
   line(x.close==null?'—':fmtPrice(x.close),'Žvakės uždarymo kaina','live-price'),
   line(hullSideText(x.hull_direction),x.hull==null?'':'HULL '+x.hull),
   line(`${label} <small>${recent?'Naujas':x.label?labelTime:''}</small>`,`Žyma ${labelTime} · AlphaTrend ${x.alpha_trend??'—'}`),
   line(stCell,stTip),
   line(decision,reason,pending?'pending':!result?'muted':x.status==='OPENED'?'green':rejected?'pending':'live-result'),
  ]
 };
}
function renderLiveAnalysisTable(){
 const body=document.getElementById('decisions');if(!body)return;
 const search=document.getElementById('liveSymbolFilter').value.trim().toUpperCase();
 const filter=document.getElementById('liveResultFilter').value;
 const markets=new Set([...Object.keys(liveHullFrames),...livePositions.keys()]);
 const rows=[];
 for(const sym of markets){
  const position=livePositions.get(sym);
  if(!sym.includes(search)||(filter==='open'&&!position))continue;
  const frames=liveHullFrames[sym]||{};
  const intervals=['5m','15m'].map(tf=>liveInterval(tf,frames[tf]||{}));
  if(filter==='new'&&!intervals.some(x=>x.recent))continue;
  if(filter==='rejected'&&!intervals.some(x=>x.rejected))continue;
  const cells=intervals[0].cells.map((cell,i)=>`<td>${cell}${intervals[1].cells[i]}</td>`).join('');
  const symbol=strategyEsc(sym);
  const active=position?`<span class="live-position">Atvira · ${strategyEsc(position)}</span>`:'';
  const ts=intervals[0].analyzedAt;
  rows.push({ts,sym,html:`<tr class="market-analysis-click-row" tabindex="0" data-market-symbol="${symbol}" title="Atidaryti išsamią analizę · 15m / 1h / 4h ir LENS"><td>${intervals[0].analysis}${intervals[1].analysis}</td><td><b>${symbol}</b>${active}</td>${cells}</tr>`});
 }
 const ascending=document.getElementById('liveTimeSort').closest('th').ariaSort==='ascending';
 rows.sort((a,b)=>{
  const missing=Number.isFinite(b.ts)-Number.isFinite(a.ts);
  return missing||(ascending?a.ts-b.ts:b.ts-a.ts)||a.sym.localeCompare(b.sym);
 });
 body.innerHTML=rows.map(x=>x.html).join('')||`<tr><td colspan="8">${markets.size?'Filtrą atitinkančių rinkų nėra.':'Laukiama HULL duomenų…'}</td></tr>`;
 document.getElementById('decisionCount').textContent=`Rinkos ${rows.length} / ${markets.size}`;
}
document.getElementById('liveTimeSort')?.addEventListener('click',event=>{
 const header=event.currentTarget.closest('th');
 header.ariaSort=header.ariaSort==='ascending'?'descending':'ascending';
 renderLiveAnalysisTable();
 header.closest('.tablewrap').scrollTop=0;
});
document.getElementById('liveSymbolFilter')?.addEventListener('input',renderLiveAnalysisTable);
document.getElementById('liveResultFilter')?.addEventListener('change',renderLiveAnalysisTable);
document.getElementById('decisions')?.addEventListener('keydown',event=>{
 if(event.key==='Enter')event.target.closest('tr[data-market-symbol]')?.click();
});
async function loadLiveHull(){
 if(liveHullLoading)return;
 liveHullLoading=true;
 try{
  const response=await fetch('/api/analysis/hull',{cache:'no-store'});
  if(!response.ok)throw new Error('HTTP '+response.status);
  const data=await response.json();
  liveHullFrames=data.hull_indicators||{};
  renderLiveAnalysisTable();
 }catch(error){
  document.getElementById('decisionCount').textContent='HULL duomenų atnaujinti nepavyko';
  console.warn('HULL duomenų nepavyko atnaujinti',error);
 }finally{liveHullLoading=false;}
}
document.getElementById('decisions')?.addEventListener('click',event=>{const row=event.target.closest('tr[data-market-symbol]');if(row)openSharedMarketAnalysis(row.dataset.marketSymbol);});
document.getElementById('fullDecisions')?.addEventListener('click',event=>{const row=event.target.closest('tr[data-market-symbol]');if(row)openSharedMarketAnalysis(row.dataset.marketSymbol);});
document.getElementById('analysisSymbolLoad')?.addEventListener('click',()=>openSharedMarketAnalysis(document.getElementById('analysisSymbolInput')?.value));
document.getElementById('analysisSymbolInput')?.addEventListener('keydown',event=>{if(event.key==='Enter')openSharedMarketAnalysis(event.currentTarget.value);});

function renderUnifiedAnalysisTable(){
 const body=document.getElementById('fullDecisions');if(!body)return;
 const reviews=liveAnalysisReviews||[],decisions=liveAnalysisDecisions||[];
 const latestBySymbol=new Map();
 for(const item of reviews){
  const sym=String(item.symbol||'').toUpperCase();if(!sym)continue;
  const dir=String(item.direction||'').toUpperCase()==='LONG'?'LONG':'SHORT';
  if(!latestBySymbol.has(sym))latestBySymbol.set(sym,{symbol:sym,LONG:[],SHORT:[]});
  latestBySymbol.get(sym)[dir].push(item);
 }
 const decisionsBySymbol=new Map();
 for(const item of decisions){
  const sym=String(item.symbol||'').toUpperCase();if(!sym)continue;
  const prev=decisionsBySymbol.get(sym);if(!prev||String(item.ts||'')>String(prev.ts||''))decisionsBySymbol.set(sym,item);
 }
 const symbols=new Set([...latestBySymbol.keys(),...decisionsBySymbol.keys()]);
 const lensNames=sharedLensLabels;
 const trendLabel=v=>({BULLISH:'BULLISH',BEARISH:'BEARISH',MIXED:'MIXED',UNAVAILABLE:'NĖRA'}[String(v||'UNKNOWN').toUpperCase()]||'NĖRA');
 const side=(items)=>{const arr=(items||[]).slice().sort((a,b)=>(sharedLensOrder[a.lens_key]??99)-(sharedLensOrder[b.lens_key]??99)),passed=arr.filter(x=>x.passed);const names=passed.map(x=>lensNames[x.lens_key]||x.lens_key);const rejects=arr.filter(x=>!x.passed).map(x=>lensNames[x.lens_key]||x.lens_key);return {total:arr.length,passed:passed.length,names,rejects,score:arr.length?arr.reduce((v,x)=>v+(Number(x.score)||0),0)/arr.length:null};};
 const rows=[];
 for(const sym of symbols){
  const g=latestBySymbol.get(sym)||{LONG:[],SHORT:[]},d=decisionsBySymbol.get(sym)||null;
  const long=side(g.LONG),short=side(g.SHORT);
  const allReviews=[...(g.LONG||[]),...(g.SHORT||[])];
  const latestReview=allReviews.slice().sort((a,b)=>String(b.candle_ts||'').localeCompare(String(a.candle_ts||'')))[0]||null;
  const scanTs=Date.parse(latestReview?.candle_ts||'')||0,decisionTs=Date.parse(d?.ts||'')||0;
  const linked=!!d&&(!scanTs||!decisionTs||Math.abs(decisionTs-scanTs)<=60*60*1000),decision=linked?d:null;
  const metricSource=(latestReview?.metrics)||allReviews.slice().sort((a,b)=>String(b.candle_ts||'').localeCompare(String(a.candle_ts||'')))[0]?.metrics||{};
  const tf=metricSource.timeframes||{};
  const tfText=['15m','1h','4h'].map(k=>`${k} ${trendLabel((tf[k]||{}).trend||metricSource[`trend_${k.replace('m','m')}`])}`).join(' · ');
  const source=String(decision?.source||'SCAN').toUpperCase(),sourceClass=source==='LOCAL'?'local':source==='AI'?'ai':'position';
  const action=String(decision?.action||'HOLD').toUpperCase();
  const status=decision?(decision.block_reason||decision.gate_reason||decision.status||'—'):(Math.max(long.passed,short.passed)>0?'Analizuota':'Stebima');
  const confidence=decision&&['AI','LOCAL'].includes(source)&&decision.confidence!==null&&decision.confidence!==undefined&&Number.isFinite(Number(decision.confidence))?`${(Number(decision.confidence)*100).toFixed(0)}%`:'—';
  const price=decision?.price||metricSource.price||tf['15m']?.close;
  const lensCell=(v)=>`<div class="ai-lens-side"><b class="${v.passed?'pass':'reject'}">${v.passed}/${v.total||15} PASS</b><small>${v.names.length?'PASS: '+v.names.join(', '):'PASS: —'}</small><small>${v.rejects.length?'REJECT: '+v.rejects.join(', '):'REJECT: —'}</small></div>`;
  const reasons=[decision?.analysis_summary||decision?.reason||'',long.rejects.length?`LONG atmesta: ${long.rejects.join(', ')}`:'',short.rejects.length?`SHORT atmesta: ${short.rejects.join(', ')}`:''].filter(Boolean).join(' · ');
  const ts=latestReview?.candle_ts||decision?.ts||'';
  rows.push({ts,html:`<tr class="market-analysis-click-row" data-market-symbol="${strategyEsc(sym)}" title="Atidaryti išsamią bendrą valiutos analizę"><td>${ts?fmtTime(ts):'—'}</td><td><b>${strategyEsc(sym)}</b></td><td><span class="source-pill ${sourceClass}">${strategyEsc(source)}</span></td><td><span class="pill ${action==='BUY'?'BUY':action==='SELL'?'SELL':'HOLD'}">${strategyEsc(decision?action:(long.passed>short.passed?'LONG':short.passed>long.passed?'SHORT':'HOLD'))}</span></td><td>${confidence}</td><td>${price?fmtPrice(price):'—'}</td><td><span class="pill ${/Blocked|REJECT/i.test(String(status))?'HOLD':decision?.status==='Opened'?'BUY':'HOLD'}">${strategyEsc(status)}</span></td><td>${lensCell(long)}</td><td>${lensCell(short)}</td><td class="ai-tf-cell">${strategyEsc(tfText)}</td><td class="ai-reason-cell">${strategyEsc(reasons||'Techninė analizė išsaugota; atidaryk eilutę detalėms.')}</td></tr>`});
 }
 rows.sort((a,b)=>String(b.ts).localeCompare(String(a.ts)));
 body.innerHTML=rows.map(x=>x.html).join('')||'<tr><td colspan="11">Kol kas nėra rinkų analizės įrašų.</td></tr>';
 const count=document.getElementById('analysisCount');if(count)count.textContent=`${rows.length} rinkų`;
}
async function loadAnalysisQuality(){
 const summary=document.getElementById('signalLensSummary');if(!summary)return;
 try{
  const response=await fetch('/api/analysis/quality',{cache:'no-store'}),data=await response.json();
  if(!response.ok||data.ok!==true)throw new Error(data.error||`HTTP ${response.status}`);
  liveAnalysisReviews=data.recent_lens_reviews||[];
  const lenses=data.signal_lenses||[];
  summary.innerHTML=lenses.map(l=>{
   const pnl=Number(l.realized_pnl||0),passRate=l.pass_rate_pct==null?'—':Number(l.pass_rate_pct).toFixed(1)+'%';
   const wr=l.win_rate==null?'—':Number(l.win_rate).toFixed(1)+'%';
   const pf=l.profit_factor==null?'—':(String(l.profit_factor).toUpperCase()==='INF'?'∞':Number(l.profit_factor).toFixed(2));
   const pnlText=(pnl>=0?'+':'')+pnl.toFixed(2)+' USDT';
   return `<div class="ai-lens-summary-card"><span class="name">${strategyEsc(l.name||l.key)}</span><strong>${passRate} PASS</strong><small>${Number(l.passed||0)} PASS · ${Number(l.rejected||0)} REJECT · įvertinta ${Number(l.evaluated||0)}</small><small>${Number(l.closed||0)} uždaryta · WR ${wr} · PF ${pf} · <span class="${pnl>=0?'green':'red'}">${pnlText}</span></small></div>`;
  }).join('')||'<div class="ai-lens-summary-empty">LENS vertinimų dar nėra.</div>';
  const meta=document.getElementById('lensReviewMeta');if(meta)meta.textContent=`15m įėjimas + uždarytos 1h / 4h žvakės · ${Number(data.scan_workers||4)} workeriai · paskutiniame cikle ${Number(data.scan_symbols_last_candle||0)} valiutų · ${Number(data.symbols_observed||0)} porų · paskutinė žvakė ${strategyDate(data.last_observed_candle_ts)}`;
  if(!selectedMarketAnalysisSymbol&&liveAnalysisReviews.length)selectedMarketAnalysisSymbol=String(liveAnalysisReviews[0].symbol||'').toUpperCase();
  const aiInput=document.getElementById('analysisSymbolInput');if(aiInput&&selectedMarketAnalysisSymbol&&!aiInput.value)aiInput.value=selectedMarketAnalysisSymbol;
  renderUnifiedAnalysisTable();
  if(selectedMarketAnalysisSymbol)loadSharedMarketAnalysis(selectedMarketAnalysisSymbol,null,'analysisSharedPanel','LATEST');
 }catch(error){summary.innerHTML=`<div class="ai-lens-summary-empty">Analizės duomenų klaida: ${strategyEsc(error.message)}</div>`;renderUnifiedAnalysisTable();}
}
async function loadAnalysisTrades(){
 const body=document.getElementById('analysisTradeRows');if(!body)return;
 try{
  const response=await fetch('/api/analysis/trades',{cache:'no-store'}),data=await response.json();
  if(!response.ok||data.ok!==true)throw new Error(data.error||`HTTP ${response.status}`);
  const rows=data.trades||[];
  const meta=document.getElementById('analysisTradesMeta');if(meta)meta.textContent=`${rows.length} sandoriai · nuo ${strategyDate(data.first_trade_ts)} iki ${strategyDate(data.last_trade_ts)}`;
  body.innerHTML=rows.map(t=>{
   const pnl=Number(t.pnl||0),dir=String(t.direction||'LONG').toUpperCase();
   const extra=[t.entry_quality_score==null?'':`Q ${Number(t.entry_quality_score).toFixed(0)}`,t.entry_regime||''].filter(Boolean).join(' · ');
   return `<tr class="analysis-trade-row ${Number(t.id)===analysisSelectedTradeId?'selected':''}" data-analysis-trade-id="${Number(t.id)}"><td><b>#${Number(t.id)} · ${strategyEsc(t.symbol)}</b><small class="muted" style="display:block">${dir} · ${strategyEsc(t.reason||'OPEN')}${extra?' · '+strategyEsc(extra):''}</small></td><td>${strategyDate(t.entry_ts)}</td><td class="${pnl>=0?'green':'red'}">${pnl>=0?'+':''}${pnl.toFixed(2)}</td></tr>`;
  }).join('')||'<tr><td colspan="3">Sandorių dar nėra.</td></tr>';
  if(!analysisSelectedTradeId&&rows.length)openAnalysisTradeTimeline(Number(rows[0].id));
 }catch(error){body.innerHTML=`<tr><td colspan="3">Nepavyko gauti sandorių: ${strategyEsc(error.message)}</td></tr>`;}
}
function renderCompactTradeTimeline(target,t,decisions=[],snapshots=[]){
 if(!target)return;
 const identity=String(t?.id||`${t?.symbol||''}|${t?.entry_ts||''}`);
 const sameTrade=target.dataset.timelineIdentity===identity;
 const keepOpen=sameTrade?new Set([...target.querySelectorAll('details.timeline-bucket[open]')].map(x=>x.dataset.bucket||'')):new Set();
 const showAll=sameTrade&&target.dataset.showAll==='1';
 const fmt=(v,d=4)=>v===null||v===undefined||v===''||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('en-US',{maximumFractionDigits:d});
 const parseTs=ts=>{const n=Date.parse(String(ts||''));return Number.isFinite(n)?n:0;};
 const events=[];
 (decisions||[]).forEach(x=>events.push({
  ts:x.ts,ms:parseTs(x.ts),kind:'decision',type:`SPRENDIMAS · ${x.action||'—'}`,
  desc:x.reason||'Sprendimo paaiškinimas neišsaugotas.',
  meta:`Kaina ${fmt(x.price,8)} · Pasitikėjimas ${x.confidence==null?'—':(Number(x.confidence)*100).toFixed(0)+'%'} · SL ${fmt(x.stop,8)} · TP ${fmt(x.target,8)}`
 }));
 (snapshots||[]).forEach(x=>events.push({
  ts:x.ts,ms:parseTs(x.ts),kind:'snapshot',type:'RINKOS SNAPSHOT',
  desc:x.rationale||x.gate_reason||'Išsaugota techninių rodiklių momentinė kopija.',
  meta:`Kaina ${fmt(x.price,8)} · RSI ${fmt(x.rsi,1)} · ADX ${fmt(x.adx,1)} · MACD ${fmt(x.macd_hist,6)} · ATR ${fmt(x.atr,6)} · Volume ${fmt(x.volume_ratio,2)}x`
 }));
 const dir=String(t?.direction||'LONG').toUpperCase();
 if(t?.entry_ts){const quality=Number.isFinite(Number(t.entry_quality_score))?` · Entry Quality ${fmt(t.entry_quality_score,1)}/100`:'';const regime=t.entry_regime?` · Režimas ${t.entry_regime}`:'';const rsi=t.entry_rsi!=null?` · RSI ${fmt(t.entry_rsi,1)}`:'';const mae=t.mae_r!=null?` · MAE ${fmt(t.mae_r,2)}R / MFE ${fmt(t.mfe_r,2)}R`:'';events.push({ts:t.entry_ts,ms:parseTs(t.entry_ts),kind:'entry',type:'ENTRY · POZICIJA ATIDARYTA',
  desc:`${dir} pozicija atidaryta už ${fmt(t.entry,8)}.`,meta:`Pradinis SL ${fmt(t.initial_stop||t.entry_stop,8)} · TP ${fmt(t.target,8)}${quality}${regime}${rsi}${mae}`});}
 if(t?.exit_ts)events.push({ts:t.exit_ts,ms:parseTs(t.exit_ts),kind:'exit',type:`EXIT · ${t.reason||'UŽDARYTA'}`,
  desc:`Pozicija uždaryta už ${fmt(t.exit,8)}. Rezultatas ${Number(t.pnl||0)>=0?'+':''}${fmt(t.pnl,2)} USDT.`,
  meta:`Sandorio trukmė ${strategyDate(t.entry_ts)} – ${strategyDate(t.exit_ts)}`});
 events.sort((a,b)=>(a.ms-b.ms)||String(a.ts).localeCompare(String(b.ts)));
 const buckets=new Map(),bucketMs=15*60*1000;
 events.forEach((e,i)=>{
  const key=e.ms?String(Math.floor(e.ms/bucketMs)):`unknown-${i}`;
  if(!buckets.has(key))buckets.set(key,{key,events:[],decisions:[],snapshots:[],entries:[],exits:[],lastMs:e.ms,lastTs:e.ts});
  const g=buckets.get(key);g.events.push(e);g.lastMs=Math.max(g.lastMs,e.ms);if(e.ms>=g.lastMs)g.lastTs=e.ts;
  if(e.kind==='decision')g.decisions.push(e);else if(e.kind==='snapshot')g.snapshots.push(e);else if(e.kind==='entry')g.entries.push(e);else if(e.kind==='exit')g.exits.push(e);
 });
 const groups=[...buckets.values()].sort((a,b)=>b.lastMs-a.lastMs);
 const totalDecisions=(decisions||[]).length,totalSnapshots=(snapshots||[]).length,totalEvents=events.length;
 const latestTs=groups.length?groups[0].lastTs:null;
 const freshness=t?.exit_ts?`Paskutinis įvykis ${latestTs?strategyDate(latestTs):'—'}`:'GYVA · atnaujinama kas 30 s';
 const header=`<div class="trade-timeline-overview"><div class="trade-timeline-overview-title"><b>Sandorio įvykių istorija</b><small>Įvykiai sugrupuoti 15 min. intervalais · visa informacija išsaugota detalėse</small></div><div class="trade-timeline-stats"><span class="trade-timeline-chip">${totalEvents} įvykiai</span><span class="trade-timeline-chip">${totalDecisions} sprendimai</span><span class="trade-timeline-chip">${totalSnapshots} snapshot'ai</span><span class="trade-timeline-chip">${freshness}</span></div>${groups.length>5?`<button type="button" class="trade-timeline-toggle" data-timeline-toggle>${showAll?'Rodyti naujausius':'Visa istorija'} · ${groups.length}</button>`:''}</div>`;
 if(!groups.length){target.dataset.timelineIdentity=identity;target.innerHTML=header+'<div class="timeline-empty">Šiam sandoriui analizės ir sprendimų įrašų nerasta.</div>';target.dataset.showAll='0';return;}
 const detailRow=e=>`<div class="timeline-detail-row"><div class="timeline-detail-top"><time>${strategyEsc(strategyDate(e.ts)||'—')}</time><b>${strategyEsc(e.type)}</b></div><p>${strategyEsc(e.desc||'—')}</p><small>${strategyEsc(e.meta||'')}</small></div>`;
 const html=groups.map((g,i)=>{
  const latestDecision=g.decisions[g.decisions.length-1],latestSnapshot=g.snapshots[g.snapshots.length-1];
  const kind=g.exits.length?'exit':g.entries.length?'entry':g.decisions.length?'update':'market';
  const label=kind==='exit'?'UŽDARYMAS':kind==='entry'?'ĮĖJIMAS':kind==='update'?'SPRENDIMAS':'RINKOS DUOMENYS';
  const primary=g.exits[g.exits.length-1]||g.entries[g.entries.length-1]||latestDecision||latestSnapshot;
  const preview=String(primary?.desc||'Įrašas išsaugotas.').replace(/\s+/g,' ').trim();
  const shortPreview=preview.length>165?preview.slice(0,162)+'…':preview;
  const metricLine=latestSnapshot?latestSnapshot.meta:(latestDecision?latestDecision.meta:'');
  const countParts=[g.decisions.length?`${g.decisions.length} spr.`:'',g.snapshots.length?`${g.snapshots.length} snapshot`:'',g.entries.length?'ENTRY':'',g.exits.length?'EXIT':''].filter(Boolean).join(' · ');
  const details=g.events.map(detailRow).join('');
  const pinned=g.entries.length>0||g.exits.length>0;
  const hidden=!showAll&&i>=5&&!pinned;
  return `<details class="timeline-bucket ${kind}" data-bucket="${strategyEsc(g.key)}" data-old="${hidden?'1':'0'}" ${keepOpen.has(g.key)?'open':''} ${hidden?'hidden':''}><summary><time>${strategyEsc(strategyDate(g.lastTs)||'—')}</time><div class="timeline-summary-main"><b>${label} · ${strategyEsc(countParts||'1 įvykis')}</b><span>${strategyEsc(shortPreview)}</span></div><div class="timeline-summary-meta">${strategyEsc(metricLine)}</div></summary><div class="timeline-bucket-content">${details}</div></details>`;
 }).join('');
 target.dataset.timelineIdentity=identity;
 target.dataset.showAll=showAll?'1':'0';
 target.innerHTML=header+`<div class="trade-timeline-feed">${html}</div>`;
 const toggle=target.querySelector('[data-timeline-toggle]');
 if(toggle)toggle.addEventListener('click',()=>{
  const next=target.dataset.showAll!=='1';target.dataset.showAll=next?'1':'0';
  target.querySelectorAll('.timeline-bucket[data-old="1"]').forEach(x=>{x.hidden=!next;});
  toggle.textContent=`${next?'Rodyti naujausius':'Visa istorija'} · ${groups.length}`;
 });
}
async function openAnalysisTradeTimeline(id){
 analysisSelectedTradeId=Number(id);
 const timeline=document.getElementById('analysisTradeTimeline'),title=document.getElementById('analysisSelectedTrade');
 if(!timeline)return;
 timeline.innerHTML='<div class="muted">Kraunama sandorio sprendimų istorija…</div>';
 try{
  const response=await fetch(`/api/trade/${encodeURIComponent(id)}`,{cache:'no-store'}),data=await response.json();
  if(!response.ok||data.ok!==true)throw new Error(data.error||'Sandoris nerastas');
  const t=data.trade,decisions=data.decisions||[],snaps=data.snapshots||[];
  const dir=String(t.direction||'LONG').toUpperCase(),pnl=Number(t.pnl||0);
  const selectedAnalysisTarget=document.getElementById('analysisSharedPanel');
  if(selectedAnalysisTarget){
   selectedMarketAnalysisSymbol=String(t.symbol||'').toUpperCase();
   const input=document.getElementById('analysisSymbolInput');if(input)input.value=selectedMarketAnalysisSymbol;
   loadSharedMarketAnalysis(t.symbol,t.entry_ts,'analysisSharedPanel','ENTRY');
   const fold=document.getElementById('analysisEntryAnalysis');if(fold){fold.open=false;}
  }
  if(title)title.innerHTML=`<b>#${Number(t.id)} · ${strategyEsc(t.symbol)} · ${dir}</b> · ${strategyDate(t.entry_ts)} → ${t.exit_ts?strategyDate(t.exit_ts):'OPEN'} · <span class="${pnl>=0?'green':'red'}">${pnl>=0?'+':''}${pnl.toFixed(2)} USDT</span> · ${strategyEsc(t.reason||'—')}`;
  renderCompactTradeTimeline(timeline,t,decisions,snaps);
  document.querySelectorAll('#analysisTradeRows tr[data-analysis-trade-id]').forEach(row=>row.classList.toggle('selected',Number(row.dataset.analysisTradeId)===analysisSelectedTradeId));
 }catch(error){timeline.innerHTML=`<div class="negative">${strategyEsc(error.message)}</div>`;}
}
document.getElementById('analysisTradeRows')?.addEventListener('click',event=>{
 const row=event.target.closest('[data-analysis-trade-id]');if(row)openAnalysisTradeTimeline(Number(row.dataset.analysisTradeId));
});
async function loadTradeIntelligence(){
 const kpis=document.getElementById('tradeIntelKpis');if(!kpis)return;
 try{
  const r=await fetch('/api/analysis/intelligence',{cache:'no-store'}),d=await r.json();
  if(!r.ok||!d.ok)throw new Error(d.error||`HTTP ${r.status}`);
  const x=d.report||{},fmt=(v,n=2)=>v===null||v===undefined?'—':String(v).toUpperCase()==='INF'?'∞':!Number.isFinite(Number(v))?'—':Number(v).toFixed(n),pnl=v=>{const n=Number(v||0);return `<span class="${n>=0?'green':'red'}">${n>=0?'+':''}${fmt(n)} USDT</span>`;};
  const cells=[['Uždaryti sandoriai',fmt(x.closed_trades,0)],['Grynasis P/L',pnl(x.closed_pnl)],['Win Rate',x.win_rate_pct==null?'—':fmt(x.win_rate_pct,1)+'%'],['Profit Factor',fmt(x.profit_factor,2)],['MAE/MFE duomenys',`${fmt(x.mfe_mae_ohlc_trades,0)} / ${fmt(x.closed_trades,0)}`],['Atvira stop rizika',`${fmt(x.open_risk_usdt,2)} USDT · ${x.open_risk_pct_reference_equity==null?'—':fmt(x.open_risk_pct_reference_equity,2)+'%'}`]];
  kpis.innerHTML=cells.map(([a,b])=>`<div class="trade-intel-kpi"><small>${a}</small><b>${b}</b></div>`).join('');
  const render=(id,rows,key)=>{const el=document.getElementById(id);if(!el)return;el.innerHTML=(rows||[]).map(v=>{const wr=v.win_rate_pct==null?'—':fmt(v.win_rate_pct,1)+'%';return `<tr><td>${strategyEsc(v[key]||'—')}</td><td>${fmt(v.trades,0)}</td><td>${wr}</td><td>${fmt(v.profit_factor,2)}</td><td>${pnl(v.net_pnl)}</td></tr>`}).join('')||'<tr><td colspan="5">Dar nepakanka įrašų.</td></tr>';};
  render('tradeIntelRsi',x.short_rsi_entry_bands,'rsi_band');render('tradeIntelAdx',x.entry_adx_bands,'adx_band');render('tradeIntelRegime',x.market_regimes,'regime');render('tradeIntelQuality',x.entry_quality,'quality');const ax=x.entry_adx_source_counts||{},adxSource=document.getElementById('tradeIntelAdxSource');if(adxSource)adxSource.textContent=`ADX šaltiniai: ${fmt(ax.entry_analysis_json,0)} iš įėjimo analizės, ${fmt(ax.pre_entry_market_snapshot_proxy,0)} iš kryptį atitinkančio snapshot proxy, ${fmt(ax.missing,0)} be patikimo ADX.`;const rs=x.short_rsi_source_counts||{},rsiSource=document.getElementById('tradeIntelRsiSource');if(rsiSource)rsiSource.textContent=`RSI šaltiniai: ${fmt(rs.trade_entry_record,0)} įrašai iš sandorio, ${fmt(rs.entry_analysis_json,0)} iš įėjimo analizės, ${fmt(rs.pre_entry_market_snapshot_proxy,0)} iš artimiausio prieš įėjimą buvusio kryptį atitinkančio snapshot (proxy), ${fmt(rs.missing,0)} be patikimo RSI. Snapshot proxy nėra tikslus tick-level įėjimo matavimas.`;
  const wf=document.getElementById('tradeIntelWalkForward'),w=x.walk_forward||{};
  if(wf){wf.innerHTML=`<div><b>${strategyEsc(w.status||'UNKNOWN')}</b> · ${fmt(w.trades,0)} įrašų · metodas: realizuotų sandorių chronologinis OOS stebėjimas</div>`+(w.folds||[]).map(f=>`<div class="trade-intel-wf-row"><span>Atkarpa ${fmt(f.fold,0)} · ${strategyDate(f.from)} – ${strategyDate(f.to)}</span><b>${fmt(f.win_rate_pct,1)}% WR · ${pnl(f.net_pnl)}</b></div>`).join('')+`<small>${strategyEsc(w.note||'')}</small>`;}
  const agents=document.getElementById('tradeIntelAgents');if(agents)agents.innerHTML=(x.local_agents||[]).map(a=>`<span class="trade-intel-agent"><b>${strategyEsc(a.name)}</b> · ${strategyEsc(a.mode)} · ${strategyEsc(a.status)}</span>`).join('');
  const method=document.getElementById('tradeIntelMethod');if(method){const m=x.methodology||{};method.textContent=`MAE/MFE: ${m.mae_mfe||'—'} Entry Quality: ${m.entry_quality||'—'} TP/SL Replay: ${m.tp_sl_replay||'—'} Walk-Forward: ${m.walk_forward||'—'}`;}
  const updated=document.getElementById('tradeIntelUpdated');if(updated)updated.textContent=`Atnaujinta ${strategyDate(x.generated_at)} · ${fmt(x.ohlc_bars_stored,0)} OHLC žvakių`;
 }catch(e){if(kpis)kpis.innerHTML=`<div class="analysis-note">Diagnostikos duomenys nepasiekiami: ${strategyEsc(e.message)}</div>`;}
}
function loadAnalysisPage(){loadAnalysisQuality();loadTradeIntelligence();}

document.querySelectorAll('.nav[data-page]').forEach(n=>n.addEventListener('click',()=>{
 document.querySelectorAll('.nav[data-page]').forEach(x=>x.classList.remove('active'));
 document.querySelectorAll('.page').forEach(x=>x.classList.remove('active'));
 n.classList.add('active');document.getElementById(n.dataset.page).classList.add('active');
 if(n.dataset.page==='dashboardView'){if(marketChart) marketChart.timeScale().fitContent();loadLiveHull();}
 if(n.dataset.page==='aiSettingsView') loadAISettings();
 if(n.dataset.page==='strategiesView')loadStrategies();
 if(n.dataset.page==='marketsView') loadHullSettings();
 if(n.dataset.page==='analysisView') loadAnalysisPage();
 if(n.dataset.page==='monitoringView') loadMonitoring();
}));

let monitorHours=24, monitorLastRenderAt=0;
function monitorBytes(v){if(v===null||v===undefined||!Number.isFinite(Number(v)))return '—';const n=Number(v);if(n<1024*1024)return (n/1024).toFixed(0)+' KB';if(n<1024**3)return (n/1024**2).toFixed(1)+' MB';return (n/1024**3).toFixed(2)+' GB';}
function monitorPct(v){return v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toFixed(1)+'%';}
function monitorNum(v,d=0){return v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toFixed(d);}
function monitorDate(ts){if(ts===null||ts===undefined)return '—';const d=new Date(Number(ts)*1000);return Number.isFinite(d.getTime())?d.toLocaleString('lt-LT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}):String(ts);}
function monitorDuration(v){if(v===null||v===undefined||!Number.isFinite(Number(v)))return '—';let s=Math.max(0,Math.floor(Number(v)));const d=Math.floor(s/86400);s%=86400;const h=Math.floor(s/3600);s%=3600;const m=Math.floor(s/60);return (d?d+'d ':'')+(h?h+'h ':'')+(m?m+'m ':'')+s+'s';}
function drawMonitorChart(canvasId,rows,keys,unit,scaleBytes=false){
 const c=document.getElementById(canvasId);if(!c)return;const rect=c.getBoundingClientRect();const w=Math.max(320,Math.floor(rect.width||640)),h=Math.max(130,Math.floor(rect.height||190)),dpr=window.devicePixelRatio||1;c.width=w*dpr;c.height=h*dpr;const ctx=c.getContext('2d');ctx.scale(dpr,dpr);ctx.clearRect(0,0,w,h);
 const pad={l:42,r:12,t:12,b:24},pw=w-pad.l-pad.r,ph=h-pad.t-pad.b;ctx.font='10px system-ui';ctx.lineWidth=1;
 const all=rows.flatMap(r=>keys.map(k=>r[k]).filter(v=>v!==null&&Number.isFinite(Number(v))).map(Number));if(!all.length){ctx.fillStyle='#8da2bd';ctx.fillText('Matavimai dar renkami…',pad.l, h/2);return;}
 let max=Math.max(...all);if(scaleBytes)max=Math.max(max,1);else max=Math.max(10,Math.ceil(max/10)*10);max*=1.08;const min=0;
 for(let i=0;i<=4;i++){const y=pad.t+ph*i/4;ctx.strokeStyle='#25364d';ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();ctx.fillStyle='#8da2bd';const v=max*(1-i/4);ctx.fillText(scaleBytes?monitorBytes(v):v.toFixed(0)+unit,2,y+3);}
 keys.forEach((key,idx)=>{ctx.beginPath();let started=false;rows.forEach((r,i)=>{const v=r[key];if(v===null||v===undefined||!Number.isFinite(Number(v))){started=false;return;}const x=pad.l+(rows.length<=1?0:i/(rows.length-1))*pw;const y=pad.t+ph-(Number(v)-min)/(max-min||1)*ph;if(!started){ctx.moveTo(x,y);started=true;}else ctx.lineTo(x,y);});ctx.strokeStyle=['#65b5ff','#f5bd4f','#00d68f','#b38bff'][idx%4];ctx.lineWidth=2;ctx.stroke();});
 ctx.fillStyle='#8da2bd';if(rows.length){ctx.fillText(monitorDate(rows[0].ts),pad.l,h-5);const end=monitorDate(rows[rows.length-1].ts);ctx.fillText(end,Math.max(pad.l,w-pad.r-ctx.measureText(end).width),h-5);}
}
async function loadMonitoring(){
 const badge=document.getElementById('monitorLiveBadge');if(!badge)return;
 try{
  const r=await fetch(`/api/monitoring?hours=${monitorHours}`,{cache:'no-store'}),d=await r.json();if(!r.ok||!d.ok)throw new Error(d.error||`HTTP ${r.status}`);
  const c=d.current||{},s=d.summary||{},fmt=(id,v)=>{const el=document.getElementById(id);if(el)el.textContent=v;};
  const botCpu=c.bot_cpu_one_core_pct,botRam=c.bot_rss_bytes,dashRam=c.dashboard_rss_bytes,hostMem=c.host_mem_total_bytes,hostAvail=c.host_mem_available_bytes;
  fmt('monBotCpu',monitorPct(botCpu));fmt('monDashCpu',monitorPct(c.dashboard_cpu_one_core_pct));fmt('monBotRam',monitorBytes(botRam));fmt('monDashRam',monitorBytes(dashRam));fmt('monCombinedRam',monitorBytes((Number(botRam)||0)+(Number(dashRam)||0)));
  fmt('monHostRam',hostMem&&hostAvail?`${monitorBytes(hostMem-hostAvail)} / ${monitorBytes(hostMem)}`:'—');fmt('monHostCpu',monitorPct(c.host_cpu_pct));
  fmt('monBotCpuSub',botCpu===null||botCpu===undefined?'CPU matavimas kaupiamas':'% vieno loginio CPU branduolio');
  fmt('monBotRamSub',`PID ${c.bot_pid??'—'} · pikas pasirinktu laikotarpiu ${monitorBytes(s.bot_ram_peak)}`);
  fmt('monCombinedRamSub',`Pikas pasirinktu laikotarpiu ${monitorBytes(s.combined_ram_peak)}`);fmt('monHostRamSub',`Laisva ${monitorBytes(hostAvail)}`);fmt('monHostCpuSub',`Load 1/5/15m: ${monitorNum(c.host_load1,2)} / ${monitorNum(c.host_load5,2)} / ${monitorNum(c.host_load15,2)}`);
  fmt('monCpuP95',monitorPct(s.combined_cpu_p95));fmt('monCpuPeak',monitorPct(s.bot_cpu_peak));fmt('monBotRamPeak',monitorBytes(s.bot_ram_peak));fmt('monCombinedPeak',monitorBytes(s.combined_ram_peak));fmt('monSamples',`${s.samples||0} (${d.sample_interval_seconds}s)`);fmt('monPeriod',s.period_start?`${monitorDate(s.period_start)} – ${monitorDate(s.period_end)}`:'—');
  const fit=document.getElementById('monitorVpsFit');if(fit){fit.className='monitor-fit '+(String(s.fit?.label||'').includes('PAKAKS')?'good':String(s.fit?.label||'').includes('REKOMENDUOJAMA')?'bad':'');fit.innerHTML=`<b>${strategyEsc(s.fit?.label||'RENKAMI DUOMENYS')}</b><span>${strategyEsc(s.fit?.detail||'')}</span>`;}
  fmt('monBotPid',c.bot_pid??'—');fmt('monBotThreads',`${c.bot_threads??'—'} / ${c.bot_fds??'—'}`);fmt('monDashPid',c.dashboard_pid??'—');fmt('monDashThreads',`${c.dashboard_threads??'—'} / ${c.dashboard_fds??'—'}`);fmt('monBotUptime',monitorDuration(c.bot_uptime_seconds));fmt('monDashUptime',monitorDuration(c.dashboard_uptime_seconds));fmt('monDiskSpace',`${monitorBytes(c.disk_free_bytes)} / ${monitorBytes(c.disk_total_bytes)}`);fmt('monDbSize',monitorBytes(c.db_size_bytes));fmt('monBotIo',`${monitorBytes(c.bot_read_bytes)} / ${monitorBytes(c.bot_write_bytes)}`);
  fmt('monWorkers',`${c.scan_workers??'—'} / ${c.scan_batch_size??'—'}`);fmt('monScanAt',c.scan_last_at|| (c.scan_status_mtime?monitorDate(c.scan_status_mtime):'—'));fmt('monScanned',c.scan_scanned!==null&&c.scan_scanned!==undefined?`${c.scan_scanned}${c.scan_universe?` / ${c.scan_universe}`:''}`:'—');fmt('monScanDuration',c.scan_duration_seconds!==null&&c.scan_duration_seconds!==undefined?monitorNum(c.scan_duration_seconds,1)+' s':'—');fmt('monApi',(c.scan_api_latency_ms!==null&&c.scan_api_latency_ms!==undefined?monitorNum(c.scan_api_latency_ms,0)+' ms':'Nematuojama')+(c.scan_api_errors!==null&&c.scan_api_errors!==undefined?` / ${c.scan_api_errors} klaidų`:''));
  const rows=d.recent||[];const tbody=document.getElementById('monitorRecent');if(tbody)tbody.innerHTML=rows.map(x=>`<tr><td>${monitorDate(x.ts)}</td><td>${monitorPct(x.bot_cpu_one_core_pct)}</td><td>${monitorBytes(x.bot_rss_bytes)}</td><td>${monitorBytes(x.dashboard_rss_bytes)}</td><td>${monitorPct(x.host_cpu_pct)}</td><td>${monitorBytes(x.host_mem_used_bytes)}</td><td>${x.scan_scanned??'—'}${x.scan_universe?` / ${x.scan_universe}`:''}</td></tr>`).join('')||'<tr><td colspan="7">Laukiama pirmo matavimo…</td></tr>';
  const series=d.series||[];drawMonitorChart('monitorCpuChart',series,['bot_cpu','dashboard_cpu','combined_cpu'],'%',false);drawMonitorChart('monitorRamChart',series,['bot_ram','dashboard_ram','combined_ram'],'',true);
  fmt('monitorMeta',`Matuojama kas ${d.sample_interval_seconds}s · saugoma ${d.retention_days} dienų · mėginiai ${s.samples||0} · atnaujinta ${monitorDate(c.ts)} · istorija: ${d.monitor_db||'monitor DB'}`);
  fmt('monitorDbInfo',`Monitoring DB · ${d.monitor_db||'atskira DB'}`);badge.textContent='● LIVE MATAVIMAI';badge.style.color='#00d68f';badge.style.borderColor='#087c5b';monitorLastRenderAt=Date.now();
 }catch(e){badge.textContent='MONITORING KLAIDA';badge.style.color='#ff8796';const meta=document.getElementById('monitorMeta');if(meta)meta.textContent=`Monitoring duomenys nepasiekiami: ${e.message}`;console.error('Monitoring load failed',e);}
}
document.getElementById('monitorRefreshBtn')?.addEventListener('click',loadMonitoring);
document.querySelectorAll('[data-monitor-hours]').forEach(btn=>btn.addEventListener('click',()=>{monitorHours=Number(btn.dataset.monitorHours)||24;document.querySelectorAll('[data-monitor-hours]').forEach(x=>x.classList.toggle('active',x===btn));loadMonitoring();}));
window.addEventListener('resize',()=>{if(document.getElementById('monitoringView')?.classList.contains('active'))loadMonitoring();});

async function loadAISettings(){
 try{const r=await fetch('/api/status',{cache:'no-store'});const d=await r.json();const a=d.ai_settings||{};
 document.getElementById('aiEnabled').checked=a.enabled!==false;
 document.getElementById('aiManagePositions').checked=a.manage_open_positions!==false;
 const daily=Number(a.daily_budget_usd??3.00), lifetime=Number(a.lifetime_budget_usd??4.50);
 const setNum=(id,v)=>{const el=document.getElementById(id);el.value=String(v);el.setAttribute('value',String(v));};
 setNum('aiDailyBudget',daily); setNum('aiLifetimeBudget',lifetime);
 setNum('aiMaxTokens',a.max_output_tokens??650); setNum('aiCallsHour',a.max_calls_per_hour??30);
 const cost=Number(d.api_cost||0), dailyCost=Number(d.daily_api_cost||0);const toks=d.api_tokens||{};
 document.getElementById('aiUsageSummary').textContent=`Boto API sąnaudų įvertis: iš viso $${cost.toFixed(4)} · šiandien (UTC) $${dailyCost.toFixed(4)} · įvesties tokenai: ${Number(toks.input_tokens||0).toLocaleString()} · išvesties tokenai: ${Number(toks.output_tokens||0).toLocaleString()}.`;
 document.getElementById('aiBudgetStatus').textContent=`Liko pagal dienos limitą: $${Math.max(0,daily-dailyCost).toFixed(4)} · liko pagal bendrą limitą: $${Math.max(0,lifetime-cost).toFixed(4)}. Jei šiandienos išlaidos jau viršijo $${daily.toFixed(2)}, AI atsinaujins tik padidinus dienos limitą arba prasidėjus naujai UTC dienai.`;
 }catch(e){document.getElementById('aiSettingsMessage').textContent=e.message}
}
document.getElementById('saveAISettings').onclick=async()=>{
 const msg=document.getElementById('aiSettingsMessage');
 const payload={mode:document.getElementById('tradingMode').value,enabled:document.getElementById('aiEnabled').checked,manage_open_positions:document.getElementById('aiManagePositions').checked,
 daily_budget_usd:Number(document.getElementById('aiDailyBudget').value||3),lifetime_budget_usd:Number(document.getElementById('aiLifetimeBudget').value||4.5),
 max_output_tokens:Number(document.getElementById('aiMaxTokens').value),max_calls_per_hour:Number(document.getElementById('aiCallsHour').value)};
 try{const r=await fetch('/api/ai-settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const d=await r.json();if(!r.ok)throw Error(d.error||'Nepavyko išsaugoti');msg.textContent='AI nustatymai išsaugoti. Dienos limitas bus $'+Number(d.ai_settings.daily_budget_usd).toFixed(2)+'.'+(d.requires_restart?' Spausk Paleisti / pritaikyti, kad pakeitimai įsigaliotų.':' Paleisk botą, kad nustatymai būtų pritaikyti.');loadAISettings();}catch(e){msg.textContent=e.message}
};
document.querySelectorAll('[data-equity-range]').forEach(btn=>btn.addEventListener('click',()=>loadEquityRange(btn.dataset.equityRange)));
initCharts();startBybitWebSocket();loadEquityRange('ALL');loadMarketConfig().then(()=>loadMarket());loadAISettings();refresh();loadLiveHull();setInterval(refresh,3000);
setInterval(()=>{const active=document.querySelector('.page.active');if(active?.id==='strategiesView')loadStrategies();else if(active?.id==='analysisView')loadAnalysisPage();else if(active?.id==='dashboardView')loadLiveHull();else if(active?.id==='monitoringView')loadMonitoring();},15000);

// Grafana-style panel layout: drag by the ⠿ handle, resize from bottom-right.
// Layout is saved locally in this browser and can be reset from the toolbar.
(function(){
 const grid=document.getElementById('dashboardGrid'); if(!grid)return;
 const key='paper-dashboard-layout-v5893-reference';
 const panels=()=>Array.from(grid.querySelectorAll('.dash-panel'));
 function save(){
  const state={};
  panels().forEach((p,i)=>state[p.dataset.panel]={span:parseInt(p.style.getPropertyValue('--span'))||4,rows:parseInt(p.style.getPropertyValue('--rows'))||1,order:i});
  try{localStorage.setItem(key,JSON.stringify(state));}catch(e){}
 }
 function load(){
  let state={};try{state=JSON.parse(localStorage.getItem(key)||'{}')||{};}catch(e){}
  const referenceDefaults={
   market:{span:6,rows:14},
   positions:{span:6,rows:21},
   ai:{span:6,rows:17},
   equity:{span:6,rows:10}
  };
  panels().forEach(p=>{
   const base=referenceDefaults[p.dataset.panel];
   const v=state[p.dataset.panel];
   if(base){p.style.setProperty('--span',base.span);p.style.setProperty('--rows',base.rows);}
   if(v){
    p.style.setProperty('--span',Math.max(1,Math.min(12,v.span||base?.span||4)));
    p.style.setProperty('--rows',Math.max(4,Math.min(30,(v.rows||base?.rows||1)<=4?((v.rows||1)===1?7:13):(v.rows||base?.rows||7))));
   }
  });
  const order=Object.entries(state).sort((a,b)=>(a[1].order??99)-(b[1].order??99));
  order.forEach(([id])=>{const p=panels().find(x=>x.dataset.panel===id);if(p)grid.appendChild(p);});
 }
 let dragged=null;
 panels().forEach(p=>{
  const grip=p.querySelector('.panel-grip');
  if(grip){
   grip.draggable=true;
   grip.addEventListener('dragstart',e=>{dragged=p;p.classList.add('dragging');e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',p.dataset.panel);});
   grip.addEventListener('dragend',()=>{p.classList.remove('dragging');panels().forEach(x=>x.classList.remove('drop-target'));dragged=null;save();});
  }
  p.addEventListener('dragover',e=>{if(dragged&&dragged!==p){e.preventDefault();p.classList.add('drop-target');}});
  p.addEventListener('dragleave',()=>p.classList.remove('drop-target'));
  p.addEventListener('drop',e=>{
   if(!dragged||dragged===p)return;
   e.preventDefault();p.classList.remove('drop-target');
   const r=p.getBoundingClientRect();
   const vertical=e.clientY>=r.top+r.height/2;
   const horizontal=e.clientX>=r.left+r.width/2;
   const after=(r.width>r.height*1.25)?horizontal:vertical;
   if(after)p.after(dragged);else p.before(dragged);
   save();window.dispatchEvent(new Event('resize'));
  });
  const yHandle=p.querySelector('.resize-y-grip');
  if(yHandle){
   yHandle.addEventListener('pointerdown',e=>{
    e.preventDefault();e.stopPropagation();
    const startY=e.clientY,startRows=parseInt(getComputedStyle(p).getPropertyValue('--rows'))||7,rowHeight=24;
    yHandle.setPointerCapture(e.pointerId);
    const move=ev=>{const rows=Math.max(4,Math.min(30,Math.round(startRows+(ev.clientY-startY)/rowHeight)));p.style.setProperty('--rows',rows);window.dispatchEvent(new Event('resize'));};
    const up=()=>{yHandle.removeEventListener('pointermove',move);yHandle.removeEventListener('pointerup',up);save();};
    yHandle.addEventListener('pointermove',move);yHandle.addEventListener('pointerup',up);
   });
  }
  const handle=p.querySelector('.resize-grip');
  if(handle){
   handle.addEventListener('pointerdown',e=>{
    e.preventDefault();e.stopPropagation();const startX=e.clientX,startY=e.clientY;
    const startSpan=parseInt(getComputedStyle(p).getPropertyValue('--span'))||4;
    const startRows=parseInt(getComputedStyle(p).getPropertyValue('--rows'))||1;
    const colWidth=grid.clientWidth/12;const rowHeight=24;
    handle.setPointerCapture(e.pointerId);
    const move=ev=>{
     const span=Math.max(1,Math.min(12,Math.round(startSpan+(ev.clientX-startX)/colWidth)));
     const rows=Math.max(4,Math.min(30,Math.round(startRows+(ev.clientY-startY)/rowHeight)));
     p.style.setProperty('--span',span);p.style.setProperty('--rows',rows);
    };
    const up=()=>{handle.removeEventListener('pointermove',move);handle.removeEventListener('pointerup',up);save();};
    handle.addEventListener('pointermove',move);handle.addEventListener('pointerup',up);
   });
  }
 });
 load();
})();

function tdEsc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
function stopTradeDetailLive(){
 tradeDetailLiveContext=null;tradeDetailLiveSeries=null;tradeDetailLiveLastTime=0;tradeDetailLiveBar=null;syncBybitSubscriptions();
}
let tradeTimelineRefreshTimer=null;
let tradeTimelineLiveSymbol=null;
function stopTradeTimelineLiveRefresh(){
 if(tradeTimelineRefreshTimer){clearInterval(tradeTimelineRefreshTimer);tradeTimelineRefreshTimer=null;}
 tradeTimelineLiveSymbol=null;
}
function startTradeTimelineLiveRefresh(symbol){
 stopTradeTimelineLiveRefresh();
 const sym=String(symbol||'').trim().toUpperCase();
 if(!sym)return;
 tradeTimelineLiveSymbol=sym;
 tradeTimelineRefreshTimer=setInterval(async()=>{
  const drawer=document.getElementById('tradeDrawer');
  if(!drawer?.classList.contains('open')||tradeTimelineLiveSymbol!==sym){stopTradeTimelineLiveRefresh();return;}
  try{
   const response=await fetch('/api/position-details/'+encodeURIComponent(sym),{cache:'no-store'});
   const data=await response.json();
   if(!response.ok||data.ok!==true)return;
   renderCompactTradeTimeline(document.getElementById('tdTimeline'),data.trade,data.decisions||[],data.snapshots||[]);
   const subtitle=document.getElementById('tdSubtitle');
   if(subtitle)subtitle.textContent=`Aktyvi pozicija · ${sym} · OPEN · laiko juosta atnaujinta ${new Date().toLocaleTimeString()}`;
  }catch(error){/* Keep the last complete timeline visible when a poll temporarily fails. */}
 },30000);
}
function closeTradeDrawer(){stopTradeDetailLive();stopTradeTimelineLiveRefresh();clearTradeEntryMarker();document.getElementById('tradeDrawer').classList.remove('open');document.getElementById('tradeDrawerBackdrop').classList.remove('open');if(tradeDetailChart){try{tradeDetailChart.remove();}catch(e){}tradeDetailChart=null;}if(tradeDetailResizeObserver){tradeDetailResizeObserver.disconnect();tradeDetailResizeObserver=null;}}

let tradeDetailChart=null, tradeDetailResizeObserver=null;
let tradeDetailEntryOverlay=null, tradeDetailEntryMarkerState=null, tradeDetailEntryRaf=0;
function clearTradeEntryMarker(){
 if(tradeDetailEntryRaf){cancelAnimationFrame(tradeDetailEntryRaf);tradeDetailEntryRaf=0;}
 if(tradeDetailEntryOverlay?.parentNode)tradeDetailEntryOverlay.remove();
 tradeDetailEntryOverlay=null;tradeDetailEntryMarkerState=null;
}
function renderTradeEntryMarker(){
 const state=tradeDetailEntryMarkerState, chart=tradeDetailChart, overlay=tradeDetailEntryOverlay;
 if(!state||!chart||!overlay)return;
 const point=overlay.querySelector('.td-entry-execution-dot');
 const connector=overlay.querySelector('.td-entry-connector');
 if(!point||!connector)return;
 // Candlestick charts place each OHLC bar at its candle timestamp (not at
 // every second inside the candle). Anchor ENTRY to that exact bar center.
 const x=chart.timeScale().timeToCoordinate(state.candleTime);
 const y=state.series.priceToCoordinate(state.entryPrice);
 if(x===null||x===undefined||y===null||y===undefined||!Number.isFinite(x)||!Number.isFinite(y)){
  point.style.display='none';connector.style.display='none';return;
 }
 point.style.left=`${x}px`;point.style.top=`${y}px`;point.style.display='block';
 point.title=`ENTRY fill ${state.entryPrice} · ${state.symbol} · ${state.direction}`;
 // If the simulated fill is outside the entry candle's OHLC range, draw a
 // connector from the nearest wick edge. Do not distort candle OHLC values.
 let anchorPrice=state.entryPrice;
 if(Number.isFinite(state.high)&&state.entryPrice>state.high)anchorPrice=state.high;
 else if(Number.isFinite(state.low)&&state.entryPrice<state.low)anchorPrice=state.low;
 const anchorY=state.series.priceToCoordinate(anchorPrice);
 if(anchorY!==null&&anchorY!==undefined&&Number.isFinite(anchorY)&&Math.abs(anchorY-y)>4){
  connector.style.left=`${x}px`;connector.style.top=`${Math.min(anchorY,y)}px`;
  connector.style.height=`${Math.abs(anchorY-y)}px`;connector.style.display='block';
 }else connector.style.display='none';
}
function scheduleTradeEntryMarkerRender(){
 if(tradeDetailEntryRaf)return;
 tradeDetailEntryRaf=requestAnimationFrame(()=>{tradeDetailEntryRaf=0;renderTradeEntryMarker();});
}
async function renderTradeCandles(t, decisions=[]){
 const host=document.getElementById('tdChart');
 stopTradeDetailLive();
 clearTradeEntryMarker();
 if(tradeDetailChart){try{tradeDetailChart.remove();}catch(e){}tradeDetailChart=null;}
 if(tradeDetailResizeObserver){tradeDetailResizeObserver.disconnect();tradeDetailResizeObserver=null;}
 host.innerHTML='<div class="muted" style="padding:18px">Kraunamos istorinės Bybit žvakės…</div>';
 const entryStatusInit=document.getElementById('tdEntryCandleStatus');if(entryStatusInit){entryStatusInit.classList.remove('warning');entryStatusInit.textContent='ENTRY žvakės diapazonas tikrinamas…';}
 if(!window.LightweightCharts){host.innerHTML='<div class="muted" style="padding:18px">Grafikų biblioteka nepasiekiama. Patikrink interneto ryšį.</div>';return;}
 const res=await fetch(t.exit_ts?('/api/trade-chart/'+encodeURIComponent(t.id)):('/api/trade-chart/open/'+encodeURIComponent(t.symbol)));
 const data=await res.json();
 if(!res.ok||!data.ok)throw new Error(data.error||'Nepavyko gauti istorinių žvakių');
 if(!data.candles||!data.candles.length){host.innerHTML='<div class="muted" style="padding:18px">Bybit nepateikė žvakių šiam sandorio laikotarpiui.</div>';return;}
 host.innerHTML='';
 const chart=LightweightCharts.createChart(host,{width:host.clientWidth,height:300,
  layout:{background:{color:'#101e30'},textColor:'#91a2b9'},
  grid:{vertLines:{color:'#1e2d40'},horzLines:{color:'#1e2d40'}},
  rightPriceScale:{borderColor:'#25364d'},
  localization:{locale:'lt-LT',timeFormatter:fmtTradingViewCrosshairTime},
  timeScale:{visible:true,borderVisible:true,borderColor:'#25364d',timeVisible:true,secondsVisible:false,tickMarkFormatter:fmtTradingViewAxisTick},
  crosshair:{mode:0,vertLine:{labelVisible:true},horzLine:{labelVisible:true}},
  handleScroll:{mouseWheel:true,pressedMouseMove:true,horzTouchDrag:true,vertTouchDrag:false},
  handleScale:{mouseWheel:true,pinch:true,axisPressedMouseMove:true}});
 const entryPrice=Number(data.entry_price??t.entry);
 const entryAbs=Math.abs(entryPrice||0);
 const pxPrecision=entryAbs>=1000?2:entryAbs>=100?3:entryAbs>=1?5:entryAbs>=0.01?8:10;
 const autoscaleEntryPad=Math.max(entryAbs*0.00002,1e-12);
 const candles=chart.addCandlestickSeries({upColor:'#00c98b',downColor:'#ff5d73',borderUpColor:'#00c98b',borderDownColor:'#ff5d73',wickUpColor:'#00c98b',wickDownColor:'#ff5d73',
  priceFormat:{type:'price',precision:pxPrecision,minMove:Math.pow(10,-pxPrecision)},
  autoscaleInfoProvider:original=>{
   const info=original();
   if(!info||!info.priceRange||!Number.isFinite(entryPrice)||entryPrice<=0)return info;
   // Explicitly include the exact PAPER fill price in the same right-axis scale
   // as the Bybit OHLC candles (not a separately normalized/rounded scale).
   return {priceRange:{minValue:Math.min(info.priceRange.minValue,entryPrice-autoscaleEntryPad),
                       maxValue:Math.max(info.priceRange.maxValue,entryPrice+autoscaleEntryPad)},
           margins:info.margins};
  }});
 candles.setData(data.candles);
 const tdCursorFooter=document.getElementById('tdChartCursorTime');
 if(tdCursorFooter){
  tdCursorFooter.textContent=`Laikotarpis: ${data.interval} · užveskite žymeklį ant žvakės, kad matytumėte datą ir laiką (Vilnius).`;
  chart.subscribeCrosshairMove(param=>{
   if(param&&param.time!==undefined&&param.time!==null){
    tdCursorFooter.textContent=`Žvakės laikas (Vilnius): ${fmtChartCursorTime(param.time)} · ${t.symbol} · ${data.interval}`;
    tdCursorFooter.classList.add('is-hovering');
   }else{
    tdCursorFooter.textContent=`Laikotarpis: ${data.interval} · užveskite žymeklį ant žvakės, kad matytumėte datą ir laiką (Vilnius).`;
    tdCursorFooter.classList.remove('is-hovering');
   }
  });
 }
 tradeDetailLiveSeries=candles;
 tradeDetailLiveLastTime=data.candles.length?Number(data.candles[data.candles.length-1].time):0;
 tradeDetailLiveBar=data.candles.length?{...data.candles[data.candles.length-1]}:null;
 const entryLinePrice=entryPrice;
 if(Number.isFinite(entryLinePrice)&&entryLinePrice>0){
  candles.createPriceLine({price:entryLinePrice,color:'#22c99a',lineWidth:2,lineStyle:2,
   axisLabelVisible:true,title:`ENTRY ${entryLinePrice.toFixed(pxPrecision)}`});
 }
 // Separate the original entry SL from the currently active protective stop.
 const initialSl=Number(t.initial_stop||t.entry_stop||t.stop_loss||t.sl);
 const activeSl=Number(t.active_stop||t.stop||t.entry_stop||t.initial_stop||t.stop_loss||t.sl);
 const tpActivated=Number(t.tp_activated||0)===1||Boolean(t.tp_reached_ts);
 const isLong=String(t.direction||'LONG').toUpperCase()==='LONG';
 const slDiffers=Number.isFinite(initialSl)&&initialSl>0&&Number.isFinite(activeSl)&&activeSl>0&&Math.abs(initialSl-activeSl)>Math.max(Math.abs(initialSl)*1e-8,1e-12);
 if(slDiffers){
  candles.createPriceLine({price:initialSl,color:'#8794a8',lineWidth:1,lineStyle:2,axisLabelVisible:true,title:'INITIAL SL · HISTORINIS'});
 }
 if(Number.isFinite(activeSl)&&activeSl>0){
  candles.createPriceLine({price:activeSl,color:'#ff5d73',lineWidth:2,lineStyle:0,axisLabelVisible:true,title:tpActivated?'ACTIVE SL · TRAILING':'ACTIVE SL'});
 }
 const liquidation=Number(t.liquidation_price);
 if(Number.isFinite(liquidation)&&liquidation>0){
  candles.createPriceLine({price:liquidation,color:'#ff9f43',lineWidth:2,lineStyle:2,axisLabelVisible:true,title:'LIQ · Mark Price'});
 }
 if(t.exit_ts)candles.createPriceLine({price:Number(t.exit),color:'#f08a72',lineWidth:2,lineStyle:2,axisLabelVisible:true,title:'EXIT'});
 // Before activation, show the live TP target. After activation it is a historical milestone, not an active order.
 const tp=Number(t.target),tpReachedPrice=Number(t.tp_reached_price||t.target);
 window.__tradeTpReachedAt=null;window.__tradeTpReachedPrice=null;
 if(!tpActivated&&Number.isFinite(tp)&&tp>0){
  candles.createPriceLine({price:tp,color:'#e6b84a',lineWidth:2,lineStyle:2,axisLabelVisible:true,title:'ACTIVE TP TARGET'});
 }
 if(tpActivated&&t.tp_reached_ts){
  const eventSec=Math.floor(Date.parse(t.tp_reached_ts)/1000);
  if(Number.isFinite(eventSec)){
   const tpCandle=data.candles.reduce((a,b)=>Math.abs(b.time-eventSec)<Math.abs(a.time-eventSec)?b:a,data.candles[0]);
   window.__tradeTpReachedAt=tpCandle.time;
   window.__tradeTpReachedPrice=Number.isFinite(tpReachedPrice)&&tpReachedPrice>0?tpReachedPrice:null;
  }
 }

 const nearest=target=>data.candles.reduce((a,b)=>Math.abs(b.time-target)<Math.abs(a.time-target)?b:a,data.candles[0]);
 const entryCandle=(Number.isFinite(Number(data.entry_candle_time))
  ? data.candles.find(c=>Number(c.time)===Number(data.entry_candle_time))
  : null) || nearest(data.entry_time);
 // The entry marker is a price/time point, not an aboveBar/belowBar glyph.
 // This keeps the visual marker on the exact execution line and on the candle
 // that contains the entry timestamp.
 tradeDetailEntryOverlay=document.createElement('div');
 tradeDetailEntryOverlay.className='td-entry-overlay';
 tradeDetailEntryOverlay.innerHTML='<div class="td-entry-connector"></div><div class="td-entry-execution-dot"></div>';
 host.appendChild(tradeDetailEntryOverlay);
 const entryLow=Number(entryCandle.low),entryHigh=Number(entryCandle.high);
 const entryWithinRange=Number.isFinite(entryLow)&&Number.isFinite(entryHigh)&&entryPrice>=entryLow&&entryPrice<=entryHigh;
 tradeDetailEntryMarkerState={series:candles,candleTime:entryCandle.time,entryPrice,
  low:entryLow,high:entryHigh,withinRange:entryWithinRange,symbol:String(t.symbol||''),direction:isLong?'LONG':'SHORT'};
 const entryStatus=document.getElementById('tdEntryCandleStatus');
 if(entryStatus){
  const statusText=!data.entry_candle_match?'ENTRY žvakė nerasta pagal įėjimo laiką – rodoma artimiausia žvakė.':entryWithinRange?'ENTRY fill patenka į įėjimo žvakės OHLC diapazoną.':'PAPER fill nepatenka į Bybit įėjimo žvakės OHLC diapazoną – parodytas tikslus fill ir jungtis iki artimiausios wick ribos.';
  entryStatus.classList.toggle('warning',!data.entry_candle_match||!entryWithinRange);
  entryStatus.textContent=`ENTRY ${entryPrice.toFixed(pxPrecision)} · žvakė ${entryCandle.time?fmtChartCursorTime(entryCandle.time):'—'} · LOW ${Number.isFinite(entryLow)?entryLow.toFixed(pxPrecision):'—'} / HIGH ${Number.isFinite(entryHigh)?entryHigh.toFixed(pxPrecision):'—'} · ${statusText}`;
 }
 const markers=[];
 // Keep execution events visible on the trade chart: TP milestone, fee-adjusted BE and trailing updates.
 (Array.isArray(decisions)?decisions:[]).forEach(ev=>{
  const reason=String(ev.reason||'').toLowerCase(),sec=Math.floor(Date.parse(ev.ts||'')/1000);
  if(!Number.isFinite(sec))return;
  if(reason.includes('tp reached')){const c=nearest(sec);markers.push({time:c.time,position:isLong?'aboveBar':'belowBar',color:'#e6b84a',shape:'circle',text:'TP'});}
  else if(reason.includes('moved to fee-adjusted breakeven')||reason.includes('moved to breakeven')){const c=nearest(sec);markers.push({time:c.time,position:isLong?'aboveBar':'belowBar',color:'#65b9ff',shape:'circle',text:'BE'});}
  else if(reason.includes('trailing stop')&&(reason.includes('tightened')||reason.includes('moved'))){const c=nearest(sec);markers.push({time:c.time,position:isLong?'aboveBar':'belowBar',color:'#f5bd4f',shape:'square',text:'T'});}
 });
 if(t.exit_ts){const exitCandle=nearest(data.exit_time),why=String(t.reason||'').toUpperCase();const exitTag=why.includes('TRAIL')?'TRAIL':why.includes('LIQ')?'LIQ':(why.includes('STOP')||why.includes('LOSS')||why.includes('SL'))?'SL':'EXIT';markers.push({time:exitCandle.time,position:isLong?'aboveBar':'belowBar',color:exitTag==='TRAIL'?'#f5bd4f':exitTag==='LIQ'?'#ff9f43':exitTag==='SL'?'#ff5d73':'#f08a72',shape:isLong?'arrowDown':'arrowUp',text:exitTag});}
 if(Number.isFinite(window.__tradeTpReachedAt)&&!markers.some(m=>m.text==='TP')){
  markers.push({time:window.__tradeTpReachedAt,position:isLong?'aboveBar':'belowBar',color:'#e6b84a',shape:'circle',text:'TP'});
 }
 window.__tradeTpReachedAt=null;window.__tradeTpReachedPrice=null;
 candles.setMarkers(markers);
 chart.timeScale().fitContent();
 chart.priceScale('right').applyOptions({autoScale:true,scaleMargins:{top:0.10,bottom:0.10}});
 // Keep the fill point locked to the same chart coordinates when the user
 // pans/zooms, the chart resizes, or live candles extend.
 chart.subscribeCrosshairMove(scheduleTradeEntryMarkerRender);
 chart.timeScale().subscribeVisibleLogicalRangeChange(scheduleTradeEntryMarkerRender);
 tradeDetailChart=chart;
 const ro=new ResizeObserver(()=>{if(tradeDetailChart&&host.clientWidth){tradeDetailChart.applyOptions({width:host.clientWidth});scheduleTradeEntryMarkerRender();}});
 ro.observe(host);tradeDetailResizeObserver=ro;
 // Re-apply once the first layout pass has measured the axis and candle pane.
 requestAnimationFrame(()=>{if(tradeDetailChart===chart){chart.priceScale('right').applyOptions({autoScale:true});chart.timeScale().fitContent();scheduleTradeEntryMarkerRender();}});
 document.getElementById('tdInterval').textContent=`Bybit Linear · ${data.interval} · ${data.candles.length} žvakių${t.exit_ts?' · UŽDARYTA':' · OPEN'}`;
 const liveQuote=document.getElementById('tdLiveQuote');
 if(t.exit_ts){if(liveQuote)liveQuote.textContent='ISTORINIS GRAFIKAS · sandoris uždarytas';}
 else{
  tradeDetailLiveContext={symbol:String(t.symbol||'').toUpperCase(),interval:data.interval};
  if(liveQuote)liveQuote.textContent='BYBIT WS LIVE · laukiama kainos srauto…';
  syncBybitSubscriptions();
  const cached=bybitTickerCache.get(tradeDetailLiveContext.symbol);if(cached)updateTradeDetailQuote(tradeDetailLiveContext.symbol,cached);
 }
}
async function openTradeDetails(id,isOpen=false){
 stopTradeTimelineLiveRefresh();
 const drawer=document.getElementById('tradeDrawer'),back=document.getElementById('tradeDrawerBackdrop');
 drawer.classList.add('open');back.classList.add('open');
 document.getElementById('tdTitle').textContent='TRADE DETAILS';
 document.getElementById('tdSubtitle').textContent='Kraunami sandorio duomenys…';
 document.getElementById('tdSummary').innerHTML='';
 document.getElementById('tdChart').innerHTML='<div class="muted">Kraunami kainos duomenys…</div>';
 document.getElementById('tdTimeline').innerHTML='<div class="muted">Kraunama analizės istorija…</div>';
 try{
  const res=await fetch(isOpen?('/api/position-details/'+encodeURIComponent(id)):('/api/trade/'+encodeURIComponent(id)));const d=await res.json();if(!res.ok||!d.ok)throw new Error(d.error||'Nepavyko gauti sandorio');
  const t=d.trade,dir=String(t.direction||'LONG').toUpperCase(),fmt=n=>Number(n||0).toLocaleString('en-US',{maximumFractionDigits:10});
  // The same canonical analysis bundle is used by Dashboard Live Analysis and the AI Analysis page.
  loadTradeEntryAnalysis(t);
  // Recover cleared TP from decision history and use its persisted activation timestamp.
  const decisions=d.decisions||[];
  const tpEvent=decisions.find(x=>/TP reached/i.test(String(x.reason||'')));
  const latestStopDecision=decisions.slice().reverse().find(x=>Number(x.stop)>0);
  if(!(Number(t.active_stop)>0))t.active_stop=Number(latestStopDecision?.stop||t.entry_stop||t.initial_stop)||null;
  if(tpEvent){
   t.tp_activated=1;
   t.tp_reached_ts=tpEvent.ts;
   if(!(Number(t.tp_reached_price)>0)){
    const prior=decisions.filter(x=>x.ts<=tpEvent.ts&&Number(x.target)>0).slice(-1)[0];
    if(prior)t.tp_reached_price=Number(prior.target);
   }
  }
  document.getElementById('tdTitle').textContent=`${t.symbol} · ${dir}`;
  document.getElementById('tdSubtitle').textContent=t.exit_ts?`Sandoris #${t.id} · ${t.reason||'—'}`:`Aktyvi pozicija · ${t.symbol} · OPEN`;
  const snaps=d.snapshots||[];

  const latestPrice=Number(t.last_price ?? (snaps.length?snaps[snaps.length-1].price:null) ?? (decisions.length?decisions[decisions.length-1].price:null));
  const entry=Number(t.entry)||0,qty=Number(t.qty)||0,margin=Number(t.margin)||0;
  const pnl=t.exit_ts?Number(t.pnl||0):(Number.isFinite(latestPrice)&&latestPrice>0?qty*(latestPrice-entry)*(dir==='LONG'?1:-1):0);
  const pnlBase=margin>0?margin:(entry>0&&qty>0?entry*qty/Math.max(1,Number(t.leverage)||1):0);
  const pnlPct=pnlBase>0?(pnl/pnlBase)*100:0;
  const dur=((t.exit_ts?new Date(t.exit_ts):new Date())-new Date(t.entry_ts))/60000;
  const pnlText=`${pnl>=0?'+':''}${pnl.toFixed(2)} USDT · ${pnlPct>=0?'+':''}${pnlPct.toFixed(2)}%`;
  const stats=[['P/L · USDT / %',pnlText],['Kainos įėjimas',fmt(t.entry)],['Kainos išėjimas',t.exit_ts?fmt(t.exit):'—'],['Kiekis',fmt(t.qty)],['Svertas',t.leverage?`${fmt(t.leverage)}x`:'—'],['Likvidacijos kaina',t.liquidation_price?fmt(t.liquidation_price):'—'],['Trukmė',Number.isFinite(dur)?`${Math.max(0,Math.round(dur))} min`:'—']];
  document.getElementById('tdSummary').innerHTML=stats.map((x,i)=>`<div class="td-stat"><small>${x[0]}</small><b class="${i===0?(pnl>=0?'positive':'negative'):''}">${tdEsc(x[1])}</b></div>`).join('');
  await renderTradeCandles(t,decisions);
  renderCompactTradeTimeline(document.getElementById('tdTimeline'),t,decisions,snaps);
  if(!t.exit_ts)startTradeTimelineLiveRefresh(t.symbol);
  else stopTradeTimelineLiveRefresh();
 }catch(e){const timeline=document.getElementById('tdTimeline');if(timeline)timeline.innerHTML=`<div class="negative">${strategyEsc(e.message)}</div>`;}
}
// Robust click delegation for active OPEN rows (capture phase; survives table refresh/re-render).
document.getElementById('tradeHistory').addEventListener('click',function(e){
 const row=e.target.closest('tr[data-open-index]');
 if(!row)return;
 if(e.target.closest('button,a,input,select,textarea'))return;
 const idx=Number(row.dataset.openIndex);
 const pos=(window.__tradeOpenRows||[])[idx];
 if(pos&&pos.symbol){e.preventDefault();e.stopPropagation();openTradeDetails(pos.symbol,true);}
},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape')closeTradeDrawer();});
</script>
<div id="tradeDrawerBackdrop" class="trade-drawer-backdrop" onclick="closeTradeDrawer()"></div>
<aside id="tradeDrawer" class="trade-drawer" aria-label="Sandorio informacija">
 <div class="trade-drawer-head"><div><div class="cardtitle" id="tdTitle">TRADE DETAILS</div><div class="muted" id="tdSubtitle">Sandorio istorija</div></div><button class="td-close" onclick="closeTradeDrawer()">✕</button></div>
 <div id="tdSummary" class="td-summary"></div>
 <div class="td-section"><div class="td-section-title">INTERAKTYVUS ŽVAKIŲ GRAFIKAS · AKTYVIAM SANDORIUI GYVAS</div><div id="tdChart" class="td-chart"><div class="muted">Kraunami duomenys…</div></div><div id="tdEntryCandleStatus" class="td-entry-status">ENTRY žvakės diapazonas tikrinamas…</div><div id="tdChartCursorTime" class="td-chart-cursor-time">Užveskite žymeklį ant žvakės – data ir laikas bus rodomi čia (Vilnius).</div><div id="tdLiveQuote" class="td-live-quote">Bybit Linear kainos laukiamos…</div><div class="td-legend"><span>● ENTRY · įėjimas</span><span>● INITIAL SL · pradinis (istorinis)</span><span>● ACTIVE SL · dabartinis apsauginis</span><span>● LIQ · likvidacija</span><span>● EXIT · uždarymas</span><span id="tdInterval">Bybit Linear žvakės</span></div></div>
 <div class="td-section"><div class="td-section-title">SANDORIO ANALIZĖ IR ĮVYKIŲ LAIKO JUOSTA</div><div class="analysis-note" style="margin:-5px 0 9px">Naujausi įvykiai viršuje · 15 min. grupės · atidaryk grupę, kad matytum visus sprendimus ir rodiklius.</div>
  <details class="td-entry-analysis" id="tdEntryAnalysis">
   <summary><span>Atidarymo analizė · 15m / 1h / 4h</span><small data-analysis-fold-label>Analizė sandorio atidarymo metu</small></summary>
   <div id="tdSharedMarketAnalysis"><div class="muted">Kraunama bendra 15m / 1h / 4h analizė…</div></div>
  </details>
  <div id="tdTimeline" class="td-timeline"></div>
 </div>
</aside>
</body></html>
"""

def _auto_strategy_history_worker():
    """Initial full-history pass, then rescan every 15m after new snapshots arrive."""
    last_scanned_ts = None
    last_scan_at = 0.0
    while True:
        try:
            meta = _strategy_snapshot_meta()
            latest = meta.get("last_ts")
            due = bool(latest) and latest != last_scanned_ts and (last_scan_at == 0.0 or time.time() - last_scan_at >= 900)
            if due:
                with _strategy_history_scan_lock:
                    already_running = bool(_strategy_history_scan.get("running"))
                if not already_running:
                    _run_full_history_strategy_scan()
                    with _strategy_history_scan_lock:
                        scan_ok = _strategy_history_scan.get("returncode") == 0
                    last_scan_at = time.time()
                    if scan_ok:
                        last_scanned_ts = meta.get("last_ts")
        except Exception as exc:
            log(f"STRATEGY HISTORY AUTO-SCAN ERROR: {exc}")
        time.sleep(60)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open("http://127.0.0.1:8765")).start()
    print(f"V{(ROOT / 'VERSION').read_text(encoding='utf-8').strip()} dashboard: http://127.0.0.1:8765", flush=True)
    threading.Thread(target=_auto_strategy_history_worker, daemon=True, name="strategy-history-auto").start()
    _ensure_monitor_collector()
    # Starting the dashboard service also starts PAPER trading by default.
    try:
        # start() accesses Flask-backed helpers; provide the application context
        # during automatic PAPER worker startup.
        _start_paper_engine_on_dashboard_boot()
        log(f"V{(ROOT / 'VERSION').read_text(encoding='utf-8').strip()}: dashboard startup requested PAPER trading automatically.")
    except Exception as startup_error:
        log(f"ERROR: automatic PAPER trading startup failed: {startup_error}")
    app.run(host="127.0.0.1", port=8765, debug=False, threaded=True)
