PAPER ENTRY INTELLIGENCE — V5.10.7.3
======================================

Šis leidimas parengtas pagal naudotojo įkeltą v5.10.7.2(2).zip.
Jis skirtas pataisyti Bybit rinkų filtro neatitikimą tarp PAPER boto ir
Dashboard. Prekybos strategijos slenksčiai šiame leidime NEKEIČIAMI.

KODĖL REIKĖJO TAISYTI
---------------------
V5.10.7.2 Dashboard `refresh_assets()` siuntė
    /v5/market/instruments-info?category=linear&settleCoin=USDT&limit=1000

Bybit dokumentacijoje `settleCoin` yra atsakymo laukas, o ne šio endpointo
užklausos parametras. Užklausoje naudojami `category`, `symbol`, `symbolType`,
`status`, `baseCoin`, `limit`, `cursor`. `settleCoin` tikrinamas iš gauto
instrumento objekto kartu su `quoteCoin`.

Be to, Dashboard turėjo statinį `NON_CRYPTO_BASES` tickerių blokavimo sąrašą.
Tai nėra patikimas turto klasifikatorius: kai kurių teisėtų kripto simbolių
tickeriai gali sutapti su akcijų tickeriais (pvz., T ar MA). Bybit pateikia
instrumento `symbolType`, `marketRegion` ir `underlyingTicker` metaduomenis,
pagal kuriuos galima atskirti TradFi perpetual'us.

KAS PAKEISTA V5.10.7.3
---------------------
1. Pridėtas bendras `bybit_instrument_filter.py`:
   - vienas fail-closed Bybit crypto/TradFi klasifikatorius Dashboard ir botui;
   - leidžiami tik `Trading`, USDT kotiruojami, USDT atsiskaitomi
     `LinearPerpetual` instrumentai;
   - TradFi / non-empty region / underlying metadata atmetami;
   - `ST` special-treatment žyma atmetama naujiems įėjimams;
   - trūkstami / null klasifikavimo laukai atmetami;
   - tikrinamas symbol/baseCoin atitikimas;
   - instrumentų sąrašas puslapiuojamas su cursor apsauga; dalinis sąrašas
     nepakeičia paskutinio gero Dashboard cache.

2. `ai_paper_trader.py`:
   - esamas klasifikatorius dabar deleguoja į bendrą helper modulį;
   - prekybos strategijos, LENS/WAIT sprendimai, dydžio pakopos,
     3-stage BE/Trailing ir portfelio rizikos taisyklės nepakeistos.

3. `dashboard.py`:
   - pašalintas `settleCoin` request parametras;
   - pašalintas statiškas `NON_CRYPTO_BASES` tickerių denylist;
   - Dashboard asset picker naudoja tą patį fail-closed filtrą kaip PAPER botas;
   - cache pakeičiamas tik sėkmingai gavus visą paginuotą sąrašą;
   - ticker cache validuoja teigiamas baigtines Last/Mark kainas;
   - ticker cache atnaujinamas atominiu būdu;
   - visi galiojantys `linear` tickeriai (įskaitant istorinių ne kripto pozicijų
     simbolius) išlieka kainų cache valdymui / uždarymui.

4. Versijos rodymas:
   - `VERSION` = 5.10.7.3;
   - Dashboard `/api/build-info` turi rodyti build_version `V5.10.7.3`,
     version_directory `v5.10.7.3`, version_file `5.10.7.3`.

KAS NEKEIČIAMA
--------------
- PAPER DB schema ir įrašai.
- Starting capital, margin %, leverage ir pozicijų limitai.
- LENS / Entry Gate / LOCAL ENTRY ANALYSIS V2.2 sprendimų ribos.
- LONG / SHORT įėjimų filtrai.
- Trijų etapų Stop Loss: pradinis SL, breakeven, trailing.
- MTF timeframe duomenų rinkimas ir skenavimo grafikas.
- Nėra live pavedimų; režimas lieka PAPER.

ATIDARYTOS ISTORINĖS POZICIJOS
------------------------------
Naujų įėjimų filtras riboja tik naujas pozicijas ir Dashboard naujų rinkų sąrašą.
Bot'o ticker cache sąmoningai lieka `category=linear` be crypto filtro, kad
senesnių pozicijų, įskaitant anksčiau atidarytus non-crypto perpetual'us,
Last/Mark kainos toliau būtų gaunamos ir pozicijas būtų galima uždaryti.
Dashboard chart/market picker sąrašas lieka crypto-only.

DUOMENŲ BAZĖS AUDITO PASTABOS (UPLOADED ZIP SNAPSHOT)
----------------------------------------------------
- SQLite PRAGMA integrity_check: `ok`.
- `market_mtf_candles`: 564,776 eilučių.
- `market_mtf_decision_snapshots`: 9,696 eilučių.
- Bot build `5.10.7.1` snapshot'ai: 108 eilučių / 36 simbolių / 3 timeframe kiekvienam;
  nė vienas iš tų 36 kandidatų tame užfiksuotame cikle nebuvo patvirtintas.
- Pagrindinės priežastys: LENS <2/5, WAIT su 2/5 ir kokybės balu 67,
  per vėlyvi SHORT signalai su giliai oversold RSI, arba kaina per arti support.
- `market_scan_status.json` ZIP sukūrimo momentu rodė 40/347 simbolių (11.5%),
  pirmą neužbaigtą ciklą, 3/8 atvirų pozicijų. Tai vieno momento snapshot,
  neįrodo, kad skenavimas dabar stringa.
- 253 uždaryti sandoriai iš skirtingų build'ų kartu: -2.2035 USDT,
  113 laimėjimų / 140 nuostolių (44.7% win rate). Šis bendras rezultatas
  nėra V5.10.7.2 rezultatas — jame sumaišyti seni build'ai ir exit policy.

REKOMENDACIJOS
--------------
1. Nemažinti LENS / SHORT RSI / ADX filtrų vien dėl to, kad viename snapshot'e
   nėra patvirtintų sandorių. Pirma reikia išmatuoti, ką kaina padarė po
   1h / 4h / 8h / 24h visiems patvirtintiems ir atmestiems kandidatams.
2. Patikrinti, kad pilnas ALL scan ciklas reguliariai užbaigiamas ir išmatuoti
   cycle duration. Vienas 40/347 snapshot'as nėra pakankamas pagrindas keisti
   worker'ius ar API request pacing.
3. Confidence nelaikyti win probability. Kalibruoti jį pagal out-of-sample
   rezultatus ir vidutinį P/L po mokesčių.
4. Atskirti rezultatus pagal `entry_build_version`, `exit_policy`, LONG/SHORT
   ir market regime; mišrus 253 sandorių P/L neleidžia teisingai lyginti
   konkrečios versijos.
5. Kito etapo istorinis bandymas turi įtraukti ir atmestus signalus, kad
   atskirtume per griežtą filtrą nuo kokybiškai išvengto nuostolio.

DIEGIMAS
--------
1. Atsisiųsk `PAPER_ENTRY_INTELLIGENCE_V5073.zip` į `~/Downloads`.
2. Paleisk vieną terminalo eilutę, kurią pateikiu pokalbyje.
3. Diegiklis:
   - priima tik aktyvią v5.10.7.2 bazę;
   - sustabdo service tik jei jis veikė;
   - `cp -a` būdu nukopijuoja visą katalogą į v5.10.7.3 (išsaugoma DB, .venv,
     .env, dashboard nustatymai, logai ir kiti failai);
   - perrašo tik du runtime Python modulius, bendrą filtrą, VERSION ir QA failus;
   - paleidžia compile, bot self-test, 67 regresinius testus, Dashboard
     Flask route testus ir DB integrity_check;
   - perjungia `current`, paleidžia servisą ir tikrina PID/CWD bei /api/build-info;
   - nesėkmės atveju grąžina seną `current`, tik jei serviso sustabdymas
     patvirtintas. Jei sustabdymo patvirtinti nepavyksta, symlink neliečia.

Rankinis rollback
-----------------
    bash "$HOME/autotrading/version/v5.10.7.3/rollback_v51073.sh"

RIBOJIMAI
---------
- Gyvas Bybit API iš šios aplinkos nekviestas; API request parametrai ir
  response fields patikrinti pagal oficialią dokumentaciją, o elgsena
  regresiniuose testuose patikrinta mock atsakymais.
- Nėra nepriklausomo išorinio AI modelio paleidimo; peržiūrėta kritiškai,
  o sprendimų alternatyvos patikrintos testais.
- V5.10.7.3 yra API / rinkų filtro ir dashboard duomenų patikimumo pataisa,
  o ne pelningumo strategijos pakeitimas ar pelningumo garantija.
