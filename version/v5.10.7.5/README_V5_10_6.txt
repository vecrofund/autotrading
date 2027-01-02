AutoTrading v5.10.6
Upgrade base: v5.10.5

SYSTEM MONITORING PAGE
- Adds a dedicated "Monitoringas" page to the dashboard menu.
- Measures the PAPER engine child process and Flask dashboard process separately using Linux /proc; no psutil dependency.
- Captures per-process CPU percent normalized to one logical CPU core, process RSS/VSZ, threads, file descriptors, uptime, and bot process read/write I/O counters.
- Captures host CPU, load averages, host RAM, filesystem capacity/free space, trading DB size, and scanner status fields when exposed by market_scan_status.json.
- Samples every 15 seconds by default (MONITOR_SAMPLE_SECONDS configurable, bounded to 10..60 seconds).
- Persists samples for 30 days in a separate stable database: $HOME/autotrading/monitoring_history.sqlite3 when deployed in the version/ directory.
- Monitoring runs in the background whether or not the Monitoringas page is open.
- The VPS fit estimate uses combined bot + Dashboard CPU p95 and combined process RAM peak. It does not issue a verdict until at least 24h are observed; 48-72h is recommended before selecting a VPS.
- No extra Bybit requests are made for monitoring. API latency/errors are shown only if the existing scan status file exports them; otherwise the UI says they are not measured.
- Host CPU is machine-wide utilization; bot and Dashboard CPU are normalized to one core, so they can be compared with a 1-vCPU VPS.

SCOPE
- Only dashboard.py, VERSION, README and validation report are added/changed in the upgrade overlay.
- Trading logic, trading database schema, open positions, API settings and PAPER execution are unchanged.
- Monitoring history is intentionally stored outside version folders to persist across upgrades.
