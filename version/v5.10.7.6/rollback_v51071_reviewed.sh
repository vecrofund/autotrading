#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.1"
[ -d "$NEW" ] || { echo "KLAIDA: nerastas $NEW"; exit 1; }
[ -f "$NEW/PREVIOUS_VERSION_PATH" ] || { echo "KLAIDA: nėra PREVIOUS_VERSION_PATH"; exit 1; }
OLD="$(cat "$NEW/PREVIOUS_VERSION_PATH")"
case "$OLD" in
    "$BASE"/version/*) ;;
    *) echo "KLAIDA: ankstesnės versijos kelias už $BASE/version ribų"; exit 1 ;;
esac
[ -d "$OLD" ] || { echo "KLAIDA: ankstesnis katalogas nerastas: $OLD"; exit 1; }
[ -L "$BASE/current" ] || { echo "KLAIDA: current nėra symlink"; exit 1; }
CUR="$(readlink -f "$BASE/current" 2>/dev/null || true)"
[ "$CUR" = "$NEW" ] || { echo "KLAIDA: current dabar nėra v5.10.7.1 ($CUR)"; exit 1; }

WAS_ACTIVE="$(cat "$NEW/SERVICE_WAS_ACTIVE" 2>/dev/null || echo 0)"
systemctl --user stop autotrading.service >/dev/null 2>&1 || true
STOPPED=0
for _ in $(seq 1 30); do
    if ! systemctl --user is-active --quiet autotrading.service; then STOPPED=1; break; fi
    sleep 1
done
[ "$STOPPED" -eq 1 ] || { echo "KLAIDA: servisas nesustojo; symlink nepakeistas"; exit 1; }

for pid in $(pgrep -f '[a]i_paper_trader.py|[d]ashboard.py' || true); do
    [ -r "/proc/$pid/cwd" ] || continue
    cwd="$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)"
    case "$cwd/" in
        "$BASE/version/"*) echo "KLAIDA: liko procesas PID=$pid CWD=$cwd; symlink nepakeistas"; exit 1 ;;
    esac
done

ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" = "1" ]; then
    systemctl --user restart autotrading.service
    systemctl --user is-active --quiet autotrading.service || {
        echo "KLAIDA: ankstesnė versija nepasileido; patikrink systemd žurnalą"; exit 1;
    }
fi
echo "OK: grąžinta ankstesnė versija: $OLD"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "V5.10.7.1 katalogas paliktas diagnostikai; niekas neištrinta."
