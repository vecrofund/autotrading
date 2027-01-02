#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.7"
SERVICE="autotrading.service"
[ -L "$BASE/current" ] || { echo "KLAIDA: $BASE/current nėra symlink"; exit 1; }
OLD="$(readlink -f "$BASE/current")"
[ "$OLD" = "$BASE/version/v5.10.7.6" ] || {
    echo "KLAIDA: tikėtasi aktyvios V5.10.7.6 versijos; rasta $OLD"; exit 1;
}
[ -d "$NEW" ] && [ -f "$NEW/VERSION" ] && grep -Fxq "5.10.7.7" "$NEW/VERSION" || {
    echo "KLAIDA: paruoštas V5.10.7.7 katalogas nerastas"; exit 1;
}

WAS_ACTIVE=0
if systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then WAS_ACTIVE=1; fi
SWITCHED=0
INSTALL_OK=0
cleanup() {
    rc=$?
    if [ "$INSTALL_OK" -ne 1 ] && [ "$WAS_ACTIVE" -eq 1 ]; then
        if [ "$SWITCHED" -eq 1 ] && [ "$(readlink -f "$BASE/current" 2>/dev/null || true)" = "$NEW" ]; then
            ln -sfnT "$OLD" "$BASE/current" || true
        fi
        systemctl --user start "$SERVICE" >/dev/null 2>&1 || true
    fi
    return "$rc"
}
trap cleanup EXIT

if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user stop "$SERVICE" || { echo "KLAIDA: serviso sustabdyti nepavyko"; exit 1; }
    for _ in $(seq 1 30); do
        if ! systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then break; fi
        sleep 1
    done
    systemctl --user is-active --quiet "$SERVICE" 2>/dev/null && {
        echo "KLAIDA: servisas nesustojo per 30 s"; exit 1;
    }
fi

for pid in $(pgrep -f '[a]i_paper_trader.py|[d]ashboard.py' || true); do
    [ -r "/proc/$pid/cwd" ] || continue
    cwd="$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)"
    case "$cwd/" in "$BASE/version/"*)
        echo "KLAIDA: liko procesas PID=$pid CWD=$cwd; current nepakeistas"
        exit 1
        ;;
    esac
done

"$NEW/.venv/bin/python" -m py_compile \
    "$NEW/ai_paper_trader.py" "$NEW/dashboard.py" "$NEW/strategy_forward.py" \
    "$NEW/hull_alpha_strategy.py"
bash -n "$NEW/rollback_v51077.sh"
printf '%s\n' "$OLD" > "$NEW/PREVIOUS_VERSION_PATH"
printf '%s\n' "$([ "$WAS_ACTIVE" -eq 1 ] && echo active || echo inactive)" > "$NEW/SERVICE_WAS_ACTIVE"

ln -sfnT "$NEW" "$BASE/current"
SWITCHED=1
if [ "$WAS_ACTIVE" -eq 1 ]; then
    if ! systemctl --user start "$SERVICE"; then
        echo "KLAIDA: V5.10.7.7 serviso paleisti nepavyko; grąžinsiu ankstesnį current"
        exit 1
    fi
    systemctl --user is-active --quiet "$SERVICE" || {
        echo "KLAIDA: servisas po V5.10.7.7 paleidimo neaktyvus"; exit 1;
    }
fi

INSTALL_OK=1
echo "DIEGIMAS OK"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "VERSION=$(cat "$BASE/current/VERSION")"
echo "SERVICE_WAS_ACTIVE=$WAS_ACTIVE"
echo "DB_PATH ir .env nepakeisti. Ankstesnė versija: $OLD"
