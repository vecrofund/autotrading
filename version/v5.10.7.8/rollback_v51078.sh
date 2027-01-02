#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.8"
SERVICE="autotrading.service"
[ -f "$NEW/PREVIOUS_VERSION_PATH" ] || { echo "KLAIDA: nėra PREVIOUS_VERSION_PATH"; exit 1; }
OLD="$(cat "$NEW/PREVIOUS_VERSION_PATH")"
[ -d "$OLD" ] && [ -f "$OLD/VERSION" ] && grep -Fxq "5.10.7.7" "$OLD/VERSION" || {
    echo "KLAIDA: ankstesnė versija nerasta arba ne V5.10.7.7"; exit 1;
}
WAS_ACTIVE=0
if systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then WAS_ACTIVE=1; fi
if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user stop "$SERVICE"
    for _ in $(seq 1 30); do
        if ! systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then break; fi
        sleep 1
    done
    systemctl --user is-active --quiet "$SERVICE" 2>/dev/null && {
        echo "KLAIDA: servisas nesustojo per 30 s; current nepakeistas"; exit 1;
    }
fi
ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" -eq 1 ]; then systemctl --user start "$SERVICE"; fi
echo "ROLLBACK OK"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "VERSION=$(cat "$BASE/current/VERSION")"
echo "Pastaba: sėkmingos HULL migracijos grąžinimas į v5.10.7.7 neatkuria HULL Forward pozicijų."
