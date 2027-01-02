# Elite Supervisor

Tai atskiras, tik skaitantis boto prižiūrėtojas. Dabartinis terminuotas grafikas vykdo patikrą kas 5 min. nuo 2026-12-29 02:00 iki 11:55 (Vilniaus laiku), todėl po 12:00 šiandien jis nebesuveikia. Jis tikrina aktyvią versiją, PAPER DB, atvirų pozicijų Mark Price, stopų atstumą, naujausią 15m snapshotą, MTF sprendimų šviežumą, resursų monitorių, rinkos skenerį bei nepriklausomus Forward PAPER rezultatus. Naujausia suvestinė rašoma į `supervisor/reports/latest.md` ir `latest.json`, o penkių minučių pozicijų istorija kaupiama `supervisor/reports/position_watch_history.jsonl`.

Prižiūrėtojas neimportuoja prekybos boto, nesiunčia tinklo užklausų, neliečia DB rašymo režimu, neatidaro sandorių ir nekeičia aktyvios versijos. Jis rodo matuotus rezultatus ir neatitikimus; ataskaitos automatiškai neuždaro pozicijų ir nekeičia jų TP/SL. 5 min. patikra seka Mark Price, o žvakių signalų rodikliai remiasi turimais uždarytais intervalais. Šioje DB nėra 5 min. OHLC žvakių.

Vienkartinis paleidimas:

```bash
cd "$HOME/autotrading"
python3 supervisor/elite_supervisor.py --once
cat supervisor/reports/latest.md
```

Laikmačio įdiegimas dabartiniam Linux vartotojui:

```bash
cd "$HOME/autotrading"
bash supervisor/install_user_timer.sh
```

Terminuotas laikmatis veikia atskirai nuo `autotrading.service`. Dabartinis tvarkaraštis baigiasi 11:55 Vilniaus laiku. Išjungimas:

```bash
cd "$HOME/autotrading"
bash supervisor/remove_user_timer.sh
```

Šiame user systemd aplinkos diegime palikta `NoNewPrivileges=yes`, bet išjungtos namespace ir `ProtectSystem`/`ProtectHome`/kernel sandbox parinktys: hostas negalėjo jų pritaikyti rootless user service procesui (`218/CAPABILITIES`). Prižiūrėtojo kodas SQLite jungiasi `mode=ro` + `query_only`, nesiunčia tinklo užklausų, o ataskaitas rašo tik į `supervisor/reports`; OS lygmens rašymo ribos šiuo systemd vienetu neužtikrinamos.

Patikros:

```bash
python3 -m unittest discover -s supervisor/tests -v
```
