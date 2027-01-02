# PAPER Strategy Lab v1.3 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- Snapshot įrašai: 455,719; simboliai: 717
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2027-01-02T19:28:08.011727+00:00
- Atrinkti BUY/SELL kandidatai: 12,112; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 362 | 177 | 35 | 142 | 13 | 169 | 19.77% | -4.13% | 0.65 | -54.86 |
| CURRENT_GATE_NO_CHASE | 276 | 137 | 31 | 106 | 9 | 129 | 22.63% | -3.05% | 0.74 | -31.34 |
| SHORT_CONTINUATION_BASE | 641 | 269 | 24 | 245 | 3 | 368 | 8.92% | -8.24% | 0.30 | -166.22 |
| SHORT_CONTINUATION_30_12 | 421 | 187 | 19 | 168 | 1 | 232 | 10.16% | -7.73% | 0.34 | -108.38 |
| SHORT_CONTINUATION_35_12 | 268 | 112 | 15 | 97 | 1 | 154 | 13.39% | -7.00% | 0.43 | -58.82 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 71 | 25 | 6 | 19 | 0 | 46 | 24.00% | -4.36% | 0.68 | -8.17 |
| LONG_FILTER_B_VOLUME_12 | 132 | 76 | 21 | 55 | 1 | 54 | 27.63% | -1.90% | 0.85 | -10.84 |
| LONG_FILTER_C_ADX_30 | 121 | 63 | 22 | 41 | 2 | 55 | 34.92% | 1.08% | 1.09 | 5.10 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 40 | 15 | 25 | 1 | 39 | 37.50% | 2.00% | 1.16 | 6.01 |
| LONG_FILTER_H_ALL_THREE | 67 | 30 | 10 | 20 | 0 | 36 | 33.33% | 2.81% | 1.28 | 6.31 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 53 | 17 | 36 | 0 | 41 | 32.08% | -0.35% | 0.97 | -1.39 |
| LENS_TREND_ALIGNMENT | 3304 | 1605 | 257 | 1348 | 3 | 1689 | 16.01% | -5.74% | 0.52 | -691.24 |
| LENS_MOMENTUM_VOLUME | 1273 | 679 | 142 | 537 | 1 | 587 | 20.91% | -3.79% | 0.68 | -193.05 |
| LENS_PULLBACK_ENTRY | 921 | 453 | 70 | 383 | 1 | 464 | 15.45% | -6.27% | 0.49 | -212.92 |
| LENS_BREAKOUT_CONFIRMATION | 1296 | 696 | 133 | 563 | 2 | 594 | 19.11% | -3.95% | 0.65 | -206.20 |
| LENS_EXHAUSTION_GUARD | 2186 | 1068 | 178 | 890 | 2 | 1111 | 16.67% | -5.63% | 0.54 | -450.83 |
| LONG_CONFIRMATION | 1141 | 593 | 122 | 471 | 0 | 541 | 20.57% | -4.31% | 0.65 | -191.80 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 362 | 152 | 9 | 143 | 13 | 194 | 5.92% | -9.30% | 0.33 | -106.06 |
| CURRENT_GATE_NO_CHASE | 276 | 117 | 10 | 107 | 9 | 149 | 8.55% | -7.40% | 0.48 | -64.96 |
| SHORT_CONTINUATION_BASE | 641 | 252 | 4 | 248 | 3 | 385 | 1.59% | -11.63% | 0.10 | -219.71 |
| SHORT_CONTINUATION_30_12 | 421 | 173 | 3 | 170 | 1 | 246 | 1.73% | -11.63% | 0.11 | -150.90 |
| SHORT_CONTINUATION_35_12 | 268 | 100 | 2 | 98 | 1 | 166 | 2.00% | -12.43% | 0.11 | -93.24 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 71 | 21 | 2 | 19 | 0 | 50 | 9.52% | -8.79% | 0.46 | -13.84 |
| LONG_FILTER_B_VOLUME_12 | 132 | 60 | 5 | 55 | 1 | 70 | 8.33% | -9.45% | 0.41 | -42.52 |
| LONG_FILTER_C_ADX_30 | 121 | 48 | 7 | 41 | 2 | 70 | 14.58% | -4.91% | 0.70 | -17.66 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 30 | 5 | 25 | 1 | 49 | 16.67% | -3.63% | 0.78 | -8.17 |
| LONG_FILTER_H_ALL_THREE | 67 | 24 | 4 | 20 | 0 | 42 | 16.67% | 0.45% | 1.04 | 0.81 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 42 | 6 | 36 | 0 | 52 | 14.29% | -4.91% | 0.70 | -15.48 |
| LENS_TREND_ALIGNMENT | 3304 | 1430 | 74 | 1356 | 3 | 1864 | 5.17% | -9.60% | 0.30 | -1029.45 |
| LENS_MOMENTUM_VOLUME | 1273 | 583 | 41 | 542 | 1 | 683 | 7.03% | -8.72% | 0.39 | -381.18 |
| LENS_PULLBACK_ENTRY | 921 | 410 | 25 | 385 | 1 | 507 | 6.10% | -8.97% | 0.35 | -275.89 |
| LENS_BREAKOUT_CONFIRMATION | 1296 | 606 | 34 | 572 | 2 | 684 | 5.61% | -9.07% | 0.33 | -412.24 |
| LENS_EXHAUSTION_GUARD | 2186 | 947 | 53 | 894 | 2 | 1232 | 5.60% | -9.44% | 0.32 | -670.24 |
| LONG_CONFIRMATION | 1141 | 515 | 40 | 475 | 0 | 619 | 7.77% | -8.37% | 0.42 | -323.12 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 362 | 147 | 4 | 143 | 13 | 199 | 2.72% | -10.94% | 0.24 | -120.65 |
| CURRENT_GATE_NO_CHASE | 276 | 111 | 4 | 107 | 9 | 155 | 3.60% | -10.27% | 0.31 | -85.47 |
| SHORT_CONTINUATION_BASE | 641 | 249 | 1 | 248 | 3 | 388 | 0.40% | -12.51% | 0.04 | -233.72 |
| SHORT_CONTINUATION_30_12 | 421 | 171 | 1 | 170 | 1 | 248 | 0.58% | -12.40% | 0.06 | -158.98 |
| SHORT_CONTINUATION_35_12 | 268 | 98 | 0 | 98 | 1 | 168 | 0.00% | -14.30% | 0.00 | -105.07 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 71 | 19 | 0 | 19 | 0 | 52 | 0.00% | -18.02% | 0.00 | -25.68 |
| LONG_FILTER_B_VOLUME_12 | 132 | 58 | 3 | 55 | 1 | 72 | 5.17% | -9.91% | 0.40 | -43.10 |
| LONG_FILTER_C_ADX_30 | 121 | 44 | 3 | 41 | 2 | 74 | 6.82% | -9.12% | 0.49 | -30.08 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 28 | 3 | 25 | 1 | 51 | 10.71% | -4.17% | 0.77 | -8.75 |
| LONG_FILTER_H_ALL_THREE | 67 | 22 | 2 | 20 | 0 | 44 | 9.09% | -2.14% | 0.85 | -3.53 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 39 | 3 | 36 | 0 | 55 | 7.69% | -7.51% | 0.57 | -21.98 |
| LENS_TREND_ALIGNMENT | 3304 | 1383 | 22 | 1361 | 3 | 1911 | 1.59% | -12.23% | 0.14 | -1268.11 |
| LENS_MOMENTUM_VOLUME | 1273 | 558 | 14 | 544 | 1 | 708 | 2.51% | -11.83% | 0.21 | -494.95 |
| LENS_PULLBACK_ENTRY | 921 | 397 | 10 | 387 | 1 | 520 | 2.52% | -11.19% | 0.22 | -333.18 |
| LENS_BREAKOUT_CONFIRMATION | 1296 | 589 | 13 | 576 | 2 | 701 | 2.21% | -11.31% | 0.20 | -499.81 |
| LENS_EXHAUSTION_GUARD | 2186 | 914 | 17 | 897 | 2 | 1265 | 1.86% | -12.08% | 0.17 | -827.85 |
| LONG_CONFIRMATION | 1141 | 487 | 11 | 476 | 0 | 647 | 2.26% | -12.49% | 0.19 | -456.14 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 362 | 163 | 46 | 142 | 21 | 183 | 13 | -7.86% | 0.39 | -96.10 |
| CURRENT_GATE_NO_CHASE | 276 | 123 | 37 | 106 | 17 | 143 | 9 | -7.07% | 0.46 | -65.25 |
| SHORT_CONTINUATION_BASE | 641 | 272 | 67 | 247 | 25 | 365 | 3 | -9.79% | 0.17 | -199.65 |
| SHORT_CONTINUATION_30_12 | 421 | 187 | 46 | 169 | 18 | 232 | 1 | -9.44% | 0.20 | -132.40 |
| SHORT_CONTINUATION_35_12 | 268 | 108 | 30 | 98 | 10 | 158 | 1 | -11.02% | 0.15 | -89.27 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 71 | 20 | 7 | 19 | 1 | 51 | 0 | -16.55% | 0.03 | -24.82 |
| LONG_FILTER_B_VOLUME_12 | 132 | 68 | 23 | 55 | 13 | 62 | 1 | -5.68% | 0.60 | -28.96 |
| LONG_FILTER_C_ADX_30 | 121 | 54 | 24 | 41 | 13 | 64 | 2 | -5.12% | 0.65 | -20.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 35 | 18 | 25 | 10 | 44 | 1 | -1.26% | 0.91 | -3.30 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 17 | 20 | 9 | 37 | 0 | -0.55% | 0.95 | -1.19 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 46 | 19 | 36 | 10 | 48 | 0 | -3.27% | 0.78 | -11.28 |
| LENS_TREND_ALIGNMENT | 3304 | 1577 | 508 | 1346 | 231 | 1717 | 3 | -7.93% | 0.36 | -938.11 |
| LENS_MOMENTUM_VOLUME | 1273 | 639 | 204 | 538 | 101 | 627 | 1 | -6.58% | 0.49 | -315.38 |
| LENS_PULLBACK_ENTRY | 921 | 436 | 130 | 379 | 57 | 481 | 1 | -7.70% | 0.40 | -251.78 |
| LENS_BREAKOUT_CONFIRMATION | 1296 | 684 | 248 | 564 | 120 | 606 | 2 | -6.71% | 0.43 | -343.99 |
| LENS_EXHAUSTION_GUARD | 2186 | 1035 | 316 | 888 | 147 | 1144 | 2 | -7.66% | 0.39 | -594.96 |
| LONG_CONFIRMATION | 1141 | 573 | 188 | 469 | 104 | 561 | 0 | -5.85% | 0.55 | -251.46 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

## Chronologinis Walk-Forward 60/20/20

- Statusas: READY; laikotarpis: 2026-12-19T19:46:39.490381+00:00 – 2027-01-02T19:26:41.885188+00:00
- Train pabaiga: 2026-12-28T09:00:58.557254+00:00; validation pabaiga: 2026-12-31T05:49:41.710899+00:00
- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.
| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | TRAIN | 281 | 123 | 142 | 14.63% | -5.81% | 0.50 | -53.60 |
| CURRENT_GATE | VALIDATION | 76 | 37 | 39 | 8.11% | -14.04% | 0.15 | -38.97 |
| CURRENT_GATE | HOLDOUT | 5 | 1 | 3 | 0.00% | -16.53% | 0.00 | -1.24 |
| CURRENT_GATE_NO_CHASE | TRAIN | 205 | 86 | 108 | 17.44% | -3.72% | 0.68 | -24.01 |
| CURRENT_GATE_NO_CHASE | VALIDATION | 71 | 35 | 36 | 5.71% | -14.84% | 0.13 | -38.94 |
| CURRENT_GATE_NO_CHASE | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_CONTINUATION_BASE | TRAIN | 251 | 88 | 145 | 9.09% | -9.33% | 0.16 | -61.57 |
| SHORT_CONTINUATION_BASE | VALIDATION | 170 | 84 | 86 | 2.38% | -11.71% | 0.06 | -73.77 |
| SHORT_CONTINUATION_BASE | HOLDOUT | 220 | 83 | 137 | 9.64% | -9.71% | 0.24 | -60.43 |
| SHORT_CONTINUATION_30_12 | TRAIN | 162 | 59 | 92 | 10.17% | -8.40% | 0.20 | -37.16 |
| SHORT_CONTINUATION_30_12 | VALIDATION | 105 | 55 | 50 | 1.82% | -12.24% | 0.06 | -50.51 |
| SHORT_CONTINUATION_30_12 | HOLDOUT | 154 | 60 | 94 | 10.00% | -9.18% | 0.28 | -41.32 |
| SHORT_CONTINUATION_35_12 | TRAIN | 87 | 28 | 50 | 10.71% | -11.04% | 0.08 | -23.18 |
| SHORT_CONTINUATION_35_12 | VALIDATION | 63 | 30 | 33 | 3.33% | -13.36% | 0.10 | -30.05 |
| SHORT_CONTINUATION_35_12 | HOLDOUT | 118 | 42 | 76 | 7.14% | -10.71% | 0.18 | -33.74 |
| SHORT_MIXED_CONTINUATION | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | TRAIN | 37 | 7 | 30 | 0.00% | -21.60% | 0.00 | -11.34 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | VALIDATION | 2 | 0 | 2 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | HOLDOUT | 32 | 11 | 21 | 9.09% | -14.06% | 0.07 | -11.60 |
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
| LENS_TREND_ALIGNMENT | TRAIN | 2002 | 918 | 1060 | 13.83% | -7.93% | 0.32 | -546.24 |
| LENS_TREND_ALIGNMENT | VALIDATION | 679 | 301 | 373 | 16.61% | -8.51% | 0.36 | -192.05 |
| LENS_TREND_ALIGNMENT | HOLDOUT | 623 | 313 | 308 | 14.06% | -7.38% | 0.42 | -173.31 |
| LENS_MOMENTUM_VOLUME | TRAIN | 765 | 388 | 367 | 13.40% | -7.32% | 0.40 | -213.03 |
| LENS_MOMENTUM_VOLUME | VALIDATION | 250 | 100 | 143 | 24.00% | -4.49% | 0.68 | -33.70 |
| LENS_MOMENTUM_VOLUME | HOLDOUT | 258 | 130 | 127 | 16.92% | -4.75% | 0.65 | -46.33 |
| LENS_PULLBACK_ENTRY | TRAIN | 564 | 261 | 294 | 14.56% | -8.22% | 0.31 | -160.97 |
| LENS_PULLBACK_ENTRY | VALIDATION | 187 | 81 | 105 | 11.11% | -8.31% | 0.41 | -50.51 |
| LENS_PULLBACK_ENTRY | HOLDOUT | 170 | 85 | 85 | 10.59% | -5.14% | 0.64 | -32.79 |
| LENS_BREAKOUT_CONFIRMATION | TRAIN | 781 | 407 | 370 | 16.22% | -6.94% | 0.38 | -211.96 |
| LENS_BREAKOUT_CONFIRMATION | VALIDATION | 231 | 107 | 124 | 25.23% | -6.70% | 0.50 | -53.79 |
| LENS_BREAKOUT_CONFIRMATION | HOLDOUT | 284 | 154 | 128 | 13.64% | -7.12% | 0.45 | -82.29 |
| LENS_EXHAUSTION_GUARD | TRAIN | 1329 | 613 | 700 | 15.17% | -7.66% | 0.35 | -352.04 |
| LENS_EXHAUSTION_GUARD | VALIDATION | 453 | 195 | 251 | 13.33% | -7.84% | 0.43 | -114.65 |
| LENS_EXHAUSTION_GUARD | HOLDOUT | 404 | 203 | 200 | 10.84% | -7.98% | 0.43 | -121.48 |
| LONG_CONFIRMATION | TRAIN | 747 | 389 | 356 | 18.25% | -5.50% | 0.52 | -160.40 |
| LONG_CONFIRMATION | VALIDATION | 211 | 69 | 131 | 28.99% | -4.94% | 0.71 | -25.57 |
| LONG_CONFIRMATION | HOLDOUT | 183 | 97 | 85 | 10.31% | -7.08% | 0.53 | -51.54 |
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
