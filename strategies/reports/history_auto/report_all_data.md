# PAPER Strategy Lab v1.3 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- Snapshot įrašai: 361,691; simboliai: 717
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2026-12-30T23:13:36.937188+00:00
- Atrinkti BUY/SELL kandidatai: 9,256; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 357 | 173 | 32 | 141 | 13 | 169 | 18.50% | -4.81% | 0.60 | -62.37 |
| CURRENT_GATE_NO_CHASE | 276 | 135 | 29 | 106 | 9 | 131 | 21.48% | -3.67% | 0.69 | -37.18 |
| SHORT_CONTINUATION_BASE | 418 | 187 | 19 | 168 | 3 | 227 | 10.16% | -7.07% | 0.36 | -99.17 |
| SHORT_CONTINUATION_30_12 | 266 | 127 | 14 | 113 | 1 | 137 | 11.02% | -6.79% | 0.39 | -64.68 |
| SHORT_CONTINUATION_35_12 | 149 | 68 | 11 | 57 | 1 | 79 | 16.18% | -5.59% | 0.53 | -28.51 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 39 | 11 | 2 | 9 | 0 | 28 | 18.18% | -8.96% | 0.44 | -7.39 |
| LONG_FILTER_B_VOLUME_12 | 132 | 75 | 20 | 55 | 1 | 55 | 26.67% | -2.45% | 0.81 | -13.75 |
| LONG_FILTER_C_ADX_30 | 121 | 61 | 20 | 41 | 2 | 57 | 32.79% | -0.16% | 0.99 | -0.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 39 | 14 | 25 | 1 | 40 | 35.90% | 1.06% | 1.08 | 3.09 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 9 | 20 | 0 | 37 | 31.03% | 1.56% | 1.15 | 3.40 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 52 | 16 | 36 | 0 | 42 | 30.77% | -1.10% | 0.92 | -4.30 |
| LENS_TREND_ALIGNMENT | 2544 | 1217 | 172 | 1045 | 3 | 1318 | 14.13% | -6.50% | 0.46 | -593.56 |
| LENS_MOMENTUM_VOLUME | 949 | 511 | 98 | 413 | 1 | 432 | 19.18% | -4.47% | 0.63 | -171.38 |
| LENS_PULLBACK_ENTRY | 719 | 352 | 50 | 302 | 1 | 363 | 14.20% | -6.55% | 0.46 | -173.00 |
| LENS_BREAKOUT_CONFIRMATION | 957 | 510 | 90 | 420 | 2 | 440 | 17.65% | -4.53% | 0.60 | -173.37 |
| LENS_EXHAUSTION_GUARD | 1710 | 819 | 125 | 694 | 2 | 885 | 15.26% | -6.14% | 0.49 | -377.42 |
| LONG_CONFIRMATION | 898 | 457 | 89 | 368 | 0 | 435 | 19.47% | -4.67% | 0.62 | -160.04 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 357 | 151 | 9 | 142 | 13 | 191 | 5.96% | -9.26% | 0.34 | -104.82 |
| CURRENT_GATE_NO_CHASE | 276 | 117 | 10 | 107 | 9 | 149 | 8.55% | -7.40% | 0.48 | -64.96 |
| SHORT_CONTINUATION_BASE | 418 | 173 | 2 | 171 | 3 | 241 | 1.16% | -11.55% | 0.07 | -149.91 |
| SHORT_CONTINUATION_30_12 | 266 | 116 | 1 | 115 | 1 | 148 | 0.86% | -12.00% | 0.05 | -104.44 |
| SHORT_CONTINUATION_35_12 | 149 | 59 | 1 | 58 | 1 | 88 | 1.69% | -12.92% | 0.09 | -57.17 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 39 | 10 | 1 | 9 | 0 | 29 | 10.00% | -9.74% | 0.45 | -7.31 |
| LONG_FILTER_B_VOLUME_12 | 132 | 60 | 5 | 55 | 1 | 70 | 8.33% | -9.45% | 0.41 | -42.52 |
| LONG_FILTER_C_ADX_30 | 121 | 48 | 7 | 41 | 2 | 70 | 14.58% | -4.91% | 0.70 | -17.66 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 30 | 5 | 25 | 1 | 49 | 16.67% | -3.63% | 0.78 | -8.17 |
| LONG_FILTER_H_ALL_THREE | 67 | 24 | 4 | 20 | 0 | 42 | 16.67% | 0.45% | 1.04 | 0.81 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 42 | 6 | 36 | 0 | 52 | 14.29% | -4.91% | 0.70 | -15.48 |
| LENS_TREND_ALIGNMENT | 2544 | 1101 | 49 | 1052 | 3 | 1434 | 4.45% | -10.01% | 0.26 | -826.97 |
| LENS_MOMENTUM_VOLUME | 949 | 445 | 28 | 417 | 1 | 498 | 6.29% | -9.09% | 0.35 | -303.32 |
| LENS_PULLBACK_ENTRY | 719 | 320 | 16 | 304 | 1 | 395 | 5.00% | -9.62% | 0.29 | -230.88 |
| LENS_BREAKOUT_CONFIRMATION | 957 | 451 | 25 | 426 | 2 | 499 | 5.54% | -8.83% | 0.33 | -298.67 |
| LENS_EXHAUSTION_GUARD | 1710 | 731 | 34 | 697 | 2 | 973 | 4.65% | -10.03% | 0.27 | -549.90 |
| LONG_CONFIRMATION | 898 | 401 | 30 | 371 | 0 | 491 | 7.48% | -8.30% | 0.42 | -249.52 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 357 | 146 | 4 | 142 | 13 | 196 | 2.74% | -10.90% | 0.24 | -119.41 |
| CURRENT_GATE_NO_CHASE | 276 | 111 | 4 | 107 | 9 | 155 | 3.60% | -10.27% | 0.31 | -85.47 |
| SHORT_CONTINUATION_BASE | 418 | 171 | 0 | 171 | 3 | 243 | 0.00% | -12.61% | 0.00 | -161.74 |
| SHORT_CONTINUATION_30_12 | 266 | 115 | 0 | 115 | 1 | 149 | 0.00% | -12.80% | 0.00 | -110.36 |
| SHORT_CONTINUATION_35_12 | 149 | 58 | 0 | 58 | 1 | 89 | 0.00% | -14.50% | 0.00 | -63.09 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 39 | 9 | 0 | 9 | 0 | 30 | 0.00% | -19.59% | 0.00 | -13.22 |
| LONG_FILTER_B_VOLUME_12 | 132 | 58 | 3 | 55 | 1 | 72 | 5.17% | -9.91% | 0.40 | -43.10 |
| LONG_FILTER_C_ADX_30 | 121 | 44 | 3 | 41 | 2 | 74 | 6.82% | -9.12% | 0.49 | -30.08 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 28 | 3 | 25 | 1 | 51 | 10.71% | -4.17% | 0.77 | -8.75 |
| LONG_FILTER_H_ALL_THREE | 67 | 22 | 2 | 20 | 0 | 44 | 9.09% | -2.14% | 0.85 | -3.53 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 39 | 3 | 36 | 0 | 55 | 7.69% | -7.51% | 0.57 | -21.98 |
| LENS_TREND_ALIGNMENT | 2544 | 1067 | 12 | 1055 | 3 | 1468 | 1.12% | -12.60% | 0.10 | -1008.34 |
| LENS_MOMENTUM_VOLUME | 949 | 427 | 9 | 418 | 1 | 516 | 2.11% | -12.05% | 0.18 | -385.85 |
| LENS_PULLBACK_ENTRY | 719 | 310 | 6 | 304 | 1 | 405 | 1.94% | -11.51% | 0.18 | -267.55 |
| LENS_BREAKOUT_CONFIRMATION | 957 | 438 | 9 | 429 | 2 | 512 | 2.05% | -11.24% | 0.19 | -369.35 |
| LENS_EXHAUSTION_GUARD | 1710 | 708 | 10 | 698 | 2 | 996 | 1.41% | -12.37% | 0.13 | -656.71 |
| LONG_CONFIRMATION | 898 | 380 | 9 | 371 | 0 | 512 | 2.37% | -11.93% | 0.20 | -340.04 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 357 | 162 | 44 | 141 | 21 | 180 | 13 | -7.81% | 0.39 | -94.86 |
| CURRENT_GATE_NO_CHASE | 276 | 123 | 35 | 106 | 17 | 143 | 9 | -7.07% | 0.46 | -65.25 |
| SHORT_CONTINUATION_BASE | 418 | 187 | 42 | 170 | 17 | 227 | 3 | -9.76% | 0.14 | -136.84 |
| SHORT_CONTINUATION_30_12 | 266 | 126 | 28 | 114 | 12 | 138 | 1 | -9.53% | 0.17 | -90.02 |
| SHORT_CONTINUATION_35_12 | 149 | 65 | 19 | 58 | 7 | 82 | 1 | -11.17% | 0.14 | -54.47 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 39 | 9 | 2 | 9 | 0 | 30 | 0 | -19.59% | 0.00 | -13.22 |
| LONG_FILTER_B_VOLUME_12 | 132 | 68 | 22 | 55 | 13 | 62 | 1 | -5.68% | 0.60 | -28.96 |
| LONG_FILTER_C_ADX_30 | 121 | 54 | 23 | 41 | 13 | 64 | 2 | -5.12% | 0.65 | -20.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 35 | 17 | 25 | 10 | 44 | 1 | -1.26% | 0.91 | -3.30 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 16 | 20 | 9 | 37 | 0 | -0.55% | 0.95 | -1.19 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 46 | 18 | 36 | 10 | 48 | 0 | -3.27% | 0.78 | -11.28 |
| LENS_TREND_ALIGNMENT | 2544 | 1214 | 360 | 1044 | 170 | 1321 | 3 | -8.18% | 0.33 | -744.75 |
| LENS_MOMENTUM_VOLUME | 949 | 488 | 139 | 415 | 73 | 455 | 1 | -7.13% | 0.44 | -260.84 |
| LENS_PULLBACK_ENTRY | 719 | 342 | 102 | 298 | 44 | 373 | 1 | -8.87% | 0.29 | -227.51 |
| LENS_BREAKOUT_CONFIRMATION | 957 | 508 | 172 | 420 | 88 | 442 | 2 | -7.08% | 0.39 | -269.75 |
| LENS_EXHAUSTION_GUARD | 1710 | 805 | 245 | 691 | 114 | 899 | 2 | -8.00% | 0.35 | -483.06 |
| LONG_CONFIRMATION | 898 | 449 | 151 | 365 | 84 | 443 | 0 | -5.81% | 0.54 | -195.75 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

## Chronologinis Walk-Forward 60/20/20

- Statusas: READY; laikotarpis: 2026-12-19T19:46:39.490381+00:00 – 2026-12-30T23:13:36.833196+00:00
- Train pabaiga: 2026-12-26T18:31:26.110819+00:00; validation pabaiga: 2026-12-28T10:18:38.150933+00:00
- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.
| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | TRAIN | 239 | 110 | 114 | 13.64% | -5.56% | 0.53 | -45.84 |
| CURRENT_GATE | VALIDATION | 49 | 15 | 34 | 20.00% | -8.94% | 0.26 | -10.05 |
| CURRENT_GATE | HOLDOUT | 69 | 36 | 33 | 8.33% | -13.03% | 0.16 | -35.18 |
| CURRENT_GATE_NO_CHASE | TRAIN | 167 | 75 | 82 | 16.00% | -3.56% | 0.70 | -20.04 |
| CURRENT_GATE_NO_CHASE | VALIDATION | 45 | 13 | 32 | 23.08% | -6.42% | 0.36 | -6.26 |
| CURRENT_GATE_NO_CHASE | HOLDOUT | 64 | 34 | 30 | 5.88% | -13.79% | 0.14 | -35.15 |
| SHORT_CONTINUATION_BASE | TRAIN | 103 | 55 | 43 | 5.45% | -10.17% | 0.14 | -41.95 |
| SHORT_CONTINUATION_BASE | VALIDATION | 182 | 40 | 137 | 22.50% | -6.56% | 0.30 | -19.68 |
| SHORT_CONTINUATION_BASE | HOLDOUT | 133 | 73 | 60 | 2.74% | -11.30% | 0.07 | -61.87 |
| SHORT_CONTINUATION_30_12 | TRAIN | 63 | 38 | 23 | 7.89% | -8.75% | 0.21 | -24.95 |
| SHORT_CONTINUATION_30_12 | VALIDATION | 120 | 28 | 87 | 17.86% | -7.27% | 0.25 | -15.26 |
| SHORT_CONTINUATION_30_12 | HOLDOUT | 83 | 46 | 37 | 2.17% | -11.90% | 0.07 | -41.05 |
| SHORT_CONTINUATION_35_12 | TRAIN | 28 | 15 | 12 | 6.67% | -12.96% | 0.05 | -14.57 |
| SHORT_CONTINUATION_35_12 | VALIDATION | 75 | 17 | 55 | 17.65% | -8.44% | 0.20 | -10.75 |
| SHORT_CONTINUATION_35_12 | HOLDOUT | 46 | 23 | 23 | 4.35% | -13.03% | 0.13 | -22.47 |
| SHORT_MIXED_CONTINUATION | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | TRAIN | 8 | 4 | 4 | 0.00% | -23.97% | 0.00 | -7.19 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | VALIDATION | 29 | 4 | 25 | 0.00% | -17.40% | 0.00 | -5.22 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | HOLDOUT | 2 | 0 | 2 | — | — | — | — |
| LONG_FILTER_B_VOLUME_12 | TRAIN | 96 | 50 | 44 | 18.00% | -1.74% | 0.84 | -6.53 |
| LONG_FILTER_B_VOLUME_12 | VALIDATION | 11 | 7 | 4 | 14.29% | -15.73% | 0.09 | -8.26 |
| LONG_FILTER_B_VOLUME_12 | HOLDOUT | 25 | 10 | 15 | 30.00% | -13.84% | 0.39 | -10.38 |
| LONG_FILTER_C_ADX_30 | TRAIN | 87 | 40 | 44 | 25.00% | -0.29% | 0.98 | -0.87 |
| LONG_FILTER_C_ADX_30 | VALIDATION | 12 | 5 | 7 | 20.00% | -16.20% | 0.12 | -6.08 |
| LONG_FILTER_C_ADX_30 | HOLDOUT | 22 | 9 | 13 | 22.22% | -20.45% | 0.16 | -13.80 |
| LONG_FILTER_E_VOLUME_ADX | TRAIN | 56 | 23 | 31 | 30.43% | 8.18% | 1.84 | 14.10 |
| LONG_FILTER_E_VOLUME_ADX | VALIDATION | 8 | 5 | 3 | 20.00% | -16.20% | 0.12 | -6.08 |
| LONG_FILTER_E_VOLUME_ADX | HOLDOUT | 17 | 7 | 10 | 28.57% | -21.58% | 0.19 | -11.33 |
| LONG_FILTER_H_ALL_THREE | TRAIN | 49 | 21 | 27 | 28.57% | 2.11% | 1.22 | 3.32 |
| LONG_FILTER_H_ALL_THREE | VALIDATION | 5 | 3 | 2 | 33.33% | -1.72% | 0.69 | -0.39 |
| LONG_FILTER_H_ALL_THREE | HOLDOUT | 13 | 5 | 8 | 40.00% | -10.98% | 0.39 | -4.12 |
| LONG_NO_CHASE_VOLUME_12 | TRAIN | 63 | 31 | 31 | 22.58% | 3.48% | 1.33 | 8.09 |
| LONG_NO_CHASE_VOLUME_12 | VALIDATION | 9 | 5 | 4 | 20.00% | -11.91% | 0.16 | -4.47 |
| LONG_NO_CHASE_VOLUME_12 | HOLDOUT | 23 | 9 | 14 | 22.22% | -16.46% | 0.35 | -11.11 |
| LENS_TREND_ALIGNMENT | TRAIN | 1508 | 766 | 727 | 12.40% | -8.00% | 0.32 | -459.80 |
| LENS_TREND_ALIGNMENT | VALIDATION | 533 | 147 | 383 | 25.17% | -5.90% | 0.45 | -65.00 |
| LENS_TREND_ALIGNMENT | HOLDOUT | 503 | 259 | 242 | 13.90% | -9.30% | 0.32 | -180.73 |
| LENS_MOMENTUM_VOLUME | TRAIN | 603 | 329 | 270 | 12.77% | -6.88% | 0.43 | -169.65 |
| LENS_MOMENTUM_VOLUME | VALIDATION | 175 | 59 | 115 | 20.34% | -9.10% | 0.34 | -40.27 |
| LENS_MOMENTUM_VOLUME | HOLDOUT | 171 | 86 | 83 | 22.09% | -5.74% | 0.61 | -37.02 |
| LENS_PULLBACK_ENTRY | TRAIN | 446 | 218 | 220 | 12.84% | -8.45% | 0.31 | -138.19 |
| LENS_PULLBACK_ENTRY | VALIDATION | 135 | 41 | 93 | 21.95% | -7.22% | 0.32 | -22.19 |
| LENS_PULLBACK_ENTRY | HOLDOUT | 138 | 73 | 65 | 6.85% | -10.89% | 0.24 | -59.62 |
| LENS_BREAKOUT_CONFIRMATION | TRAIN | 553 | 337 | 212 | 15.43% | -7.28% | 0.36 | -183.97 |
| LENS_BREAKOUT_CONFIRMATION | VALIDATION | 234 | 70 | 162 | 22.86% | -4.81% | 0.53 | -25.23 |
| LENS_BREAKOUT_CONFIRMATION | HOLDOUT | 170 | 86 | 81 | 20.93% | -7.91% | 0.44 | -51.00 |
| LENS_EXHAUSTION_GUARD | TRAIN | 1017 | 509 | 495 | 14.54% | -7.39% | 0.37 | -282.16 |
| LENS_EXHAUSTION_GUARD | VALIDATION | 344 | 100 | 242 | 20.00% | -7.72% | 0.36 | -57.92 |
| LENS_EXHAUSTION_GUARD | HOLDOUT | 349 | 170 | 178 | 10.00% | -9.57% | 0.33 | -122.06 |
| LONG_CONFIRMATION | TRAIN | 668 | 348 | 318 | 18.39% | -4.73% | 0.57 | -123.56 |
| LONG_CONFIRMATION | VALIDATION | 81 | 39 | 42 | 15.38% | -12.19% | 0.24 | -35.65 |
| LONG_CONFIRMATION | HOLDOUT | 149 | 58 | 87 | 22.41% | -7.03% | 0.63 | -30.58 |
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
