# 10x ROI stop/target signal study

Generated: `2027-01-01T19:51:49.892171+00:00` UTC
Archive window: `2026-11-30T23:15:00+00:00` → `2026-12-28T21:00:00+00:00`
Out-of-sample starts: `2026-12-20T12:04:30+00:00`
Symbols processed: 525 / 525; complete signal paths: 7298.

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
| LOCAL_ENGINE_CANDIDATE | -50% | +80% | 3170 | 600 (18.93%) | 1186 | 1384 | -2.047% | 0.9086 | 692 | 81 (11.71%) | 235 | -6.513% | 0.6944 |
| LOCAL_ENGINE_CANDIDATE | -50% | +120% | 3170 | 357 (11.26%) | 1235 | 1578 | -1.229% | 0.9473 | 692 | 44 (6.36%) | 237 | -6.377% | 0.7051 |
| LOCAL_ENGINE_CANDIDATE | -50% | +150% | 3170 | 292 (9.21%) | 1249 | 1629 | 0.008% | 1.0003 | 692 | 32 (4.62%) | 239 | -6.442% | 0.7051 |
| LOCAL_ENGINE_CANDIDATE | -50% | +200% | 3170 | 195 (6.15%) | 1262 | 1713 | 0.942% | 1.0396 | 692 | 23 (3.32%) | 241 | -6.189% | 0.7188 |
| LOCAL_ENGINE_CANDIDATE | -80% | +80% | 3170 | 684 (21.58%) | 655 | 1831 | -2.285% | 0.9093 | 692 | 84 (12.14%) | 113 | -8.031% | 0.658 |
| LOCAL_ENGINE_CANDIDATE | -80% | +120% | 3170 | 418 (13.19%) | 693 | 2059 | -1.308% | 0.9506 | 692 | 46 (6.65%) | 114 | -7.835% | 0.6711 |
| LOCAL_ENGINE_CANDIDATE | -80% | +150% | 3170 | 342 (10.79%) | 706 | 2122 | 0.023% | 1.0008 | 692 | 33 (4.77%) | 115 | -8.116% | 0.6636 |
| LOCAL_ENGINE_CANDIDATE | -80% | +200% | 3170 | 229 (7.22%) | 713 | 2228 | 1.382% | 1.0509 | 692 | 23 (3.32%) | 117 | -8.268% | 0.6622 |
| TREND_PULLBACK_1H4H | -50% | +80% | 1958 | 382 (19.51%) | 756 | 820 | -1.746% | 0.9233 | 431 | 50 (11.6%) | 135 | -4.937% | 0.7575 |
| TREND_PULLBACK_1H4H | -50% | +120% | 1958 | 209 (10.67%) | 810 | 939 | -2.966% | 0.8785 | 431 | 28 (6.5%) | 136 | -4.047% | 0.8025 |
| TREND_PULLBACK_1H4H | -50% | +150% | 1958 | 160 (8.17%) | 822 | 976 | -2.345% | 0.9052 | 431 | 23 (5.34%) | 136 | -3.261% | 0.8408 |
| TREND_PULLBACK_1H4H | -50% | +200% | 1958 | 116 (5.92%) | 827 | 1015 | -0.732% | 0.9706 | 431 | 14 (3.25%) | 137 | -2.646% | 0.8716 |
| TREND_PULLBACK_1H4H | -80% | +80% | 1958 | 421 (21.5%) | 399 | 1138 | -2.801% | 0.8917 | 431 | 52 (12.06%) | 68 | -6.293% | 0.7179 |
| TREND_PULLBACK_1H4H | -80% | +120% | 1958 | 235 (12.0%) | 436 | 1287 | -4.352% | 0.8448 | 431 | 29 (6.73%) | 69 | -5.393% | 0.7604 |
| TREND_PULLBACK_1H4H | -80% | +150% | 1958 | 180 (9.19%) | 444 | 1334 | -3.87% | 0.8642 | 431 | 23 (5.34%) | 69 | -4.888% | 0.7829 |
| TREND_PULLBACK_1H4H | -80% | +200% | 1958 | 129 (6.59%) | 448 | 1381 | -2.312% | 0.9196 | 431 | 14 (3.25%) | 69 | -4.281% | 0.8109 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +80% | 2170 | 477 (21.98%) | 847 | 846 | -0.978% | 0.9575 | 473 | 59 (12.47%) | 187 | -10.278% | 0.576 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +120% | 2170 | 309 (14.24%) | 876 | 985 | 1.367% | 1.0575 | 473 | 30 (6.34%) | 191 | -11.079% | 0.5535 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +150% | 2170 | 257 (11.84%) | 886 | 1027 | 3.31% | 1.1379 | 473 | 23 (4.86%) | 191 | -10.784% | 0.5666 |
| DONCHIAN_BREAKOUT_20_1H4H | -50% | +200% | 2170 | 154 (7.1%) | 898 | 1118 | 2.815% | 1.1158 | 473 | 17 (3.59%) | 192 | -10.209% | 0.5925 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +80% | 2170 | 516 (23.78%) | 456 | 1198 | -2.375% | 0.9096 | 473 | 61 (12.9%) | 91 | -12.415% | 0.5384 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +120% | 2170 | 340 (15.67%) | 476 | 1354 | 0.304% | 1.0112 | 473 | 30 (6.34%) | 94 | -13.355% | 0.5154 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +150% | 2170 | 286 (13.18%) | 482 | 1402 | 2.601% | 1.0947 | 473 | 23 (4.86%) | 94 | -13.061% | 0.5272 |
| DONCHIAN_BREAKOUT_20_1H4H | -80% | +200% | 2170 | 173 (7.97%) | 489 | 1508 | 2.305% | 1.0829 | 473 | 17 (3.59%) | 95 | -12.549% | 0.5496 |

## Dabartinio 3 etapų trailing palyginimas

Ši politika naudoja −2% kainos pradžios SL, BE ties +1% kainos judesiu (+0.15% užraktas), trailing nuo +2% su 0.8% atstumu ir 48 h tyrimo ribą. Žemiau atskirai parodyta, kiek signalų prieš uždarymą turėjo tokį MFE (maksimalų palankų judesį) ir kiek realiai užsidarė bent +20% neto ROI.

| Signalų taisyklė | Imtis | Vid. ROI | PF | Realizuota ≥+20% | MFE ≥+80% | MFE ≥+120% | MFE ≥+150% | MFE ≥+200% | OOS vid. ROI | OOS PF | OOS realizuota ≥+20% | OOS MFE ≥+80% | OOS MFE ≥+200% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LOCAL_ENGINE_CANDIDATE | 3170 | -1.009% | 0.859 | 340 (10.73%) | 9 (0.28%) | 5 (0.16%) | 5 (0.16%) | 3 (0.09%) | 61 (8.82%) | 1 (0.14%) | 1 (0.14%) |
| TREND_PULLBACK_1H4H | 1958 | -1.059% | 0.8479 | 179 (9.14%) | 7 (0.36%) | 3 (0.15%) | 2 (0.1%) | 2 (0.1%) | 36 (8.35%) | 1 (0.23%) | 0 (0.0%) |
| DONCHIAN_BREAKOUT_20_1H4H | 2170 | -2.051% | 0.7277 | 184 (8.48%) | 15 (0.69%) | 5 (0.23%) | 3 (0.14%) | 1 (0.05%) | 24 (5.07%) | 0 (0.0%) | 0 (0.0%) |

## Skaitymo ribos

- no 5m bars.
- only ~30 days of 15m/1h/4h history.
- no mark-price or funding history.
- archive symbols do not exactly match the live scanner's selected universe.
- `LOCAL_ENGINE_CANDIDATE` atkartojamas iš dabartinio 15m LOCAL score ir 1h/4h krypčių, bet lentelėje dar neįskaičiuoti gyvi LENS, EMA200, limitų ir vienalaikių pozicijų vartai. Tai kandidatų statistika, ne faktinių boto sandorių rezultatas.
- Stop/target lygiai yra tikrinami pagal Last Price OHLC. Bybit likvidavimą sieja su Mark Price ir pozicijos rizikos/maintenance margin parametrais; todėl −80% ROI bandymas negali garantuoti, kad stop suveiks prieš likvidavimą.
- Šis trumpas langas gali parodyti, kuriuos TP lygius signalai pasiekė, bet jo neužtenka patvirtinti ilgalaikį pranašumą. Rezultatai nėra pažadas ar nurodymas keisti aktyvią strategiją.
