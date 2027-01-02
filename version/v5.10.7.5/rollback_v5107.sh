#!/usr/bin/env bash
set -Eeuo pipefail
BASE="$HOME/autotrading"
OLD="$BASE/version/v5.10.6-mtf2-exit3-entry21"
NEW="$BASE/version/v5.10.7"
CUR="$(readlink -f "$BASE/current" 2>/dev/null || true)"
[ "$CUR" = "$NEW" ] || { echo "KLAIDA: current nėra v5.10.7 ($CUR)"; exit 1; }
[ -d "$OLD" ] && grep -Fxq "5.10.6-mtf2-exit3-entry21" "$OLD/VERSION" || { echo "KLAIDA: ankstesnė versija nerasta"; exit 1; }
WAS_ACTIVE=0
if systemctl --user is-active --quiet autotrading.service; then WAS_ACTIVE=1; systemctl --user stop autotrading.service; fi
for _ in $(seq 1 25); do
    if ! systemctl --user is-active --quiet autotrading.service; then break; fi
    sleep 1
done
if systemctl --user is-active --quiet autotrading.service; then
    echo "KLAIDA: servisas nesustojo; current paliktas v5.10.7"
    exit 1
fi
if pgrep -af '[a]i_paper_trader.py|[d]ashboard.py' >/dev/null 2>&1; then
    pgrep -af '[a]i_paper_trader.py|[d]ashboard.py' || true
    echo "KLAIDA: liko atskiras bot/dashboard procesas; current nepakeistas"
    exit 1
fi
ln -sfnT "$OLD" "$BASE/current"
if [ "$WAS_ACTIVE" -eq 1 ]; then
    systemctl --user restart autotrading.service
fi
echo "ROLLBACK OK: $(readlink -f "$BASE/current")"
echo "v5.10.7 katalogas paliktas su DB kopija; niekas neištrinta."
