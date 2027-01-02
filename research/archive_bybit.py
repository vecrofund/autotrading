import os
import sys
import time
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

try:
    import requests
except ImportError:
    print("ERROR: requests biblioteka nerasta.")
    sys.exit(1)

ROOT = Path.home() / "autotrading"
ARCHIVE = ROOT / "research" / "market_archive.sqlite3"
ACTIVE_DB = ROOT / "version" / "v5.10.7.3" / "paper_trading.sqlite3"

BASE_URL = "https://api.bybit.com"
DAYS = int(os.getenv("ARCHIVE_DAYS", "30"))
INTERVALS = {
    "5m":  ("5", 300_000),
    "15m": ("15", 900_000),
    "1h":  ("60", 3_600_000),
    "4h":  ("240", 14_400_000),
    "1d":  ("D", 86_400_000),
}
DEFAULT_TIMEFRAMES = ("15m", "1h", "4h", "1d")
TIMEFRAMES = tuple(
    value.strip()
    for value in os.getenv("ARCHIVE_TIMEFRAMES", ",".join(DEFAULT_TIMEFRAMES)).split(",")
    if value.strip()
)
LIMIT = 1000
REQUEST_PAUSE = 0.35
TIMEOUT = 25

if DAYS < 1 or DAYS > 365:
    raise SystemExit("ERROR: ARCHIVE_DAYS turi būti tarp 1 ir 365.")
if not TIMEFRAMES or any(timeframe not in INTERVALS for timeframe in TIMEFRAMES):
    raise SystemExit(
        "ERROR: ARCHIVE_TIMEFRAMES turi būti sąrašas iš: "
        + ", ".join(INTERVALS)
    )

if ARCHIVE.resolve() == ACTIVE_DB.resolve():
    raise SystemExit("SAFETY ERROR: archyvas negali būti aktyvi boto DB.")

session = requests.Session()
session.headers.update({"User-Agent": "autotrading-research-archive/1.0"})
last_request = 0.0


def api_get(path, params):
    global last_request
    url = BASE_URL + path
    for attempt in range(7):
        wait = REQUEST_PAUSE - (time.monotonic() - last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            response = session.get(url, params=params, timeout=TIMEOUT)
            last_request = time.monotonic()

            if response.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(2 ** attempt, 30))
                continue

            response.raise_for_status()
            data = response.json()

            if data.get("retCode") != 0:
                code = data.get("retCode")
                msg = data.get("retMsg", "unknown")
                if code in (10006, 10016):
                    time.sleep(min(2 ** attempt, 30))
                    continue
                raise RuntimeError(f"Bybit retCode={code}: {msg}")

            return data.get("result") or {}

        except (requests.RequestException, ValueError) as exc:
            if attempt == 6:
                raise
            time.sleep(min(2 ** attempt, 30))

    raise RuntimeError(f"API užklausa nepavyko: {path}")


def init_db(con):
    con.executescript("""
    PRAGMA journal_mode=WAL;
    PRAGMA synchronous=NORMAL;
    PRAGMA busy_timeout=30000;

    CREATE TABLE IF NOT EXISTS instruments (
        symbol TEXT PRIMARY KEY,
        base_coin TEXT,
        quote_coin TEXT,
        settle_coin TEXT,
        contract_type TEXT,
        status TEXT,
        first_seen_utc TEXT,
        last_seen_utc TEXT
    );

    CREATE TABLE IF NOT EXISTS candles (
        symbol TEXT NOT NULL,
        timeframe TEXT NOT NULL,
        open_time_ms INTEGER NOT NULL,
        close_time_ms INTEGER NOT NULL,
        open REAL NOT NULL,
        high REAL NOT NULL,
        low REAL NOT NULL,
        close REAL NOT NULL,
        volume REAL NOT NULL,
        turnover REAL NOT NULL,
        fetched_at_utc TEXT NOT NULL,
        PRIMARY KEY(symbol, timeframe, open_time_ms)
    );

    CREATE INDEX IF NOT EXISTS idx_candles_time
        ON candles(timeframe, open_time_ms);

    CREATE TABLE IF NOT EXISTS archive_errors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        occurred_at_utc TEXT NOT NULL,
        symbol TEXT,
        timeframe TEXT,
        error TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS archive_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at_utc TEXT NOT NULL,
        finished_at_utc TEXT,
        days_requested INTEGER NOT NULL,
        symbols_found INTEGER DEFAULT 0,
        candles_inserted INTEGER DEFAULT 0,
        errors INTEGER DEFAULT 0,
        status TEXT NOT NULL
    );
    """)
    con.commit()


def get_instruments():
    result = []
    cursor = None
    seen_cursors = set()

    while True:
        params = {"category": "linear", "status": "Trading", "limit": 1000}
        if cursor:
            params["cursor"] = cursor

        data = api_get("/v5/market/instruments-info", params)
        result.extend(data.get("list") or [])

        next_cursor = data.get("nextPageCursor") or ""
        if not next_cursor:
            break
        if next_cursor in seen_cursors:
            raise RuntimeError("Instrumentų puslapiavimo ciklas: cursor kartojasi.")
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    # Tik aktyvūs USDT atsiskaitomi linear perpetual kripto kontraktai.
    selected = []
    for item in result:
        if (
            item.get("status") == "Trading"
            and item.get("quoteCoin") == "USDT"
            and item.get("settleCoin") == "USDT"
            and item.get("contractType") == "LinearPerpetual"
            and item.get("symbol", "").endswith("USDT")
        ):
            selected.append(item)

    symbols = sorted({x["symbol"]: x for x in selected}.values(),
                     key=lambda x: x["symbol"])
    if not symbols:
        raise RuntimeError(
            "Nerasta tinkamų USDT perpetual instrumentų. "
            "Archyvavimas sustabdytas, kad nebūtų kaupiama netinkama rinka."
        )
    return symbols


def save_instruments(con, instruments):
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (
            x["symbol"], x.get("baseCoin"), x.get("quoteCoin"),
            x.get("settleCoin"), x.get("contractType"), x.get("status"),
            now, now
        )
        for x in instruments
    ]
    con.executemany("""
        INSERT INTO instruments
        (symbol,base_coin,quote_coin,settle_coin,contract_type,status,
         first_seen_utc,last_seen_utc)
        VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(symbol) DO UPDATE SET
          base_coin=excluded.base_coin,
          quote_coin=excluded.quote_coin,
          settle_coin=excluded.settle_coin,
          contract_type=excluded.contract_type,
          status=excluded.status,
          last_seen_utc=excluded.last_seen_utc
    """, rows)
    con.commit()


def archive_symbol(con, symbol, timeframe, interval, start_ms, now_ms):
    inserted = 0
    interval_ms = INTERVALS[timeframe][1]
    first_open = ((start_ms + interval_ms - 1) // interval_ms) * interval_ms
    last_open = ((now_ms - interval_ms) // interval_ms) * interval_ms
    if first_open > last_open:
        return 0

    cached_opens = con.execute("""
        SELECT open_time_ms FROM candles
        WHERE symbol=? AND timeframe=?
          AND open_time_ms BETWEEN ? AND ?
        ORDER BY open_time_ms
    """, (symbol, timeframe, first_open, last_open)).fetchall()
    missing_open = first_open
    for (open_time,) in cached_opens:
        if open_time != missing_open:
            break
        missing_open += interval_ms
    if missing_open > last_open:
        return 0

    start_ms = missing_open
    end_cursor = now_ms
    previous_min = None

    while end_cursor >= start_ms:
        result = api_get("/v5/market/kline", {
            "category": "linear",
            "symbol": symbol,
            "interval": interval,
            "start": start_ms,
            "end": end_cursor,
            "limit": LIMIT,
        })

        raw = result.get("list") or []
        if not raw:
            break

        fetched_at = datetime.now(timezone.utc).isoformat()
        rows = []
        opens = []

        for candle in raw:
            if len(candle) < 7:
                continue
            try:
                open_ms = int(candle[0])
                open_price, high, low, close, volume, turnover = map(
                    float, candle[1:7]
                )
            except (TypeError, ValueError):
                continue

            close_ms = open_ms + INTERVALS[timeframe][1] - 1

            # Neįtraukiame dar neužbaigtos žvakės.
            if open_ms < start_ms or close_ms >= now_ms:
                continue

            values = (open_price, high, low, close, volume, turnover)
            if not all(map(lambda v: v >= 0 and v < float("inf"), values)):
                continue
            if min(open_price, high, low, close) <= 0:
                continue
            if high < max(open_price, close, low):
                continue
            if low > min(open_price, close, high):
                continue

            opens.append(open_ms)
            rows.append((
                symbol, timeframe, open_ms, close_ms,
                open_price, high, low, close, volume, turnover, fetched_at
            ))

        if rows:
            before = con.total_changes
            con.executemany("""
                INSERT OR IGNORE INTO candles
                (symbol,timeframe,open_time_ms,close_time_ms,
                 open,high,low,close,volume,turnover,fetched_at_utc)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """, rows)
            inserted += con.total_changes - before
            con.commit()

        if not opens:
            break

        min_open = min(opens)
        if previous_min is not None and min_open >= previous_min:
            break
        previous_min = min_open

        if len(raw) < LIMIT:
            break

        end_cursor = min_open - 1

    return inserted


def main():
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ARCHIVE, timeout=30)
    con.row_factory = sqlite3.Row
    init_db(con)

    started = datetime.now(timezone.utc).isoformat()
    run_id = con.execute("""
        INSERT INTO archive_runs
        (started_at_utc,days_requested,status)
        VALUES(?,?,?)
    """, (started, DAYS, "RUNNING")).lastrowid
    con.commit()

    total_inserted = 0
    errors = 0

    try:
        now_ms = int(time.time() * 1000)
        start_ms = now_ms - DAYS * 86_400_000

        print("===== BYBIT ARCHIVE START =====")
        print("Archive:", ARCHIVE)
        print("Days:", DAYS)
        print("Timeframes:", ", ".join(INTERVALS))

        instruments = get_instruments()
        save_instruments(con, instruments)
        symbols = [x["symbol"] for x in instruments]
        print("Active USDT perpetual symbols:", len(symbols))

        for timeframe in TIMEFRAMES:
            interval, _ = INTERVALS[timeframe]
            tf_inserted = 0
            print(f"\n===== TIMEFRAME {timeframe} =====")

            for index, symbol in enumerate(symbols, 1):
                try:
                    count = archive_symbol(
                        con, symbol, timeframe, interval, start_ms, now_ms
                    )
                    tf_inserted += count
                    total_inserted += count
                except Exception as exc:
                    errors += 1
                    con.execute("""
                        INSERT INTO archive_errors
                        (occurred_at_utc,symbol,timeframe,error)
                        VALUES(?,?,?,?)
                    """, (
                        datetime.now(timezone.utc).isoformat(),
                        symbol, timeframe, str(exc)[:1000]
                    ))
                    con.commit()
                    print(f"ERROR {symbol} {timeframe}: {exc}")

                if index % 25 == 0 or index == len(symbols):
                    print(
                        f"{timeframe}: {index}/{len(symbols)} "
                        f"symbols; inserted={tf_inserted}; errors={errors}",
                        flush=True
                    )

        finished = datetime.now(timezone.utc).isoformat()
        con.execute("""
            UPDATE archive_runs
            SET finished_at_utc=?,symbols_found=?,candles_inserted=?,
                errors=?,status=?
            WHERE id=?
        """, (
            finished, len(symbols), total_inserted, errors,
            "COMPLETED" if errors == 0 else "COMPLETED_WITH_ERRORS",
            run_id
        ))
        con.commit()

        print("\n===== ARCHIVE COVERAGE =====")
        for tf in INTERVALS:
            row = con.execute("""
                SELECT COUNT(*) AS n, COUNT(DISTINCT symbol) AS symbols,
                       MIN(open_time_ms) AS first_ms,
                       MAX(open_time_ms) AS last_ms
                FROM candles WHERE timeframe=?
            """, (tf,)).fetchone()

            first = (
                datetime.fromtimestamp(row["first_ms"] / 1000, timezone.utc).isoformat()
                if row["first_ms"] else "NONE"
            )
            last = (
                datetime.fromtimestamp(row["last_ms"] / 1000, timezone.utc).isoformat()
                if row["last_ms"] else "NONE"
            )
            print(
                f"{tf}: candles={row['n']} symbols={row['symbols']} "
                f"first={first} last={last}"
            )

        print("\n===== FINAL DATABASE CHECK =====")
        print("integrity_check:", con.execute("PRAGMA integrity_check").fetchone()[0])
        print("archive_file_bytes:", ARCHIVE.stat().st_size)
        print("new_candles_inserted:", total_inserted)
        print("errors:", errors)
        print("run_status:",
              con.execute("SELECT status FROM archive_runs WHERE id=?",
                          (run_id,)).fetchone()[0])
        print("===== ARCHIVE FINISHED =====")

        if errors:
            print("WARNING: klaidų yra. Prieš backtestą reikės jas peržiūrėti.")
            return 2
        return 0

    except Exception as exc:
        con.execute("""
            UPDATE archive_runs
            SET finished_at_utc=?,errors=errors+1,status='FAILED'
            WHERE id=?
        """, (datetime.now(timezone.utc).isoformat(), run_id))
        con.commit()
        print("FATAL:", repr(exc))
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
