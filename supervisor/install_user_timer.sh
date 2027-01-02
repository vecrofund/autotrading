#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-${HOME:?HOME is not set}/.config}/systemd/user"
mkdir -p "$SYSTEMD_USER_DIR"
install -m 0644 "$PROJECT_ROOT/supervisor/systemd/elite-supervisor.service" "$SYSTEMD_USER_DIR/elite-supervisor.service"
install -m 0644 "$PROJECT_ROOT/supervisor/systemd/elite-supervisor.timer" "$SYSTEMD_USER_DIR/elite-supervisor.timer"
systemctl --user daemon-reload
systemctl --user enable --now elite-supervisor.timer
systemctl --user status --no-pager elite-supervisor.timer
