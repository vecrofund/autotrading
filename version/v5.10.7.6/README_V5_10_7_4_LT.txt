AUTOTRADING — V5.10.7.4
=======================

Aktyvi versija: version/v5.10.7.4
Versijos failas: VERSION (5.10.7.4)

KAS PASIKEITĖ NUO V5.10.7.3
---------------------------
1. Bybit rinkų klasifikatorius:
   - reikalauja galiojančio `tags` sąrašo;
   - leidžia `symbolType=innovation`, kuris naudojamas daliai kripto rinkų;
   - atmeta TradFi tipus, įskaitant stock, commodity, forex, ETF ir xstocks;
   - atmeta XAUT ir PAXG, nes tai su auksu susieti produktai.

2. `trade_management_replay.py`:
   - sujungia `market_candles` ir pozicijos metu kauptus `trade_ohlc_bars`;
   - neįtraukia 15 min. baro, kuris prasidėjo iki įėjimo;
   - pataisytas PAPER pozicijų valdymas ir MFE/MAE kaupimas, kad taip pat
     ignoruotų žvakes, prasidėjusias iki pozicijos įėjimo;
   - 3 etapų išėjimą atkuria kviesdamas tą pačią perėjimo funkciją kaip PAPER botas;
   - atmeta sandorius, kuriuose nėra LONG/SHORT krypties;
   - dabar teisingai skaičiuoja SHORT sandorių palankų ir nepalankų judesį;
   - priima vieną pilną po įėjimo užsidariusį barą, nes jo pakanka SL/TP patikrai.
   - pataisytas CLI pagalbos tekstas, dėl kurio `argparse` anksčiau užlūždavo.

PREKYBOS IR REPLAY APRIBOJIMAI
-----------------------------
- Leidimas nekeičia įėjimo strategijos slenksčių.
- Jau atidarytų pozicijų ankstesni `peak/trough` ekstremumai automatiškai
  neatkuriami. Prieš įjungiant pataisą juos reikėtų įvertinti atskirai; dabartinė
  DB būsenos analizė aprašyta strategijos peržiūros faile.
- Replay sustoja ties faktinio sandorio uždarymo laiku. Todėl jis nematuoja,
  kiek alternatyvi išėjimo politika būtų uždirbusi laikant poziciją ilgiau už
  faktinį uždarymą. Tikram išėjimo politikų palyginimui reikia atskiro,
  iš anksto apibrėžto simuliacijos laikymo horizonto.
- `market_scan_status.json` per peržiūrą rodė 60 iš 424 rinkų (14,2 %) ir
  neužbaigtą ciklą; tai buvo tarpinis matavimas, ne įrodymas, kad skeneris
  stringa. Naujesnė būsena ir DB apžvalga pateikta `STRATEGY_REVIEW_2026-12-29_LT.md`.
- PAPER rezultatai nėra pelningumo garantija. Atskirti rezultatus pagal
  `entry_build_version`, LONG/SHORT kryptį, išėjimo politiką ir rinkos režimą.

DUOMENŲ BAZĖS KELIAS
--------------------
Peržiūros metu `/home/aurimas/autotrading/.env` nurodė
`DB_PATH=/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`,
nors aktyvus kodas yra V5.10.7.4. Kodas gali veikti su šia baze, bet jos kelias
priklauso ankstesnės versijos katalogui. Ilgalaikiam aiškumui duomenų bazę
verta laikyti stabiliame bendrame kataloge, pvz. `~/autotrading/data/`, ir
perkelti tik atskirai suplanuotu veiksmu: su sustabdytu servisu, patikrinta
atsargine kopija ir patvirtintu nauju `DB_PATH`.

PATIKRA
-------
V5.10.7.4 turi `test_v51074_audit_fixes.py`. Šios peržiūros metu testai
nepaleisti, todėl jų rezultatai čia netvirtinami. Žr.
`VALIDATION_V5_10_7_4.txt`.
