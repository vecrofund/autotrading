# Strategijos signalų įrodymų suvestinė

**Momentinė nuotrauka:** 2026-12-29 01:49 EET. Ataskaita skirta įvertinti signalų kokybę ir pelningumo įrodymus, ne prognozuoti būsimą grąžą.

## Tiesus atsakymas

Vien tai, kad botas teisingai nuskaito žvakes, pelningumo negarantuoja. Žvakių tikslumas yra būtinas, o pelningumą lemia signalų pranašumas po komisinių, praslydimo, finansavimo ir rinkos režimų kaitos.

Šiuo metu boto analizės **negalima laikyti įrodytai pelninga**. Naujausios versijos V5.10.7.5/V5.10.7.6 neturi uždarytų įėjimų imties. Ankstesnės, panašios taisyklės turi neigiamus rezultatus; atskirų LENS rezultatai nevienodi.

## Užsidariusių sandorių duomenys

### Gamybinio PAPER boto įrašai

V5.10.7.4 įėjimų versijai užfiksuota 23 uždaryti sandoriai:

- uždarytų sandorių P/L: **−8.2581 USDT**;
- laimėtų: **47.8 %**;
- profit factor: **0.441** (laimėjimų suma / pralaimėjimų suma).

Tai yra ankstesnė versija, ne po V5.10.7.5 įdiegti nauji SHORT filtrai. Atviri sandoriai į šį P/L neįtraukti.

### Lygiagretus forward-paper stebėjimas

`CURRENT_GATE` sandoriai sukuriami per tą metu veikusią `entry_gate` funkciją. Taisyklės per stebėjimo laiką keitėsi, todėl tai nėra vienos užšaldytos V5.10.7.6 taisyklės testas.

- laikotarpis: 2026-12-22–2026-12-28;
- uždaryti: **65**, atviri: **2**;
- laimėti: **32.3 %**;
- uždarytų sandorių P/L: **−12.316 USDT**;
- profit factor: **0.752**.

`LENS_*` modeliai turi atskirus virtualius portfelius. Tai nėra jungtinio boto įėjimo taisyklės P/L:

| Atskirai paleistas filtras | Uždaryti | Laimėti | Net P/L, USDT | Profit factor |
|---|---:|---:|---:|---:|
| EMA20 Pullback | 77 | 39.0 % | +10.835 | 1.211 |
| Breakout Confirmation | 63 | 41.3 % | −0.555 | 0.990 |
| Anti-Exhaustion | 64 | 25.0 % | −23.662 | 0.497 |
| Momentum + Volume | 50 | 22.0 % | −32.666 | 0.308 |

Breakout rezultatas labai priklauso nuo krypties: SHORT turi +20.511 USDT ir PF 3.039 per 25 sandorius, o LONG −21.067 USDT ir PF 0.516 per 38. Tai rodo, kad vienodos taisyklės LONG ir SHORT krypčiai nėra pagrįstos vienodu rezultatu.

Šie modeliai veikė su 250 USDT virtualia pradine equity, 3 % margin, 10x svertu, daugiausia 3 vienu metu atviromis pozicijomis, 1.8 ATR stopu ir 48 val. maksimaliu laikymu. Konfigūruoti 0.055 % mokestis kiekvienai pusei ir 0.02 % praslydimas įtraukiami į simuliuotą P/L. Funding mokestis neįtrauktas. Skirtingų modelių portfelio limitai reiškia, kad jų sandorių rinkiniai nėra porinis, kontroliuotas palyginimas.

## Ką jau parodė naujas žvakių pataisymas

DB istorijoje radau 5 `status=OK` MTF momentinius vaizdus iš 14 526, kurių indikatoriai buvo senesni už naujausią sprendimo metu prieinamą užsidariusią žvakę. Didžiausias neatitikimas siekė 8 val. 15 min. Visi penki pagrindinio boto įėjimo vartai buvo užblokuoti.

Po V5.10.7.6 paleidimo įrašytas vienas ORDERUSDT sprendimo paketas, sudarytas iš trijų eilučių (1d, 1h ir 4h). Visos eilutės turi naują indikatorių versiją, statusą `OK`, naujausias tinkamas source žvakes ir `gate_passed=0`. Tarp jų ir raw istorijos neradau timestamp neatitikimo. V5.10.7.5 ir V5.10.7.6 po įdiegimo kol kas neįrašė uždarytų gamybinių sandorių, todėl jų pelningumo įvertinti negalima.

## Ribų ir istorijos patikra

Bybit [oficiali V5 Kline API dokumentacija](https://bybit-exchange.github.io/docs/v5/market/kline) leidžia `limit` nuo 1 iki **1000**. Dabar botas prašo 300 žvakių.

EMA200 skaičiuojamas `adjust=False`, todėl teorinis pradinės reikšmės svoris po N žvakių yra `(1 - 2/201)^(N-1)`:

- 300 žvakių: **5.03 %**;
- 1000 žvakių: **0.0046 %**.

Tai ne 5 % EMA klaida kiekvienu atveju, bet iki 5.03 % EMA reikšmės svorio vis dar ateina iš pradinės užklausos kainos. Tai svarbiausia 4h/1d EMA200 dydžio pakopai ir 15m EMA200 balsui.

Esamas forward-paper bandymas taip pat rodo, kad ribų rezultatai nėra monotoniški:

| Atskira taisyklė | Uždaryti | Net P/L, USDT | Profit factor |
|---|---:|---:|---:|
| LONG Volume ≥1.2× | 54 | +14.013 | 1.282 |
| LONG ADX ≥30 | 53 | +18.192 | 1.370 |
| LONG Volume ≥1.2× ir ADX ≥30 | 55 | +28.525 | 1.678 |
| LONG ankstesni 3 filtrai (įskaitant EMA20 atstumo ribą) | 53 | +22.396 | 1.572 |
| SHORT bazė (ADX ≥28, Volume ≥1.0× ir kiti trend/range vartai) | 37 | −3.515 | 0.874 |
| SHORT ADX ≥30 ir Volume ≥1.2× | 37 | +3.417 | 1.130 |
| SHORT ADX ≥35 ir Volume ≥1.2× | 43 | −1.088 | 0.961 |

Tai nėra izoliuotas A/B bandymas: kiekvienas filtras turi atskirą virtualų portfelį ir iki 3 atvirų pozicijų limitą, todėl skiriasi ir priimtų sandorių rinkinys. Skaičiai rodo, kad konkrečios ribos turi būti tikrinamos kartu su kryptimi, portfelio taisyklėmis ir laikotarpiu; jie neįrodo, kad ADX 30 ar Volume 1.2× visada geresni.

Esama lokali archyvo DB turi 30 dienų OHLCV duomenų 840 simboliui. Joje 1d seka prasideda 2026-11-29, todėl ji **negali** nepriklausomai patikrinti 200 dienų EMA200 strategijos. Pagal oficialią API techninę ribą 1000 žvakių galima užklausti, tačiau ilgesnis pre-roll padidintų parsintų duomenų ir išsaugomų MTF raw eilučių kiekį. Šio nustatymo dar nekeičiau.

## Išvada

Dabartinis įrodymas neleidžia sakyti, kad botas pelningas. Priešingai, senesnio gamybinio PAPER rinkinio ir kintančio `CURRENT_GATE` forward stebėjimo P/L yra neigiamas. Atskirų filtrų rezultatai nevienodi ir kryptimi skiriasi. V5.10.7.6 patvirtino žvakių laiko sinchronizavimą viename po diegimo sprendimo pakete, bet neturi pakankamos sandorių imties.

Pelningumo išvadai reikia ilgiau rinkti **vienos užfiksuotos V5.10.7.6 taisyklės** forward-paper rezultatus ir vertinti gryną P/L, profit factor, drawdown, LONG/SHORT atskirai, funding bei kelis skirtingus rinkos režimus. Vien signalų tikslumo ar vieno savaitės periodo tam nepakanka.
