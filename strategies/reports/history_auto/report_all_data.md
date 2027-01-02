# PAPER Strategy Lab v1.3 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- Snapshot įrašai: 451,333; simboliai: 717
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2027-01-02T15:15:41.754945+00:00
- Atrinkti BUY/SELL kandidatai: 11,628; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 360 | 175 | 34 | 141 | 13 | 169 | 19.43% | -4.31% | 0.64 | -56.53 |
| CURRENT_GATE_NO_CHASE | 276 | 137 | 31 | 106 | 9 | 129 | 22.63% | -3.05% | 0.74 | -31.34 |
| SHORT_CONTINUATION_BASE | 589 | 227 | 24 | 203 | 3 | 355 | 10.57% | -7.34% | 0.36 | -124.90 |
| SHORT_CONTINUATION_30_12 | 383 | 156 | 19 | 137 | 1 | 223 | 12.18% | -6.72% | 0.41 | -78.63 |
| SHORT_CONTINUATION_35_12 | 242 | 90 | 15 | 75 | 1 | 148 | 16.67% | -5.49% | 0.54 | -37.07 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 20 | 6 | 14 | 0 | 46 | 30.00% | -1.77% | 0.87 | -2.66 |
| LONG_FILTER_B_VOLUME_12 | 132 | 76 | 21 | 55 | 1 | 54 | 27.63% | -1.90% | 0.85 | -10.84 |
| LONG_FILTER_C_ADX_30 | 121 | 63 | 22 | 41 | 2 | 55 | 34.92% | 1.08% | 1.09 | 5.10 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 40 | 15 | 25 | 1 | 39 | 37.50% | 2.00% | 1.16 | 6.01 |
| LONG_FILTER_H_ALL_THREE | 67 | 30 | 10 | 20 | 0 | 36 | 33.33% | 2.81% | 1.28 | 6.31 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 53 | 17 | 36 | 0 | 41 | 32.08% | -0.35% | 0.97 | -1.39 |
| LENS_TREND_ALIGNMENT | 3214 | 1526 | 251 | 1275 | 3 | 1674 | 16.45% | -5.52% | 0.54 | -632.29 |
| LENS_MOMENTUM_VOLUME | 1222 | 641 | 141 | 500 | 1 | 574 | 22.00% | -3.27% | 0.72 | -157.33 |
| LENS_PULLBACK_ENTRY | 890 | 437 | 70 | 367 | 1 | 449 | 16.02% | -5.98% | 0.51 | -195.94 |
| LENS_BREAKOUT_CONFIRMATION | 1260 | 659 | 132 | 527 | 2 | 596 | 20.03% | -3.55% | 0.69 | -175.34 |
| LENS_EXHAUSTION_GUARD | 2114 | 1016 | 175 | 841 | 2 | 1090 | 17.22% | -5.34% | 0.56 | -407.10 |
| LONG_CONFIRMATION | 1135 | 590 | 120 | 470 | 0 | 538 | 20.34% | -4.40% | 0.64 | -194.59 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 360 | 151 | 9 | 142 | 13 | 193 | 5.96% | -9.26% | 0.34 | -104.82 |
| CURRENT_GATE_NO_CHASE | 276 | 117 | 10 | 107 | 9 | 149 | 8.55% | -7.40% | 0.48 | -64.96 |
| SHORT_CONTINUATION_BASE | 589 | 210 | 4 | 206 | 3 | 372 | 1.90% | -11.33% | 0.12 | -178.39 |
| SHORT_CONTINUATION_30_12 | 383 | 142 | 3 | 139 | 1 | 237 | 2.11% | -11.38% | 0.13 | -121.15 |
| SHORT_CONTINUATION_35_12 | 242 | 78 | 2 | 76 | 1 | 160 | 2.56% | -12.22% | 0.14 | -71.48 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 16 | 2 | 14 | 0 | 50 | 12.50% | -6.94% | 0.59 | -8.33 |
| LONG_FILTER_B_VOLUME_12 | 132 | 60 | 5 | 55 | 1 | 70 | 8.33% | -9.45% | 0.41 | -42.52 |
| LONG_FILTER_C_ADX_30 | 121 | 48 | 7 | 41 | 2 | 70 | 14.58% | -4.91% | 0.70 | -17.66 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 30 | 5 | 25 | 1 | 49 | 16.67% | -3.63% | 0.78 | -8.17 |
| LONG_FILTER_H_ALL_THREE | 67 | 24 | 4 | 20 | 0 | 42 | 16.67% | 0.45% | 1.04 | 0.81 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 42 | 6 | 36 | 0 | 52 | 14.29% | -4.91% | 0.70 | -15.48 |
| LENS_TREND_ALIGNMENT | 3214 | 1356 | 73 | 1283 | 3 | 1844 | 5.38% | -9.43% | 0.31 | -958.91 |
| LENS_MOMENTUM_VOLUME | 1222 | 546 | 41 | 505 | 1 | 669 | 7.51% | -8.37% | 0.41 | -342.55 |
| LENS_PULLBACK_ENTRY | 890 | 394 | 25 | 369 | 1 | 492 | 6.35% | -8.76% | 0.36 | -258.91 |
| LENS_BREAKOUT_CONFIRMATION | 1260 | 570 | 34 | 536 | 2 | 685 | 5.96% | -8.85% | 0.35 | -378.46 |
| LENS_EXHAUSTION_GUARD | 2114 | 897 | 52 | 845 | 2 | 1209 | 5.80% | -9.27% | 0.33 | -623.68 |
| LONG_CONFIRMATION | 1135 | 513 | 39 | 474 | 0 | 615 | 7.60% | -8.47% | 0.41 | -326.00 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 360 | 146 | 4 | 142 | 13 | 198 | 2.74% | -10.90% | 0.24 | -119.41 |
| CURRENT_GATE_NO_CHASE | 276 | 111 | 4 | 107 | 9 | 155 | 3.60% | -10.27% | 0.31 | -85.47 |
| SHORT_CONTINUATION_BASE | 589 | 207 | 1 | 206 | 3 | 375 | 0.48% | -12.39% | 0.05 | -192.40 |
| SHORT_CONTINUATION_30_12 | 383 | 140 | 1 | 139 | 1 | 239 | 0.71% | -12.31% | 0.07 | -129.24 |
| SHORT_CONTINUATION_35_12 | 242 | 76 | 0 | 76 | 1 | 162 | 0.00% | -14.62% | 0.00 | -83.32 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 14 | 0 | 14 | 0 | 52 | 0.00% | -19.20% | 0.00 | -20.16 |
| LONG_FILTER_B_VOLUME_12 | 132 | 58 | 3 | 55 | 1 | 72 | 5.17% | -9.91% | 0.40 | -43.10 |
| LONG_FILTER_C_ADX_30 | 121 | 44 | 3 | 41 | 2 | 74 | 6.82% | -9.12% | 0.49 | -30.08 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 28 | 3 | 25 | 1 | 51 | 10.71% | -4.17% | 0.77 | -8.75 |
| LONG_FILTER_H_ALL_THREE | 67 | 22 | 2 | 20 | 0 | 44 | 9.09% | -2.14% | 0.85 | -3.53 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 39 | 3 | 36 | 0 | 55 | 7.69% | -7.51% | 0.57 | -21.98 |
| LENS_TREND_ALIGNMENT | 3214 | 1309 | 22 | 1287 | 3 | 1891 | 1.68% | -12.11% | 0.15 | -1189.01 |
| LENS_MOMENTUM_VOLUME | 1222 | 520 | 14 | 506 | 1 | 695 | 2.69% | -11.63% | 0.23 | -453.66 |
| LENS_PULLBACK_ENTRY | 890 | 380 | 10 | 370 | 1 | 506 | 2.63% | -11.00% | 0.24 | -313.55 |
| LENS_BREAKOUT_CONFIRMATION | 1260 | 553 | 13 | 540 | 2 | 702 | 2.35% | -11.24% | 0.21 | -466.03 |
| LENS_EXHAUSTION_GUARD | 2114 | 864 | 17 | 847 | 2 | 1242 | 1.97% | -11.92% | 0.18 | -772.71 |
| LONG_CONFIRMATION | 1135 | 485 | 11 | 474 | 0 | 643 | 2.27% | -12.38% | 0.19 | -450.44 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 360 | 162 | 46 | 141 | 21 | 182 | 13 | -7.81% | 0.39 | -94.86 |
| CURRENT_GATE_NO_CHASE | 276 | 123 | 37 | 106 | 17 | 143 | 9 | -7.07% | 0.46 | -65.25 |
| SHORT_CONTINUATION_BASE | 589 | 226 | 56 | 205 | 21 | 356 | 3 | -9.57% | 0.19 | -162.18 |
| SHORT_CONTINUATION_30_12 | 383 | 153 | 37 | 138 | 15 | 226 | 1 | -9.13% | 0.23 | -104.74 |
| SHORT_CONTINUATION_35_12 | 242 | 85 | 25 | 76 | 9 | 153 | 1 | -10.67% | 0.18 | -68.01 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 15 | 7 | 14 | 1 | 51 | 0 | -17.16% | 0.04 | -19.30 |
| LONG_FILTER_B_VOLUME_12 | 132 | 68 | 23 | 55 | 13 | 62 | 1 | -5.68% | 0.60 | -28.96 |
| LONG_FILTER_C_ADX_30 | 121 | 54 | 24 | 41 | 13 | 64 | 2 | -5.12% | 0.65 | -20.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 35 | 18 | 25 | 10 | 44 | 1 | -1.26% | 0.91 | -3.30 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 17 | 20 | 9 | 37 | 0 | -0.55% | 0.95 | -1.19 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 46 | 19 | 36 | 10 | 48 | 0 | -3.27% | 0.78 | -11.28 |
| LENS_TREND_ALIGNMENT | 3214 | 1498 | 496 | 1274 | 224 | 1702 | 3 | -7.77% | 0.37 | -872.51 |
| LENS_MOMENTUM_VOLUME | 1222 | 601 | 201 | 502 | 99 | 614 | 1 | -6.21% | 0.52 | -280.06 |
| LENS_PULLBACK_ENTRY | 890 | 419 | 128 | 363 | 56 | 467 | 1 | -7.49% | 0.42 | -235.37 |
| LENS_BREAKOUT_CONFIRMATION | 1260 | 645 | 244 | 528 | 117 | 610 | 2 | -6.52% | 0.45 | -315.23 |
| LENS_EXHAUSTION_GUARD | 2114 | 983 | 310 | 839 | 144 | 1123 | 2 | -7.41% | 0.41 | -546.52 |
| LONG_CONFIRMATION | 1135 | 571 | 187 | 468 | 103 | 557 | 0 | -5.84% | 0.55 | -250.04 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

## Chronologinis Walk-Forward 60/20/20

- Statusas: READY; laikotarpis: 2026-12-19T19:46:39.490381+00:00 – 2027-01-02T15:15:41.754945+00:00
- Train pabaiga: 2026-12-28T05:48:29.695491+00:00; validation pabaiga: 2026-12-31T00:37:52.133121+00:00
- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.
| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | TRAIN | 273 | 122 | 136 | 13.93% | -5.94% | 0.50 | -54.35 |
| CURRENT_GATE | VALIDATION | 84 | 40 | 44 | 10.00% | -13.50% | 0.16 | -40.50 |
| CURRENT_GATE | HOLDOUT | 3 | 0 | 2 | — | — | — | — |
| CURRENT_GATE_NO_CHASE | TRAIN | 198 | 85 | 103 | 16.47% | -3.89% | 0.67 | -24.77 |
| CURRENT_GATE_NO_CHASE | VALIDATION | 78 | 38 | 40 | 7.89% | -14.20% | 0.14 | -40.48 |
| CURRENT_GATE_NO_CHASE | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_CONTINUATION_BASE | TRAIN | 200 | 85 | 111 | 8.24% | -9.45% | 0.15 | -60.25 |
| SHORT_CONTINUATION_BASE | VALIDATION | 220 | 102 | 117 | 9.80% | -10.05% | 0.13 | -76.90 |
| SHORT_CONTINUATION_BASE | HOLDOUT | 169 | 37 | 129 | 10.81% | -8.27% | 0.39 | -22.95 |
| SHORT_CONTINUATION_30_12 | TRAIN | 124 | 57 | 65 | 8.77% | -8.57% | 0.19 | -36.62 |
| SHORT_CONTINUATION_30_12 | VALIDATION | 143 | 69 | 74 | 10.14% | -10.27% | 0.15 | -53.17 |
| SHORT_CONTINUATION_30_12 | HOLDOUT | 116 | 26 | 88 | 11.54% | -7.01% | 0.50 | -13.66 |
| SHORT_CONTINUATION_35_12 | TRAIN | 64 | 26 | 36 | 7.69% | -11.61% | 0.05 | -22.64 |
| SHORT_CONTINUATION_35_12 | VALIDATION | 86 | 39 | 47 | 12.82% | -10.80% | 0.19 | -31.59 |
| SHORT_CONTINUATION_35_12 | HOLDOUT | 92 | 19 | 71 | 10.53% | -8.76% | 0.35 | -12.48 |
| SHORT_MIXED_CONTINUATION | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | TRAIN | 23 | 7 | 16 | 0.00% | -21.60% | 0.00 | -11.34 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | VALIDATION | 16 | 2 | 14 | 0.00% | -12.56% | 0.00 | -1.88 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | HOLDOUT | 27 | 6 | 21 | 16.67% | -13.51% | 0.12 | -6.08 |
| LONG_FILTER_B_VOLUME_12 | TRAIN | 105 | 57 | 46 | 17.54% | -3.46% | 0.71 | -14.79 |
| LONG_FILTER_B_VOLUME_12 | VALIDATION | 27 | 11 | 16 | 27.27% | -17.18% | 0.32 | -14.17 |
| LONG_FILTER_B_VOLUME_12 | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LONG_FILTER_C_ADX_30 | TRAIN | 98 | 45 | 50 | 24.44% | -2.06% | 0.84 | -6.94 |
| LONG_FILTER_C_ADX_30 | VALIDATION | 23 | 9 | 14 | 22.22% | -20.45% | 0.16 | -13.80 |
| LONG_FILTER_C_ADX_30 | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LONG_FILTER_E_VOLUME_ADX | TRAIN | 63 | 28 | 33 | 28.57% | 3.82% | 1.34 | 8.03 |
| LONG_FILTER_E_VOLUME_ADX | VALIDATION | 18 | 7 | 11 | 28.57% | -21.58% | 0.19 | -11.33 |
| LONG_FILTER_E_VOLUME_ADX | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LONG_FILTER_H_ALL_THREE | TRAIN | 53 | 24 | 28 | 29.17% | 1.63% | 1.18 | 2.93 |
| LONG_FILTER_H_ALL_THREE | VALIDATION | 14 | 5 | 9 | 40.00% | -10.98% | 0.39 | -4.12 |
| LONG_FILTER_H_ALL_THREE | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LONG_NO_CHASE_VOLUME_12 | TRAIN | 70 | 36 | 33 | 22.22% | 1.34% | 1.12 | 3.62 |
| LONG_NO_CHASE_VOLUME_12 | VALIDATION | 25 | 10 | 15 | 20.00% | -19.86% | 0.29 | -14.90 |
| LONG_NO_CHASE_VOLUME_12 | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LENS_TREND_ALIGNMENT | TRAIN | 1924 | 911 | 1006 | 13.72% | -7.95% | 0.32 | -542.93 |
| LENS_TREND_ALIGNMENT | VALIDATION | 642 | 302 | 333 | 14.24% | -9.05% | 0.33 | -205.00 |
| LENS_TREND_ALIGNMENT | HOLDOUT | 648 | 273 | 369 | 16.85% | -6.46% | 0.51 | -132.20 |
| LENS_MOMENTUM_VOLUME | TRAIN | 739 | 387 | 347 | 13.44% | -7.29% | 0.41 | -211.73 |
| LENS_MOMENTUM_VOLUME | VALIDATION | 217 | 100 | 112 | 20.00% | -6.65% | 0.54 | -49.85 |
| LENS_MOMENTUM_VOLUME | HOLDOUT | 266 | 111 | 154 | 22.52% | -2.32% | 0.83 | -19.35 |
| LENS_PULLBACK_ENTRY | TRAIN | 553 | 261 | 286 | 14.56% | -8.22% | 0.31 | -160.97 |
| LENS_PULLBACK_ENTRY | VALIDATION | 169 | 81 | 88 | 7.41% | -10.95% | 0.24 | -66.54 |
| LENS_PULLBACK_ENTRY | HOLDOUT | 168 | 76 | 92 | 14.47% | -1.41% | 0.90 | -8.01 |
| LENS_BREAKOUT_CONFIRMATION | TRAIN | 734 | 402 | 327 | 16.17% | -6.92% | 0.38 | -208.71 |
| LENS_BREAKOUT_CONFIRMATION | VALIDATION | 231 | 104 | 122 | 22.12% | -7.59% | 0.43 | -59.21 |
| LENS_BREAKOUT_CONFIRMATION | HOLDOUT | 295 | 132 | 162 | 18.94% | -4.95% | 0.62 | -49.04 |
| LENS_EXHAUSTION_GUARD | TRAIN | 1289 | 611 | 670 | 15.06% | -7.67% | 0.35 | -351.61 |
| LENS_EXHAUSTION_GUARD | VALIDATION | 431 | 195 | 231 | 10.77% | -9.67% | 0.31 | -141.37 |
| LENS_EXHAUSTION_GUARD | HOLDOUT | 394 | 171 | 221 | 15.20% | -4.92% | 0.64 | -63.04 |
| LONG_CONFIRMATION | TRAIN | 746 | 389 | 355 | 18.25% | -5.50% | 0.52 | -160.40 |
| LONG_CONFIRMATION | VALIDATION | 160 | 61 | 92 | 22.95% | -7.57% | 0.60 | -34.61 |
| LONG_CONFIRMATION | HOLDOUT | 229 | 118 | 110 | 12.71% | -6.48% | 0.56 | -57.32 |
| LONG_MIXED_BREAKOUT_SIMPLE | TRAIN | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_SIMPLE | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_SIMPLE | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | TRAIN | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | HOLDOUT | 0 | 0 | 0 | — | — | — | — |

## Strategijų taisyklės

- CURRENT_GATE: DB `gate_passed=1` BUY/SELL kandidatai.
- CURRENT_GATE_NO_CHASE: dabartinis priimtas signalas, kaina teisingoje EMA20 pusėje, ne toliau kaip 1,5 ATR; RSI LONG≤75 / SHORT≥20.
- SHORT_CONTINUATION_BASE: 1h+4h bearish, ADX≥28, volume≥1,0×, EMA20<EMA50, kaina žemiau EMA20, RSI 25–70, 0–1,5 ATR nuo EMA20.
- SHORT_CONTINUATION_30_12: ta pati taisyklė, bet ADX≥30 ir volume≥1,2× (pagrindinis siūlytas SHORT filtras).
- SHORT_CONTINUATION_35_12: ta pati taisyklė, bet ADX≥35 ir volume≥1,2× (griežtesnė alternatyva).
- SHORT_MIXED_CONTINUATION: 1h bearish / 4h mixed, ADX≥30, volume≥1,5×, EMA bearish, support pramuštas bent 0,1 ATR.
- SHORT_OVERSOLD_BREAKDOWN: 1h+4h bearish, ADX≥35, volume≥1,2×, RSI<25, MACD<0, support pramuštas bent 0,1 ATR ir ne daugiau kaip 1,5 ATR žemiau EMA20.
- SHORT_OVERSOLD_BREAKDOWN_EXTENDED: tos pačios stipraus breakdown sąlygos, bet leidžiama iki 4 ATR žemiau EMA20. Tai tik tyrimo variantas, ne rekomenduojamas aktyvus įėjimas.
- LONG_FILTER_B_VOLUME_12: bazinis CURRENT_GATE LONG kandidatas + Volume ratio >=1,2x.
- LONG_FILTER_C_ADX_30: bazinis CURRENT_GATE LONG kandidatas + ADX >=30.
- LONG_FILTER_E_VOLUME_ADX: bazinis CURRENT_GATE LONG kandidatas + Volume >=1,2x ir ADX >=30.
- LONG_FILTER_H_ALL_THREE: E + laikinas trečias filtras A: kaina virš EMA20 ir ne daugiau kaip 2,5% nuo EMA20. A apibrėžimą galima pakeisti, jei ankstesnė taisyklė buvo kitokia.
- LONG_NO_CHASE_VOLUME_12: bazinis LONG gate + kaina 0–1,5 ATR virš EMA20, RSI ≤75 ir Volume ≥1,2×. Naujas eksperimentinis kandidatas.
- LENS_TREND_ALIGNMENT: vertina 1h+4h sutapimą, EMA20/50, MACD, ADX>=22 ir RSI juostą.
- LENS_MOMENTUM_VOLUME: trendas + EMA/MACD, ADX>=30, Volume>=1,2x ir RSI juosta.
- LENS_PULLBACK_ENTRY: trendas + EMA/MACD, kaina 0–0,8 ATR nuo EMA20, ADX>=20, Volume>=0,8x.
- LENS_BREAKOUT_CONFIRMATION: 1h kryptis (4h sutampa arba MIXED), 20 periodų support/resistance breakout>=0,1 ATR, ADX>=22, Volume>=1,2x.
- LENS_EXHAUSTION_GUARD: trendas + EMA/MACD, atstumas nuo EMA20<=1,5 ATR, RSI ne ekstremalus, candle body<=1,5 ATR.
- LONG_CONFIRMATION: 1h+4h bullish, ADX≥22, volume≥1,2×, RSI 45–72, EMA bullish ir ne daugiau kaip 1,5 ATR virš EMA20.
- LONG_MIXED_BREAKOUT_SIMPLE: 1h bullish / 4h mixed, pramušta resistance_20 bent 0,1 ATR, ADX≥22, volume≥1,2×, RSI 50–72, EMA bullish.
- LONG_MIXED_BREAKOUT_RETEST: tie patys LONG mixed kriterijai, bet papildomai snapshot sekoje per paskutines 90 min. turi būti buvęs pramušimas, grįžimas į ±0,25 ATR nuo resistance ir dabartinis reclaim bent 0,1 ATR virš jos.

## Ankstesnės analizės įžvalgų įtraukimas

1. No-Chase: vengti pavėluoto įėjimo, kai kaina per toli nuo EMA20 (daugiau nei 1,5 ATR). LONG ir SHORT pusė tikrinama atskirai.
2. RSI oversold: RSI<25 nėra automatinis SHORT draudimas, tačiau leidžiama tik esant abiejų periodų bearish tendencijai, ADX≥35, volume≥1,2×, neigiamam MACD ir support breakdown patvirtinimui.
3. LONG: MIXED 4h kontekste neleidžiama pirkti vien dėl signalo; atskirai palyginamas paprastas breakout ir snapshot-based retest/reclaim.
4. Stopo rizika: 1,8 ATR stopas, viršijantis max stopo procentą, žymimas WideSL ir neįtraukiamas į pelningumo statistiką. Tai nėra tiksli Bybit likvidacijos formulė.
5. Signalų koncentracija: ši ataskaita vertina kiekvieną strategiją atskirai. Ji nemodeliuoja 3% MARGIN bendros 10% maržos ribos, max atvirų pozicijų ar vienalaikių koreliuotų SHORT pozicijų.
6. CSV papildomai pateikia modeliuojamą stopo nuostolį nuo maržos ir Equity. 3% MARGIN savaime negarantuoja, kad stopo rizika bus tik 0,5% Equity; ją lemia ATR stopo plotis.

## Esminiai apribojimai

- Naudojami `market_snapshots` kainų mėginiai, paprastai apie 15 min., ne 1m OHLC. Tiksli stopo/TP įvykių tvarka tarp mėginių nežinoma.
- Fiksuoto ROI scenarijuje pozicija uždaroma ties +40/+80/+130% ROI arba 1,8 ATR stopu; tai lyginamasis išėjimų testas.
- Valdymo scenarijuje 2R aktyvuoja BE, po to 1,5 ATR trailing; momentinės ATR reikšmės paimamos iš snapshot įrašų.
- Komisiniai modeliuojami kaip 0,055% įėjimui ir 0,055% išėjimui; funding, praslydimas ir tikslūs orderių fill neįtraukti.
- Signalai, kuriems trūksta pilno forward horizonto, pažymimi CENSORED ir neskaičiuojami kaip TP/SL laimėjimai.
- Mažos imtys nėra strategijos patvirtinimas. Rezultatai skirti kandidatų atrankai ir tolesniam PAPER forward-testui, ne aktyvios strategijos pakeitimui.

## Failai

- `signals_all_data.csv` – atrinktų signalų detalės.
- `summary_all_data.csv` – fiksuotų ROI tikslų suvestinė.
- `management_2R_BE_1p5ATR_all_data.csv` – 2R/BE/ATR trailing suvestinė.
- `walk_forward_60_20_20_all_data.csv` – chronologinis 60/20/20 OOS palyginimas.
