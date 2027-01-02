#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.7"
SERVICE="autotrading.service"
[ -f "$NEW/PREVIOUS_VERSION_PATH" ] || { echo "KLAIDA: nėra PREVIOUS_VERSION_PATH"; exit 1; }
OLD="$(cat "$NEW/PREVIOUS_VERSION_PATH")"
[ -d "$OLD" ] && [ -f "$OLD/VERSION" ] && grep -Fxq "5.10.7.6" "$OLD/VERSION" || {
    echo "KLAIDA: ankstesnė versija nerasta arba ne V5.10.7.6"; exit 1;
}
WAS_ACTIVE=0
if systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then WAS_ACTIVE=1; fi
if [ "$WAS_ACTIVE" -eq 1 ]; then systemctl --user stop "$SERVICE"; fi
ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" -eq 1 ]; then systemctl --user start "$SERVICE"; fi
echo "ROLLBACK OK"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "VERSION=$(cat "$BASE/current/VERSION")"
