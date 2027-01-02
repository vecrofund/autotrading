# Strategijos duomenų peržiūra — 2026-12-29

## Duomenų langas

Naudota PAPER DB, nurodyta `.env` faile. Sprendimų žurnalas atnaujintas iki
2026-12-29 00:24:15 Lietuvos laiku (22:24:15 UTC); skenerio būsena — iki
00:23:59 LT. Paskutinis uždarytas sandoris — 2026-12-28 23:45:43 LT.
Vakaro langą skaičiavau nuo
2026-12-28 18:00 Lietuvos laiku (16:00 UTC).

## Faktiniai V5.10.7.4 sandoriai

- Iš viso uždaryta 19 V5.10.7.4 sandorių: 10 laimėjimų, 9 nuostoliai,
  grynasis PnL −2,83 USDT, win rate 52,6 %.
- LONG: 7 sandoriai, 4 laimėjimai, 3 nuostoliai, PnL +1,56 USDT.
- SHORT: 12 sandorių, 6 laimėjimai, 6 nuostoliai, PnL −4,39 USDT.
- Nuo 18:00 iki DB paskutinio išėjimo užsidarė 10 V5.10.7.4 SHORT sandorių:
  4 laimėjimai, 6 nuostoliai, PnL −4,41 USDT. Penki pradinio stopo uždarymai
  sudarė −6,50 USDT; trailing uždarymai grąžino +2,09 USDT.
- Šio vakaro 10 uždarytų sandorių vidutinė confidence reikšmė buvo 0,893, o
  vidutinis quality score — 89,1. Tai rodo, kad šie balai nėra win probability.
  Imtis per maža jiems kalibruoti.

Vakaro nuostolis aiškiai sutelktas SHORT pusėje. Iki vakaro V5.10.7.4 LONG
rezultatas buvo teigiamas, o po 18:00 visi nauji uždarymai buvo SHORT. Tai gali
būti rinkos režimo pokytis arba SHORT įėjimų / stopo elgsenos problema; 10
sandorių neleidžia atskirti šių paaiškinimų.

## Atidaryta rizika ir skeneris

- DB momentinėje kopijoje buvo 14 atvirų pozicijų: visos SHORT, iš jų 11
  atidarytos su V5.10.7.4, 3 — su V5.10.7.3.
- Pagal esamus stopus apskaičiuota apie 16,07 USDT galima nuostolio suma iki
  stopų. Skaičius neapima gap, komisinių ir vykdymo nuokrypio.
- Skenavimas buvo 69 cikle: 420/424 rinkų (99,1 %), ciklas dar nebaigtas.
  Ankstesnis ciklas užsibaigė 00:12:31 LT, dabartinis prasidėjo 00:13:31 LT.
  Per 10 min. pasiekta 99,1 %, tad šis momentinis rodmuo nerodo akivaizdaus
  strigimo.
- Nuo vakaro pradžios MTF žurnale buvo 51 `gate_passed=1` ir 1 179 atmesti
  įrašai, plius 6 be gate reikšmės. Tai pakartotiniai timeframe / skenavimo
  įrašai, ne 1 236 nepriklausomi signalai. Dažnos blokavimo priežastys:
  LENS 2/5 su WAIT, per mažas tūris, žemas 1h RSI SHORT signalui ir artumas
  palaikymui. Vien šis skaičius nepateisina filtrų silpninimo.

## Replay rezultatai ir jų ribos

Vykdytas istorinis replay su 15 min. OHLC. Iš 290 uždarytų sandorių replay
galėjo įvertinti 180; likusiems trūko tinkamų laukų arba pilnų po įėjimo barų.
V5.10.7.4 atveju replayable buvo 16 iš 19 sandorių.

Tų 16 V5.10.7.4 sandorių replay palyginime fiksuotas 1.5R tikslas davė
−1,69 USDT, o trijų etapų politika −4,60 USDT. Tai tyrimo užuomina, ne pagrindas
keisti exit politiką: faktinė senesnio kodo elgsena naudojo dalį įėjimo žvakių,
o replay jas šalino. Vakaro lange vienas iš 10 sandorių buvo uždarytas per
8 minutes ir neturėjo pilno po įėjimo 15 min. baro, todėl 15m replay jo negalėjo
atkurti. Be to, replay sustoja ties faktinio uždarymo laiku ir nevertina
alternatyvos, kuri laikytų poziciją ilgiau.

## Rastas ir pataisytas kodo defektas

`BLESSUSDT` ir `HOMEUSDT` įėjimai buvo 09:39 UTC. 09:45 UTC sprendimų įrašai
rodo stopo perkėlimą remiantis žvake, prasidėjusia 09:30 UTC — prieš pozicijos
įėjimą. Tai galėjo panaudoti kainos judesį, kurio pozicija dar nepatyrė.
Pataisytas PAPER exit valdymas ir MFE/MAE kaupimas: jie atmeta žvakes, kurių
open time yra ankstesnis už `entry_ts`. Pataisytas kodas dar neįkeltas į
veikiantį procesą; jam reikės PAPER boto restartavimo.

Dešimties iš 14 dabar atvirų pozicijų pirmas 3 etapų atnaujinimas taip pat buvo
paremtas žvake, prasidėjusia iki įėjimo. Atkūrus stopo būseną iš pilnų po
įėjimo žvakių, visų 14 dabartinis stopas ir BE/trailing žymos sutapo su DB.
Tačiau BILLUSDT ir MIRAUSDT išsaugojo trumpą poziciją palankius low ekstremumus
iš įėjimo žvakių: atitinkamai 0,57 % ir 0,06 % žemiau įėjimo kainos. Tai gali
šiek tiek paankstinti būsimo breakeven suveikimą. Jų DB būsena automatiškai
neperrašyta; jokie DB įrašai šio audito metu nekeisti.

## Rekomendacija

Kol kas nekeisti bendrų LENS, RSI, ADX ar stopo slenksčių. Pirma paleisti
PAPER botą su pataisytu įėjimo žvakės filtru ir surinkti naują imtį atskirai
LONG bei SHORT pusėms. Tada vertinti pradinio stopo dažnį, vidutinį laimėjimą
ir nuostolį, o ne vien win rate. Prieš galutinį exit politikos palyginimą
reikia suderinti replay su faktine live logika ir aiškiai nustatyti laikymo
horizontą. Dažnai bandant daug parametrų su ta pačia imtimi išauga backtest
overfitting rizika ([Bailey et al., *The Probability of Backtest Overfitting*](https://escholarship.org/uc/item/4w1110bb)).

Testų paketas šios peržiūros metu nepaleistas. PAPER režimas; tai nėra pelno
prognozė ar live prekybos rekomendacija.
