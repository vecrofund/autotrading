# Sausio 2 d. HULL, AlphaTrend ir Supertrend simuliacija

2027-01-02 nuo 00.00 iki 21.15 Lietuvos laiku, 425 „Bybit“ USDT perpetual rinkos. Kiekvienas bandymas prasideda su 372,616524 USDT ir be pozicijų. Pradinis kapitalas paimtas iš paskutinio PAPER įrašo iki vidurnakčio. Dienos pabaiga dar neįtraukta.

**ST filtras nepakeitė nė vieno įėjimo.** 03.45 RAREUSDT SHORT ir 18.30 LTCUSDT LONG būtų atmesti dėl ST krypties, tačiau abiem atvejais trijų pozicijų limitas jau buvo pasiektas.

| Intervalai | Tinkami signalai be ST → su ST | Įėjimai | Uždarytų P/L | Atvirų P/L įvertis | Bendras abiejų variantų P/L | Didžiausias nuosmukis |
|---|---:|---:|---:|---:|---:|---:|
| 5 ir 15 min. kartu | 245 → 243 | 7 | +8,95 | +9,08 | +18,03 USDT (+4,84 %) | 3,78 % |
| Tik 5 min. | 16 → 16 | 14 | +3,23 | 0,00 | +3,23 USDT (+0,87 %) | 4,25 % |
| Tik 15 min. | 229 → 227 | 7 | +8,50 | +9,08 | +17,58 USDT (+4,72 %) | 3,78 % |

Atskirų intervalų rezultatai nesumuojami. Signalai skaičiuojami prieš portfelio limitus. Nuosmukis matuojamas kas 5 minutes. Įvertintos abiejų krypčių uždarymo sąnaudos. Trijų atvirų pozicijų vertė gali keistis.

## Bendras portfelis

| Rinka | Intervalas | Kryptis | Įėjimas | Uždarymas arba būsena 21.15 | Neto USDT |
|---|---|---|---|---|---:|
| ZECUSDT | 15m | SHORT | 00.00 | 10.15 | +13,29 |
| NEARUSDT | 15m | SHORT | 00.00 | Atvira | +2,19 |
| ADAUSDT | 15m | SHORT | 00.00 | Atvira | +4,60 |
| ARCUSDT | 5m | SHORT | 10.55 | 14.00 | −1,63 |
| ARXUSDT | 15m | LONG | 14.30 | 17.00 | 0,00 |
| BANKUSDT | 15m | LONG | 17.00 | 18.00 | −2,71 |
| BIRBUSDT | 15m | LONG | 18.00 | Atvira | +2,29 |

Iš 4 uždarytų pozicijų 1 pelninga, 2 nuostolingos, 1 ties nuliu. Lentelės eilutės suapvalintos atskirai. Praleidus 00.00 įėjimus, abu variantai duoda +10,67 USDT. Apvertus vienu metu gautų signalų pirmumą, abu duoda +16,59 USDT.

## Kaip skaičiuota

- Naudojamos uždarytos žvakės ir 299 žvakių langas. HMA 40 × 2, AlphaTrend 60 × 2 su MFI. Įėjimui reikia ankstesnės AT žymos patvirtinimo ir sutampančios HULL krypties. Trečias filtras reikalauja Supertrend (HL2, Wilder ATR 10 × 3) krypties UP, jei LONG, ir DOWN, jei SHORT. Naujas ST posūkis nebūtinas.
- Paliktas 5 min. papildomas 15 min., 1 val. ir 4 val. tendencijų sutapimo filtras. Aukštesniems intervalams naudojamos tik iki įėjimo uždarytos žvakės iš vietinio archyvo, naujausios valandinės uždarymo kainos papildomos iš 15 min. istorijos.
- Įėjimas kitos žvakės atidarymo kaina. Vidurnakčio įėjimams panaudota iki vidurnakčio sukaupta istorija. Vienalaikiams signalams pirmiau tikrinamas 5 min. srautas, paskui 15 min., kiekviename pagal ankstesnių 24 val. apyvartą mažėjančiai.
- Iki 3 pozicijų, 10,8 % bendras maržos limitas, 10× svertas. 5 min. marža 3,6 %, 15 min. marža 3 %. Mokestis 0,055 % ir praslydimas 0,02 % kiekvienai vykdymo pusei. Taikomi „Bybit“ kiekių žingsniai, stopo rizikos patikra, 30 min. pauzė po išėjimo ir PAPER pozicijų valdymo funkcija. Toje pačioje žvakėje pirmiau tikrinamas stopas.
- Tai teorinis perskaičiavimas. Neatkuriami skenerio vėlavimai, rankinės pauzės, faktinė kainų seka žvakės viduje, finansavimo mokėjimai ir likvidavimas pagal Mark Price. Naudojama 425 rinkų sudėtis ir pavedimų ribos simuliacijos metu. Rezultato negalima laikyti faktiniu PAPER pelnu.
- Atskirai patikrinti 4 pagrindinio HULL žurnalo OPENED įrašai. JELLYJELLY, BARD, BICO ir ASTER kryptys sutapo su ST, todėl šis filtras nebūtų apsaugojęs nuo pirmų dviejų nuostolių.

## Failai ir pakartojimas

`summary.csv` pateikia šešis bandymus, `trades.csv` sandorius, `curves.csv` portfelių vertes, `signals.csv` signalų atranką, `paper_check.csv` faktinių įėjimų patikrą. `both_triple` yra bendras trijų indikatorių bandymas, `both_pair` yra jo bazė. `END_MARK` reiškia hipotetinį uždarymą vertinimui 21.15 val.

Iš projekto šakninio katalogo paleisk `current/.venv/bin/python research/jan02_triple/replay.py`, o tada `current/.venv/bin/python research/jan02_triple/check.py`. Žvakės yra vietiniame kataloge `bars/`. Trūkstamas žvakes galima atsisiųsti per `fetch.py`. Išsaugoti tyrimo nustatymai, aukštesnių intervalų kainos ir kiekių ribos. Bandymų sandoriai vykdomi atskiroje atminties duomenų bazėje.
