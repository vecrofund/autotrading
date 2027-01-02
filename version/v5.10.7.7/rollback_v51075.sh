#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
NEW="$BASE/version/v5.10.7.5"
[ -d "$NEW" ] || { echo "KLAIDA: nerastas $NEW"; exit 1; }
[ -f "$NEW/PREVIOUS_VERSION_PATH" ] || { echo "KLAIDA: nėra PREVIOUS_VERSION_PATH"; exit 1; }
OLD="$(cat "$NEW/PREVIOUS_VERSION_PATH")"
case "$OLD" in "$BASE"/version/*) ;; *) echo "KLAIDA: ankstesnės versijos kelias už $BASE/version ribų"; exit 1 ;; esac
[ -d "$OLD" ] || { echo "KLAIDA: ankstesnis katalogas nerastas: $OLD"; exit 1; }
[ -L "$BASE/current" ] || { echo "KLAIDA: current nėra symlink"; exit 1; }
[ "$(readlink -f "$BASE/current" 2>/dev/null || true)" = "$NEW" ] || {
    echo "KLAIDA: current dabar nėra v5.10.7.5"; exit 1;
}
[ -f "$NEW/VERSION" ] && grep -Fxq "5.10.7.5" "$NEW/VERSION" || {
    echo "KLAIDA: naujos versijos VERSION neatitinka"; exit 1;
}

WAS_ACTIVE=0
if systemctl --user is-active --quiet autotrading.service 2>/dev/null; then WAS_ACTIVE=1; fi
if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user stop autotrading.service
    STOPPED=0
    for _ in $(seq 1 30); do
        if ! systemctl --user is-active --quiet autotrading.service 2>/dev/null; then STOPPED=1; break; fi
        sleep 1
    done
    [ "$STOPPED" -eq 1 ] || { echo "KLAIDA: servisas nesustojo; current nepakeistas"; exit 1; }
fi

for pid in $(pgrep -f '[a]i_paper_trader.py|[d]ashboard.py' || true); do
    [ -r "/proc/$pid/cwd" ] || continue
    cwd="$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)"
    case "$cwd/" in "$BASE/version/"*) echo "KLAIDA: liko procesas PID=$pid CWD=$cwd; current nepakeistas"; exit 1 ;; esac
done

ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user start autotrading.service
    systemctl --user is-active --quiet autotrading.service || {
        echo "KLAIDA: ankstesnė versija nepasileido; patikrink systemd žurnalą"; exit 1;
    }
fi
echo "ROLLBACK OK: $OLD"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "V5.10.7.5 katalogas paliktas diagnostikai; niekas neištrinta."
