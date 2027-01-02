#!/usr/bin/env bash
set -euo pipefail

SYSTEMD_USER_DIR="${XDG_CONFIG_HOME:-${HOME:?HOME is not set}/.config}/systemd/user"
systemctl --user disable --now elite-supervisor.timer
rm -f "$SYSTEMD_USER_DIR/elite-supervisor.timer" "$SYSTEMD_USER_DIR/elite-supervisor.service"
systemctl --user daemon-reload
