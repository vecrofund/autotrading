#!/usr/bin/env bash
set -Eeuo pipefail

BASE="${AUTOTRADING_BASE:-$HOME/autotrading}"
ZIP="${1:-}"
PAYLOAD="V5_10_7_5_ENTRY_GUARD_PATCH"
SERVICE="autotrading.service"
NEW="$BASE/version/v5.10.7.5"

[ -n "$ZIP" ] || { echo "Naudojimas: bash install_v51075.sh /kelias/iki/patch.zip"; exit 2; }
[ -f "$ZIP" ] || { echo "KLAIDA: ZIP nerastas: $ZIP"; exit 1; }
unzip -tq "$ZIP" >/dev/null || { echo "KLAIDA: ZIP CRC patikra nepraėjo"; exit 1; }
for entry in "$PAYLOAD/ai_paper_trader.py" "$PAYLOAD/VERSION" \
             "$PAYLOAD/README.txt" "$PAYLOAD/INSTALLATION_V5_10_7_5_LT.txt" \
             "$PAYLOAD/README_V5_10_7_5_LT.txt" "$PAYLOAD/VALIDATION_V5_10_7_5.txt" \
             "$PAYLOAD/rollback_v51075.sh"; do
    unzip -Z1 "$ZIP" | grep -Fxq "$entry" || { echo "KLAIDA: ZIP trūksta $entry"; exit 1; }
done
[ "$(unzip -p "$ZIP" "$PAYLOAD/VERSION" | tr -d '\r\n')" = "5.10.7.5" ] || {
    echo "KLAIDA: ZIP VERSION nėra 5.10.7.5"; exit 1;
}

[ -L "$BASE/current" ] || { echo "KLAIDA: $BASE/current nėra symlink"; exit 1; }
OLD="$(readlink -f "$BASE/current")"
case "$OLD" in "$BASE"/version/*) ;; *) echo "KLAIDA: current nukreipia už $BASE/version ribų"; exit 1 ;; esac
[ -f "$OLD/VERSION" ] && grep -Fxq "5.10.7.4" "$OLD/VERSION" || {
    echo "KLAIDA: tikėtasi aktyvios V5.10.7.4 versijos; rasta $(cat "$OLD/VERSION" 2>/dev/null || echo 'nėra VERSION')"; exit 1;
}
PREBUILT=0
if [ -e "$NEW" ]; then
    if [ -d "$NEW" ] && [ ! -L "$NEW" ] \
       && [ -f "$NEW/VERSION" ] && grep -Fxq "5.10.7.5" "$NEW/VERSION" \
       && cmp -s "$NEW/ai_paper_trader.py" <(unzip -p "$ZIP" "$PAYLOAD/ai_paper_trader.py"); then
        PREBUILT=1
    else
        echo "KLAIDA: $NEW jau egzistuoja, bet neatitinka V5.10.7.5 paketo; nieko neperrašiau"
        exit 1
    fi
fi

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
    STOPPED=0
    for _ in $(seq 1 30); do
        if ! systemctl --user is-active --quiet "$SERVICE" 2>/dev/null; then STOPPED=1; break; fi
        sleep 1
    done
    [ "$STOPPED" -eq 1 ] || { echo "KLAIDA: servisas nesustojo per 30 s"; exit 1; }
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

if [ "$PREBUILT" -eq 0 ]; then
    mkdir -p "$NEW"
    cp -a "$OLD/." "$NEW/"
    unzip -p "$ZIP" "$PAYLOAD/ai_paper_trader.py" > "$NEW/ai_paper_trader.py.new"
    chmod --reference="$NEW/ai_paper_trader.py" "$NEW/ai_paper_trader.py.new"
    mv "$NEW/ai_paper_trader.py.new" "$NEW/ai_paper_trader.py"
    unzip -p "$ZIP" "$PAYLOAD/VERSION" > "$NEW/VERSION"
    unzip -p "$ZIP" "$PAYLOAD/README.txt" > "$NEW/README.txt"
    unzip -p "$ZIP" "$PAYLOAD/INSTALLATION_V5_10_7_5_LT.txt" > "$NEW/INSTALLATION_V5_10_7_5_LT.txt"
    unzip -p "$ZIP" "$PAYLOAD/README_V5_10_7_5_LT.txt" > "$NEW/README_V5_10_7_5_LT.txt"
    unzip -p "$ZIP" "$PAYLOAD/VALIDATION_V5_10_7_5.txt" > "$NEW/VALIDATION_V5_10_7_5.txt"
    unzip -p "$ZIP" "$PAYLOAD/rollback_v51075.sh" > "$NEW/rollback_v51075.sh"
    chmod 0755 "$NEW/rollback_v51075.sh"
else
    echo "Naudoju jau paruoštą, paketo kodą atitinkantį V5.10.7.5 katalogą."
fi
printf '%s\n' "$OLD" > "$NEW/PREVIOUS_VERSION_PATH"
printf '%s\n' "$([ "$WAS_ACTIVE" -eq 1 ] && echo active || echo inactive)" > "$NEW/SERVICE_WAS_ACTIVE"

ln -sfnT "$NEW" "$BASE/current"
SWITCHED=1
if [ "$WAS_ACTIVE" -eq 1 ]; then
    if ! systemctl --user start "$SERVICE"; then
        echo "KLAIDA: V5.10.7.5 serviso paleisti nepavyko; grąžinsiu ankstesnį current"
        exit 1
    fi
    systemctl --user is-active --quiet "$SERVICE" || {
        echo "KLAIDA: servisas po naujos versijos paleidimo neaktyvus"
        exit 1
    }
fi

INSTALL_OK=1
echo "DIEGIMAS OK"
echo "CURRENT=$(readlink -f "$BASE/current")"
echo "VERSION=$(cat "$BASE/current/VERSION")"
echo "SERVICE_WAS_ACTIVE=$WAS_ACTIVE"
echo "DB_PATH ir .env nepakeisti. Ankstesnė versija: $OLD"
