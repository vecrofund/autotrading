# 10x ROI stop/target signal study

Generated: `2026-12-29T00:31:28.585974+00:00` UTC
Archive window: `2026-11-30T23:15:00+00:00` → `2026-12-28T21:00:00+00:00`
Out-of-sample starts: `2026-12-20T12:04:30+00:00`
Symbols processed: 825 / 825; complete signal paths: 11420.

## Fixed test assumptions

- Entry at next 15m candle open; 10.0x leverage.
- Fee 0.05500% and slippage 0.02000% on each side.
- Stop/TP thresholds are net margin ROI after those modeled costs; maximum hold 48 h.
- If one 15m candle touches both stop and target, stop is counted first. Each symbol has a fixed 48 h signal cooldown so the target rows compare the same events.
- This is a signal-level study, not a portfolio backtest. It does not enforce the live max-position cap.

- Approximate Last Price movement from the entry fill for the net ROI thresholds:
  - `-50%` margin ROI: LONG price -4.87%, SHORT price -4.87%.
  - `-80%` margin ROI: LONG price -7.88%, SHORT price -7.86%.
  - `+80%` margin ROI: LONG price +8.14%, SHORT price +8.12%.
  - `+120%` margin ROI: LONG price +12.14%, SHORT price +12.12%.
  - `+150%` margin ROI: LONG price +15.14%, SHORT price +15.12%.
  - `+200%` margin ROI: LONG price +20.15%, SHORT price +20.11%.

## Signalų taisyklių apibrėžimai

- `LOCAL_ENGINE_CANDIDATE`: dabartinio LOCAL variklio 15m score veiksmas, atkartotas su uždarytų 1h ir 4h trendų kontekstu. Neįtraukti dabartiniai LENS, EMA200, talpos ir vykdymo vartai.
- `TREND_PULLBACK_1H4H`: 1h ir 4h trendai sutampa; 15m užsidaro kitoje EMA20 pusėje po to, kai ankstesnė žvakė buvo priešingoje pusėje; EMA20/50 struktūra palaiko kryptį; RSI 45–65 LONG / 35–55 SHORT, ADX ≥18, apimtis ≥0.8×, ATR/kaina <3.5%.
- `DONCHIAN_BREAKOUT_20_1H4H`: 1h ir 4h trendai sutampa; 15m užsidaro virš ankstesnio 20 žvakių high arba žemiau low; ADX ≥20, apimtis ≥1.2×, RSI 50–75 LONG / 25–50 SHORT, ATR/kaina <3.5%.
- Naujos kandidatų taisyklės fiksuotos prieš rezultatų peržiūrą; jos nepritaikytos pagal šį archyvą.

## Result table

TP hit is measured before the stop. OOS is the final 30% of the time window, with the same rules and no parameter tuning.

| Signalų taisyklė | SL ROI | TP ROI | Imtis | TP pasiekė | SL pasiekė | Laikas baigėsi | Vid. neto ROI | PF | OOS imtis | OOS TP | OOS SL | OOS vid. ROI | OOS PF |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LOCAL_ENGINE_CANDIDATE | -50% | +80% | 4959 | 971 (19.58%) | 1844 | 2144 | -1.431% | 0.9353 | 1078 | 142 (13.17%) | 369 | -5.348% | 0.7461 |
| LOCAL_ENGINE_CANDIDATE | -50% | +120% | 4959 | 568 (11.45%) | 1928 | 2463 | -0.755% | 0.9673 | 1078 | 68 (6.31%) | 379 | -6.169% | 0.7151 |
| LOCAL_ENGINE_CANDIDATE | -50% | +150% | 4959 | 456 (9.2%) | 1947 | 2556 | 0.47% | 1.0202 | 1078 | 44 (4.08%) | 382 | -6.565% | 0.6993 |
| LOCAL_ENGINE_CANDIDATE | -50% | +200% | 4959 | 305 (6.15%) | 1963 | 2691 | 1.63% | 1.0695 | 1078 | 31 (2.88%) | 384 | -6.181% | 0.7183 |
| LOCAL_ENGINE_CANDIDATE | -80% | +80% | 4959 | 1094 (22.06%) | 1013 | 2852 | -1.87% | 0.925 | 1078 | 150 (13.91%) | 176 | -6.767% | 0.7095 |
| LOCAL_ENGINE_CANDIDATE | -80% | +120% | 4959 | 655 (13.21%) | 1075 | 3229 | -1.125% | 0.9572 | 1078 | 72 (6.68%) | 182 | -7.544% | 0.685 |
| LOCAL_ENGINE_CANDIDATE | -80% | +150% | 4959 | 527 (10.63%) | 1092 | 3340 | 0.163% | 1.0061 | 1078 | 47 (4.36%) | 184 | -8.052% | 0.6676 |
| LOCAL_ENGINE_CANDIDATE | -80% | +200% | 4959 | 352 (7.1%) | 1103 | 3504 | 1.612% | 1.06 | 1078 | 33 (3.06%) | 186 | -7.835% | 0.6796 |
| TREND_PULLBACK_1H4H | -50% | +80% | 3055 | 590 (19.31%) | 1160 | 1305 | -1.885% | 0.9162 | 672 | 83 (12.35%) | 213 | -4.919% | 0.7595 |
| TREND_PULLBACK_1H4H | -50% | +120% | 3055 | 316 (10.34%) | 1242 | 1497 | -3.166% | 0.8684 | 672 | 40 (5.95%) | 218 | -5.207% | 0.7507 |
| TREND_PULLBACK_1H4H | -50% | +150% | 3055 | 240 (7.86%) | 1263 | 1552 | -2.666% | 0.8908 | 672 | 30 (4.46%) | 220 | -5.188% | 0.7534 |
| TREND_PULLBACK_1H4H | -50% | +200% | 3055 | 170 (5.56%) | 1271 | 1614 | -1.24% | 0.9495 | 672 | 18 (2.68%) | 222 | -4.922% | 0.7677 |
| TREND_PULLBACK_1H4H | -80% | +80% | 3055 | 654 (21.41%) | 614 | 1787 | -2.912% | 0.8863 | 672 | 86 (12.8%) | 102 | -6.006% | 0.729 |
| TREND_PULLBACK_1H4H | -80% | +120% | 3055 | 362 (11.85%) | 670 | 2023 | -4.346% | 0.843 | 672 | 41 (6.1%) | 106 | -6.494% | 0.715 |
| TREND_PULLBACK_1H4H | -80% | +150% | 3055 | 277 (9.07%) | 685 | 2093 | -3.87% | 0.8627 | 672 | 30 (4.46%) | 108 | -6.745% | 0.7071 |
| TREND_PULLBACK_1H4H | -80% | +200% | 3055 | 192 (6.28%) | 691 | 2172 | -2.498% | 0.9121 | 672 | 18 (2.68%) | 108 | -6.41% | 0.7226 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +80% | 3406 | 754 (22.14%) | 1306 | 1346 | -0.43% | 0.981 | 719 | 105 (14.6%) | 275 | -7.471% | 0.6765 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +120% | 3406 | 479 (14.06%) | 1356 | 1571 | 1.626% | 1.0695 | 719 | 46 (6.4%) | 286 | -9.557% | 0.6017 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +150% | 3406 | 393 (11.54%) | 1372 | 1641 | 3.452% | 1.1461 | 719 | 32 (4.45%) | 287 | -9.697% | 0.5977 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +200% | 3406 | 238 (6.99%) | 1390 | 1778 | 3.017% | 1.1261 | 719 | 23 (3.2%) | 288 | -9.118% | 0.6236 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +80% | 3406 | 818 (24.02%) | 705 | 1883 | -1.674% | 0.935 | 719 | 109 (15.16%) | 133 | -9.305% | 0.636 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +120% | 3406 | 527 (15.47%) | 742 | 2137 | 0.526% | 1.0196 | 719 | 46 (6.4%) | 139 | -11.55% | 0.5642 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +150% | 3406 | 436 (12.8%) | 752 | 2218 | 2.673% | 1.0985 | 719 | 32 (4.45%) | 140 | -11.732% | 0.56 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +200% | 3406 | 266 (7.81%) | 763 | 2377 | 2.441% | 1.0889 | 719 | 23 (3.2%) | 141 | -11.195% | 0.5826 |

## Dabartinio 3 etapų trailing palyginimas

Ši politika naudoja −2% kainos pradžios SL, BE ties +1% kainos judesiu (+0.15% užraktas), trailing nuo +2% su 0.8% atstumu ir 48 h tyrimo ribą. Žemiau atskirai parodyta, kiek signalų prieš uždarymą turėjo tokį MFE (maksimalų palankų judesį) ir kiek realiai užsidarė bent +20% neto ROI.

| Signalų taisyklė | Imtis | Vid. ROI | PF | Realizuota ≥+20% | MFE ≥+80% | MFE ≥+120% | MFE ≥+150% | MFE ≥+200% | OOS vid. ROI | OOS PF | OOS realizuota ≥+20% | OOS MFE ≥+80% | OOS MFE ≥+200% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LOCAL_ENGINE_CANDIDATE | 4959 | -1.054% | 0.8513 | 491 (9.9%) | 13 (0.26%) | 6 (0.12%) | 5 (0.1%) | 3 (0.06%) | 89 (8.26%) | 1 (0.09%) | 1 (0.09%) |
| TREND_PULLBACK_1H4H | 3055 | -1.415% | 0.7963 | 271 (8.87%) | 10 (0.33%) | 4 (0.13%) | 2 (0.07%) | 2 (0.07%) | 58 (8.63%) | 3 (0.45%) | 0 (0.0%) |
| DONCHIAN_BREAKOUT_20_1H4H | 3406 | -1.856% | 0.7495 | 282 (8.28%) | 28 (0.82%) | 9 (0.26%) | 4 (0.12%) | 2 (0.06%) | 45 (6.26%) | 2 (0.28%) | 1 (0.14%) |

## Skaitymo ribos

- no 5m bars.
- only ~30 days of 15m/1h/4h history.
- no mark-price or funding history.
- archive symbols do not exactly match the live scanner's selected universe.
- `LOCAL_ENGINE_CANDIDATE` atkartojamas iš dabartinio 15m LOCAL score ir 1h/4h krypčių, bet lentelėje dar neįskaičiuoti gyvi LENS, EMA200, limitų ir vienalaikių pozicijų vartai. Tai kandidatų statistika, ne faktinių boto sandorių rezultatas.
- Stop/target lygiai yra tikrinami pagal Last Price OHLC. Bybit likvidavimą sieja su Mark Price ir pozicijos rizikos/maintenance margin parametrais; todėl −80% ROI bandymas negali garantuoti, kad stop suveiks prieš likvidavimą.
- Šis trumpas langas gali parodyti, kuriuos TP lygius signalai pasiekė, bet jo neužtenka patvirtinti ilgalaikį pranašumą. Rezultatai nėra pažadas ar nurodymas keisti aktyvią strategiją.
