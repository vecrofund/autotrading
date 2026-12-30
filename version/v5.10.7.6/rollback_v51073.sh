#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.3"
[ -d "$NEW" ] || { echo "KLAIDA: nerastas $NEW"; exit 1; }
[ -f "$NEW/PREVIOUS_VERSION_PATH" ] || { echo "KLAIDA: nėra PREVIOUS_VERSION_PATH"; exit 1; }
OLD="$(cat "$NEW/PREVIOUS_VERSION_PATH")"
case "$OLD" in "$BASE"/version/*) ;; *) echo "KLAIDA: ankstesnės versijos kelias už $BASE/version ribų"; exit 1 ;; esac
[ -d "$OLD" ] || { echo "KLAIDA: ankstesnis katalogas nerastas: $OLD"; exit 1; }
[ -L "$BASE/current" ] || { echo "KLAIDA: current nėra symlink"; exit 1; }
[ "$(readlink -f "$BASE/current" 2>/dev/null || true)" = "$NEW" ] || {
    echo "KLAIDA: current dabar nėra v5.10.7.3"; exit 1;
}
[ -f "$OLD/VERSION" ] && grep -Fxq "5.10.7.2" "$OLD/VERSION" || {
    echo "KLAIDA: ankstesnės versijos VERSION neatitinka"; exit 1;
}

# Preserve the service's state at rollback time (not only at install time).
WAS_ACTIVE=0
if systemctl --user is-active --quiet autotrading.service; then WAS_ACTIVE=1; fi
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
    case "$cwd/" in "$BASE/version/"*) echo "KLAIDA: liko procesas PID=$pid CWD=$cwd; symlink nepakeistas"; exit 1 ;; esac
done

ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user restart autotrading.service
    systemctl --user is-active --quiet autotrading.service || {
        echo "KLAIDA: ankstesnė versija nepasileido; patikrink systemd žurnalą"; exit 1;
    }
fi
echo "ROLLBACK OK: $OLD"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "v5.10.7.3 katalogas paliktas diagnostikai; niekas neištrinta."
