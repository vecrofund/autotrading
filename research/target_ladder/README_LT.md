# TP/SL laiptų tyrimas

`target_ladder.py` skaito tik `research/market_archive.sqlite3`, atkuria dabartinio LOCAL variklio kandidatus ir tikrina dvi fiksuotas tendencijos taisykles. Ataskaita rašoma į `reports/latest.md` ir `reports/latest.json`.

## Paleidimas

```bash
cd "$HOME/autotrading"
current/.venv/bin/python research/target_ladder/target_ladder.py
```

```bash
current/.venv/bin/python -m unittest discover -s research/target_ladder -v
```

## Rezultatų skaitymas

- TP ir SL yra **neto ROI nuo 10x maržos** po abiejų pusių 0.055% taker mokesčio ir 0.02% praslydimo.
- Signalas susidaro užsidarius 15m žvakei; įėjimas modeliuojamas kitos žvakės atidarymo kaina.
- Vienu metu paliestam TP ir SL tame pačiame 15m bare skaičiuojamas SL. Tos pačios monetos signalai apriboti 48 h intervalu, kad aštuoni SL/TP deriniai lygintų vienodus įvykius.
- OOS yra chronologiškai paskutiniai 30% duomenų. Taisyklės nebuvo derinamos pagal OOS.
- Tai signalų lygmens tyrimas, ne portfelio simuliacija: nėra gyvo boto pozicijų limito, istorinio Mark Price, funding duomenų, order book ar 5m žvakių.

## 2026-12-29 tyrimo išvada

Per 825 simbolius ir maždaug 28 dienų archyvo langą dabartinio LOCAL variklio kandidatai su −50% SL ir +80% TP pasiekė TP 971/4,959 atvejų (19.58%), tačiau OOS — 142/1,078 (13.17%); OOS vidutinis neto ROI buvo −5.348%, PF 0.7461. Keliant TP iki +200%, TP pasiekė 305/4,959 (6.15%), o OOS 31/1,078 (2.88%); OOS PF 0.7183.

Dabartinio trijų etapų trailing replay’e kandidatų realizuotas ROI bent +20% buvo 491/4,959 (9.90%), OOS 89/1,078 (8.26%). Tačiau vidutinis neto ROI buvo −1.054% visame lange ir −1.706% OOS, PF atitinkamai 0.8513 ir 0.7578. Tai nėra faktinių, pilną gyvą LENS/EMA200/portfelio filtrą praėjusių sandorių rezultatas.

Pullback ir Donchian taisyklės OOS neparodė pranašumo. Šių matavimų pagrindu nė vienos naujos taisyklės nereikia perkelti į veikiantį PAPER botą.
