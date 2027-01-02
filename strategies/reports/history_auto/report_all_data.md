# PAPER Strategy Lab v1.3 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- Snapshot įrašai: 449,306; simboliai: 717
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2027-01-02T13:17:37.285630+00:00
- Atrinkti BUY/SELL kandidatai: 11,452; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 175 | 34 | 141 | 13 | 168 | 19.43% | -4.31% | 0.64 | -56.53 |
| CURRENT_GATE_NO_CHASE | 276 | 137 | 31 | 106 | 9 | 129 | 22.63% | -3.05% | 0.74 | -31.34 |
| SHORT_CONTINUATION_BASE | 570 | 225 | 24 | 201 | 3 | 341 | 10.67% | -7.29% | 0.36 | -122.95 |
| SHORT_CONTINUATION_30_12 | 367 | 154 | 19 | 135 | 1 | 211 | 12.34% | -6.64% | 0.42 | -76.69 |
| SHORT_CONTINUATION_35_12 | 233 | 89 | 15 | 74 | 1 | 142 | 16.85% | -5.41% | 0.55 | -36.08 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 20 | 6 | 14 | 0 | 46 | 30.00% | -1.77% | 0.87 | -2.66 |
| LONG_FILTER_B_VOLUME_12 | 132 | 76 | 21 | 55 | 1 | 54 | 27.63% | -1.90% | 0.85 | -10.84 |
| LONG_FILTER_C_ADX_30 | 121 | 63 | 22 | 41 | 2 | 55 | 34.92% | 1.08% | 1.09 | 5.10 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 40 | 15 | 25 | 1 | 39 | 37.50% | 2.00% | 1.16 | 6.01 |
| LONG_FILTER_H_ALL_THREE | 67 | 30 | 10 | 20 | 0 | 36 | 33.33% | 2.81% | 1.28 | 6.31 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 53 | 17 | 36 | 0 | 41 | 32.08% | -0.35% | 0.97 | -1.39 |
| LENS_TREND_ALIGNMENT | 3184 | 1523 | 249 | 1274 | 3 | 1651 | 16.35% | -5.58% | 0.53 | -637.17 |
| LENS_MOMENTUM_VOLUME | 1211 | 639 | 140 | 499 | 1 | 565 | 21.91% | -3.32% | 0.72 | -159.29 |
| LENS_PULLBACK_ENTRY | 884 | 436 | 69 | 367 | 1 | 442 | 15.83% | -6.08% | 0.50 | -198.86 |
| LENS_BREAKOUT_CONFIRMATION | 1243 | 659 | 132 | 527 | 2 | 580 | 20.03% | -3.55% | 0.69 | -175.34 |
| LENS_EXHAUSTION_GUARD | 2099 | 1013 | 173 | 840 | 2 | 1078 | 17.08% | -5.42% | 0.55 | -411.97 |
| LONG_CONFIRMATION | 1134 | 588 | 118 | 470 | 0 | 539 | 20.07% | -4.54% | 0.63 | -200.42 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 151 | 9 | 142 | 13 | 192 | 5.96% | -9.26% | 0.34 | -104.82 |
| CURRENT_GATE_NO_CHASE | 276 | 117 | 10 | 107 | 9 | 149 | 8.55% | -7.40% | 0.48 | -64.96 |
| SHORT_CONTINUATION_BASE | 570 | 208 | 4 | 204 | 3 | 358 | 1.92% | -11.31% | 0.12 | -176.44 |
| SHORT_CONTINUATION_30_12 | 367 | 140 | 3 | 137 | 1 | 225 | 2.14% | -11.35% | 0.13 | -119.20 |
| SHORT_CONTINUATION_35_12 | 233 | 77 | 2 | 75 | 1 | 154 | 2.60% | -12.21% | 0.14 | -70.50 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 16 | 2 | 14 | 0 | 50 | 12.50% | -6.94% | 0.59 | -8.33 |
| LONG_FILTER_B_VOLUME_12 | 132 | 60 | 5 | 55 | 1 | 70 | 8.33% | -9.45% | 0.41 | -42.52 |
| LONG_FILTER_C_ADX_30 | 121 | 48 | 7 | 41 | 2 | 70 | 14.58% | -4.91% | 0.70 | -17.66 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 30 | 5 | 25 | 1 | 49 | 16.67% | -3.63% | 0.78 | -8.17 |
| LONG_FILTER_H_ALL_THREE | 67 | 24 | 4 | 20 | 0 | 42 | 16.67% | 0.45% | 1.04 | 0.81 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 42 | 6 | 36 | 0 | 52 | 14.29% | -4.91% | 0.70 | -15.48 |
| LENS_TREND_ALIGNMENT | 3184 | 1354 | 72 | 1282 | 3 | 1820 | 5.32% | -9.49% | 0.31 | -963.87 |
| LENS_MOMENTUM_VOLUME | 1211 | 544 | 40 | 504 | 1 | 660 | 7.35% | -8.52% | 0.41 | -347.50 |
| LENS_PULLBACK_ENTRY | 884 | 393 | 24 | 369 | 1 | 485 | 6.11% | -8.98% | 0.35 | -264.83 |
| LENS_BREAKOUT_CONFIRMATION | 1243 | 570 | 34 | 536 | 2 | 669 | 5.96% | -8.85% | 0.35 | -378.46 |
| LENS_EXHAUSTION_GUARD | 2099 | 895 | 51 | 844 | 2 | 1196 | 5.70% | -9.37% | 0.32 | -628.64 |
| LONG_CONFIRMATION | 1134 | 512 | 38 | 474 | 0 | 615 | 7.42% | -8.64% | 0.40 | -331.91 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 146 | 4 | 142 | 13 | 197 | 2.74% | -10.90% | 0.24 | -119.41 |
| CURRENT_GATE_NO_CHASE | 276 | 111 | 4 | 107 | 9 | 155 | 3.60% | -10.27% | 0.31 | -85.47 |
| SHORT_CONTINUATION_BASE | 570 | 205 | 1 | 204 | 3 | 361 | 0.49% | -12.39% | 0.05 | -190.45 |
| SHORT_CONTINUATION_30_12 | 367 | 138 | 1 | 137 | 1 | 227 | 0.72% | -12.30% | 0.07 | -127.29 |
| SHORT_CONTINUATION_35_12 | 233 | 75 | 0 | 75 | 1 | 156 | 0.00% | -14.64% | 0.00 | -82.33 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 14 | 0 | 14 | 0 | 52 | 0.00% | -19.20% | 0.00 | -20.16 |
| LONG_FILTER_B_VOLUME_12 | 132 | 58 | 3 | 55 | 1 | 72 | 5.17% | -9.91% | 0.40 | -43.10 |
| LONG_FILTER_C_ADX_30 | 121 | 44 | 3 | 41 | 2 | 74 | 6.82% | -9.12% | 0.49 | -30.08 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 28 | 3 | 25 | 1 | 51 | 10.71% | -4.17% | 0.77 | -8.75 |
| LONG_FILTER_H_ALL_THREE | 67 | 22 | 2 | 20 | 0 | 44 | 9.09% | -2.14% | 0.85 | -3.53 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 39 | 3 | 36 | 0 | 55 | 7.69% | -7.51% | 0.57 | -21.98 |
| LENS_TREND_ALIGNMENT | 3184 | 1308 | 22 | 1286 | 3 | 1866 | 1.68% | -12.11% | 0.15 | -1188.04 |
| LENS_MOMENTUM_VOLUME | 1211 | 519 | 14 | 505 | 1 | 685 | 2.70% | -11.63% | 0.23 | -452.70 |
| LENS_PULLBACK_ENTRY | 884 | 380 | 10 | 370 | 1 | 498 | 2.63% | -11.00% | 0.24 | -313.55 |
| LENS_BREAKOUT_CONFIRMATION | 1243 | 553 | 13 | 540 | 2 | 686 | 2.35% | -11.24% | 0.21 | -466.03 |
| LENS_EXHAUSTION_GUARD | 2099 | 863 | 17 | 846 | 2 | 1228 | 1.97% | -11.92% | 0.18 | -771.75 |
| LONG_CONFIRMATION | 1134 | 485 | 11 | 474 | 0 | 642 | 2.27% | -12.38% | 0.19 | -450.44 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 162 | 46 | 141 | 21 | 181 | 13 | -7.81% | 0.39 | -94.86 |
| CURRENT_GATE_NO_CHASE | 276 | 123 | 37 | 106 | 17 | 143 | 9 | -7.07% | 0.46 | -65.25 |
| SHORT_CONTINUATION_BASE | 570 | 224 | 56 | 203 | 21 | 342 | 3 | -9.54% | 0.19 | -160.23 |
| SHORT_CONTINUATION_30_12 | 367 | 151 | 37 | 136 | 15 | 214 | 1 | -9.08% | 0.24 | -102.79 |
| SHORT_CONTINUATION_35_12 | 233 | 84 | 25 | 75 | 9 | 147 | 1 | -10.64% | 0.19 | -67.02 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 15 | 7 | 14 | 1 | 51 | 0 | -17.16% | 0.04 | -19.30 |
| LONG_FILTER_B_VOLUME_12 | 132 | 68 | 23 | 55 | 13 | 62 | 1 | -5.68% | 0.60 | -28.96 |
| LONG_FILTER_C_ADX_30 | 121 | 54 | 24 | 41 | 13 | 64 | 2 | -5.12% | 0.65 | -20.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 35 | 18 | 25 | 10 | 44 | 1 | -1.26% | 0.91 | -3.30 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 17 | 20 | 9 | 37 | 0 | -0.55% | 0.95 | -1.19 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 46 | 19 | 36 | 10 | 48 | 0 | -3.27% | 0.78 | -11.28 |
| LENS_TREND_ALIGNMENT | 3184 | 1496 | 493 | 1273 | 223 | 1678 | 3 | -7.81% | 0.37 | -876.48 |
| LENS_MOMENTUM_VOLUME | 1211 | 599 | 200 | 501 | 98 | 605 | 1 | -6.32% | 0.51 | -284.03 |
| LENS_PULLBACK_ENTRY | 884 | 418 | 127 | 363 | 55 | 460 | 1 | -7.67% | 0.40 | -240.31 |
| LENS_BREAKOUT_CONFIRMATION | 1243 | 645 | 244 | 528 | 117 | 594 | 2 | -6.52% | 0.45 | -315.23 |
| LENS_EXHAUSTION_GUARD | 2099 | 981 | 308 | 838 | 143 | 1110 | 2 | -7.48% | 0.41 | -550.50 |
| LONG_CONFIRMATION | 1134 | 570 | 185 | 468 | 102 | 557 | 0 | -5.96% | 0.54 | -254.98 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

## Chronologinis Walk-Forward 60/20/20

- Statusas: READY; laikotarpis: 2026-12-19T19:46:39.490381+00:00 – 2027-01-02T13:08:44.360775+00:00
- Train pabaiga: 2026-12-28T04:33:11.056966+00:00; validation pabaiga: 2026-12-30T19:46:48.496516+00:00
- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.
| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | TRAIN | 272 | 122 | 135 | 13.93% | -5.94% | 0.50 | -54.35 |
| CURRENT_GATE | VALIDATION | 77 | 35 | 42 | 11.43% | -12.60% | 0.18 | -33.07 |
| CURRENT_GATE | HOLDOUT | 9 | 4 | 5 | 0.00% | -9.95% | 0.00 | -2.98 |
| CURRENT_GATE_NO_CHASE | TRAIN | 197 | 85 | 102 | 16.47% | -3.89% | 0.67 | -24.77 |
| CURRENT_GATE_NO_CHASE | VALIDATION | 71 | 33 | 38 | 9.09% | -13.35% | 0.17 | -33.04 |
| CURRENT_GATE_NO_CHASE | HOLDOUT | 8 | 4 | 4 | 0.00% | -9.95% | 0.00 | -2.98 |
| SHORT_CONTINUATION_BASE | TRAIN | 192 | 85 | 98 | 8.24% | -9.45% | 0.15 | -60.25 |
| SHORT_CONTINUATION_BASE | VALIDATION | 212 | 87 | 125 | 11.49% | -9.66% | 0.16 | -63.04 |
| SHORT_CONTINUATION_BASE | HOLDOUT | 166 | 49 | 117 | 8.16% | -9.15% | 0.31 | -33.64 |
| SHORT_CONTINUATION_30_12 | TRAIN | 118 | 57 | 56 | 8.77% | -8.57% | 0.19 | -36.62 |
| SHORT_CONTINUATION_30_12 | VALIDATION | 140 | 60 | 80 | 11.67% | -10.04% | 0.17 | -45.20 |
| SHORT_CONTINUATION_30_12 | HOLDOUT | 109 | 32 | 77 | 9.38% | -7.69% | 0.43 | -18.46 |
| SHORT_CONTINUATION_35_12 | TRAIN | 59 | 26 | 29 | 7.69% | -11.61% | 0.05 | -22.64 |
| SHORT_CONTINUATION_35_12 | VALIDATION | 85 | 33 | 52 | 15.15% | -10.63% | 0.22 | -26.31 |
| SHORT_CONTINUATION_35_12 | HOLDOUT | 89 | 23 | 66 | 8.70% | -9.02% | 0.30 | -15.56 |
| SHORT_MIXED_CONTINUATION | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | TRAIN | 21 | 7 | 13 | 0.00% | -21.60% | 0.00 | -11.34 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | VALIDATION | 18 | 2 | 16 | 0.00% | -12.56% | 0.00 | -1.88 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | HOLDOUT | 27 | 6 | 21 | 16.67% | -13.51% | 0.12 | -6.08 |
| LONG_FILTER_B_VOLUME_12 | TRAIN | 105 | 57 | 46 | 17.54% | -3.46% | 0.71 | -14.79 |
| LONG_FILTER_B_VOLUME_12 | VALIDATION | 26 | 10 | 16 | 30.00% | -12.96% | 0.41 | -9.72 |
| LONG_FILTER_B_VOLUME_12 | HOLDOUT | 1 | 0 | 1 | — | — | — | — |
| LONG_FILTER_C_ADX_30 | TRAIN | 98 | 45 | 50 | 24.44% | -2.06% | 0.84 | -6.94 |
| LONG_FILTER_C_ADX_30 | VALIDATION | 21 | 8 | 13 | 25.00% | -15.58% | 0.22 | -9.35 |
| LONG_FILTER_C_ADX_30 | HOLDOUT | 2 | 0 | 2 | — | — | — | — |
| LONG_FILTER_E_VOLUME_ADX | TRAIN | 63 | 28 | 33 | 28.57% | 3.82% | 1.34 | 8.03 |
| LONG_FILTER_E_VOLUME_ADX | VALIDATION | 17 | 6 | 11 | 33.33% | -15.28% | 0.28 | -6.88 |
| LONG_FILTER_E_VOLUME_ADX | HOLDOUT | 1 | 0 | 1 | — | — | — | — |
| LONG_FILTER_H_ALL_THREE | TRAIN | 53 | 24 | 28 | 29.17% | 1.63% | 1.18 | 2.93 |
| LONG_FILTER_H_ALL_THREE | VALIDATION | 13 | 5 | 8 | 40.00% | -10.98% | 0.39 | -4.12 |
| LONG_FILTER_H_ALL_THREE | HOLDOUT | 1 | 0 | 1 | — | — | — | — |
| LONG_NO_CHASE_VOLUME_12 | TRAIN | 70 | 36 | 33 | 22.22% | 1.34% | 1.12 | 3.62 |
| LONG_NO_CHASE_VOLUME_12 | VALIDATION | 24 | 9 | 15 | 22.22% | -15.47% | 0.36 | -10.44 |
| LONG_NO_CHASE_VOLUME_12 | HOLDOUT | 1 | 0 | 1 | — | — | — | — |
| LENS_TREND_ALIGNMENT | TRAIN | 1899 | 907 | 975 | 13.56% | -8.01% | 0.32 | -545.16 |
| LENS_TREND_ALIGNMENT | VALIDATION | 616 | 272 | 342 | 15.44% | -8.47% | 0.36 | -172.86 |
| LENS_TREND_ALIGNMENT | HOLDOUT | 669 | 298 | 363 | 17.79% | -6.56% | 0.49 | -146.62 |
| LENS_MOMENTUM_VOLUME | TRAIN | 730 | 386 | 336 | 13.47% | -7.28% | 0.41 | -210.81 |
| LENS_MOMENTUM_VOLUME | VALIDATION | 208 | 88 | 118 | 23.86% | -4.55% | 0.67 | -30.04 |
| LENS_MOMENTUM_VOLUME | HOLDOUT | 273 | 119 | 151 | 21.01% | -3.36% | 0.75 | -29.96 |
| LENS_PULLBACK_ENTRY | TRAIN | 550 | 261 | 285 | 14.56% | -8.22% | 0.31 | -160.97 |
| LENS_PULLBACK_ENTRY | VALIDATION | 158 | 69 | 89 | 8.70% | -9.54% | 0.30 | -49.35 |
| LENS_PULLBACK_ENTRY | HOLDOUT | 176 | 84 | 90 | 13.10% | -2.99% | 0.78 | -18.82 |
| LENS_BREAKOUT_CONFIRMATION | TRAIN | 709 | 398 | 293 | 15.58% | -7.15% | 0.36 | -213.47 |
| LENS_BREAKOUT_CONFIRMATION | VALIDATION | 237 | 98 | 139 | 22.45% | -7.79% | 0.44 | -57.23 |
| LENS_BREAKOUT_CONFIRMATION | HOLDOUT | 297 | 140 | 154 | 20.71% | -4.55% | 0.64 | -47.83 |
| LENS_EXHAUSTION_GUARD | TRAIN | 1275 | 610 | 658 | 14.92% | -7.76% | 0.35 | -354.81 |
| LENS_EXHAUSTION_GUARD | VALIDATION | 410 | 174 | 234 | 12.64% | -8.21% | 0.40 | -107.17 |
| LENS_EXHAUSTION_GUARD | HOLDOUT | 414 | 190 | 221 | 15.26% | -5.49% | 0.59 | -78.28 |
| LONG_CONFIRMATION | TRAIN | 745 | 388 | 355 | 18.04% | -5.69% | 0.51 | -165.52 |
| LONG_CONFIRMATION | VALIDATION | 147 | 57 | 85 | 22.81% | -5.95% | 0.67 | -25.43 |
| LONG_CONFIRMATION | HOLDOUT | 242 | 121 | 119 | 14.88% | -6.53% | 0.54 | -59.23 |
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
