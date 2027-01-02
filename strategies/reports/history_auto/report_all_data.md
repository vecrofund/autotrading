# PAPER Strategy Lab v1.3 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- Snapshot įrašai: 447,850; simboliai: 717
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2027-01-02T12:09:47.068173+00:00
- Atrinkti BUY/SELL kandidatai: 11,405; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 175 | 34 | 141 | 13 | 168 | 19.43% | -4.31% | 0.64 | -56.53 |
| CURRENT_GATE_NO_CHASE | 276 | 137 | 31 | 106 | 9 | 129 | 22.63% | -3.05% | 0.74 | -31.34 |
| SHORT_CONTINUATION_BASE | 563 | 224 | 24 | 200 | 3 | 333 | 10.71% | -7.26% | 0.36 | -122.05 |
| SHORT_CONTINUATION_30_12 | 362 | 154 | 19 | 135 | 1 | 204 | 12.34% | -6.64% | 0.42 | -76.69 |
| SHORT_CONTINUATION_35_12 | 229 | 89 | 15 | 74 | 1 | 136 | 16.85% | -5.41% | 0.55 | -36.08 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 19 | 6 | 13 | 0 | 47 | 31.58% | -1.23% | 0.91 | -1.75 |
| LONG_FILTER_B_VOLUME_12 | 132 | 76 | 21 | 55 | 1 | 54 | 27.63% | -1.90% | 0.85 | -10.84 |
| LONG_FILTER_C_ADX_30 | 121 | 63 | 22 | 41 | 2 | 55 | 34.92% | 1.08% | 1.09 | 5.10 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 40 | 15 | 25 | 1 | 39 | 37.50% | 2.00% | 1.16 | 6.01 |
| LONG_FILTER_H_ALL_THREE | 67 | 30 | 10 | 20 | 0 | 36 | 33.33% | 2.81% | 1.28 | 6.31 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 53 | 17 | 36 | 0 | 41 | 32.08% | -0.35% | 0.97 | -1.39 |
| LENS_TREND_ALIGNMENT | 3175 | 1521 | 249 | 1272 | 3 | 1645 | 16.37% | -5.57% | 0.53 | -635.19 |
| LENS_MOMENTUM_VOLUME | 1208 | 639 | 140 | 499 | 1 | 563 | 21.91% | -3.32% | 0.72 | -159.29 |
| LENS_PULLBACK_ENTRY | 882 | 436 | 69 | 367 | 1 | 442 | 15.83% | -6.08% | 0.50 | -198.86 |
| LENS_BREAKOUT_CONFIRMATION | 1240 | 658 | 132 | 526 | 2 | 578 | 20.06% | -3.53% | 0.69 | -174.43 |
| LENS_EXHAUSTION_GUARD | 2095 | 1012 | 173 | 839 | 2 | 1076 | 17.09% | -5.42% | 0.55 | -411.07 |
| LONG_CONFIRMATION | 1132 | 588 | 118 | 470 | 0 | 538 | 20.07% | -4.54% | 0.63 | -200.42 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 151 | 9 | 142 | 13 | 192 | 5.96% | -9.26% | 0.34 | -104.82 |
| CURRENT_GATE_NO_CHASE | 276 | 117 | 10 | 107 | 9 | 149 | 8.55% | -7.40% | 0.48 | -64.96 |
| SHORT_CONTINUATION_BASE | 563 | 207 | 4 | 203 | 3 | 350 | 1.93% | -11.31% | 0.12 | -175.54 |
| SHORT_CONTINUATION_30_12 | 362 | 140 | 3 | 137 | 1 | 218 | 2.14% | -11.35% | 0.13 | -119.20 |
| SHORT_CONTINUATION_35_12 | 229 | 77 | 2 | 75 | 1 | 148 | 2.60% | -12.21% | 0.14 | -70.50 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 15 | 2 | 13 | 0 | 51 | 13.33% | -6.59% | 0.61 | -7.42 |
| LONG_FILTER_B_VOLUME_12 | 132 | 60 | 5 | 55 | 1 | 70 | 8.33% | -9.45% | 0.41 | -42.52 |
| LONG_FILTER_C_ADX_30 | 121 | 48 | 7 | 41 | 2 | 70 | 14.58% | -4.91% | 0.70 | -17.66 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 30 | 5 | 25 | 1 | 49 | 16.67% | -3.63% | 0.78 | -8.17 |
| LONG_FILTER_H_ALL_THREE | 67 | 24 | 4 | 20 | 0 | 42 | 16.67% | 0.45% | 1.04 | 0.81 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 42 | 6 | 36 | 0 | 52 | 14.29% | -4.91% | 0.70 | -15.48 |
| LENS_TREND_ALIGNMENT | 3175 | 1352 | 72 | 1280 | 3 | 1814 | 5.33% | -9.49% | 0.31 | -961.89 |
| LENS_MOMENTUM_VOLUME | 1208 | 544 | 40 | 504 | 1 | 658 | 7.35% | -8.52% | 0.41 | -347.50 |
| LENS_PULLBACK_ENTRY | 882 | 393 | 24 | 369 | 1 | 485 | 6.11% | -8.98% | 0.35 | -264.83 |
| LENS_BREAKOUT_CONFIRMATION | 1240 | 569 | 34 | 535 | 2 | 667 | 5.98% | -8.85% | 0.35 | -377.55 |
| LENS_EXHAUSTION_GUARD | 2095 | 894 | 51 | 843 | 2 | 1194 | 5.70% | -9.36% | 0.32 | -627.74 |
| LONG_CONFIRMATION | 1132 | 512 | 38 | 474 | 0 | 614 | 7.42% | -8.64% | 0.40 | -331.91 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 146 | 4 | 142 | 13 | 197 | 2.74% | -10.90% | 0.24 | -119.41 |
| CURRENT_GATE_NO_CHASE | 276 | 111 | 4 | 107 | 9 | 155 | 3.60% | -10.27% | 0.31 | -85.47 |
| SHORT_CONTINUATION_BASE | 563 | 204 | 1 | 203 | 3 | 353 | 0.49% | -12.39% | 0.05 | -189.54 |
| SHORT_CONTINUATION_30_12 | 362 | 138 | 1 | 137 | 1 | 220 | 0.72% | -12.30% | 0.07 | -127.29 |
| SHORT_CONTINUATION_35_12 | 229 | 75 | 0 | 75 | 1 | 150 | 0.00% | -14.64% | 0.00 | -82.33 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 13 | 0 | 13 | 0 | 53 | 0.00% | -19.75% | 0.00 | -19.25 |
| LONG_FILTER_B_VOLUME_12 | 132 | 58 | 3 | 55 | 1 | 72 | 5.17% | -9.91% | 0.40 | -43.10 |
| LONG_FILTER_C_ADX_30 | 121 | 44 | 3 | 41 | 2 | 74 | 6.82% | -9.12% | 0.49 | -30.08 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 28 | 3 | 25 | 1 | 51 | 10.71% | -4.17% | 0.77 | -8.75 |
| LONG_FILTER_H_ALL_THREE | 67 | 22 | 2 | 20 | 0 | 44 | 9.09% | -2.14% | 0.85 | -3.53 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 39 | 3 | 36 | 0 | 55 | 7.69% | -7.51% | 0.57 | -21.98 |
| LENS_TREND_ALIGNMENT | 3175 | 1306 | 22 | 1284 | 3 | 1860 | 1.68% | -12.11% | 0.15 | -1186.07 |
| LENS_MOMENTUM_VOLUME | 1208 | 519 | 14 | 505 | 1 | 683 | 2.70% | -11.63% | 0.23 | -452.70 |
| LENS_PULLBACK_ENTRY | 882 | 380 | 10 | 370 | 1 | 498 | 2.63% | -11.00% | 0.24 | -313.55 |
| LENS_BREAKOUT_CONFIRMATION | 1240 | 552 | 13 | 539 | 2 | 684 | 2.36% | -11.23% | 0.21 | -465.12 |
| LENS_EXHAUSTION_GUARD | 2095 | 862 | 17 | 845 | 2 | 1226 | 1.97% | -11.92% | 0.18 | -770.85 |
| LONG_CONFIRMATION | 1132 | 485 | 11 | 474 | 0 | 641 | 2.27% | -12.38% | 0.19 | -450.44 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 358 | 162 | 46 | 141 | 21 | 181 | 13 | -7.81% | 0.39 | -94.86 |
| CURRENT_GATE_NO_CHASE | 276 | 123 | 37 | 106 | 17 | 143 | 9 | -7.07% | 0.46 | -65.25 |
| SHORT_CONTINUATION_BASE | 563 | 223 | 56 | 202 | 21 | 334 | 3 | -9.53% | 0.19 | -159.33 |
| SHORT_CONTINUATION_30_12 | 362 | 151 | 37 | 136 | 15 | 207 | 1 | -9.08% | 0.24 | -102.79 |
| SHORT_CONTINUATION_35_12 | 229 | 84 | 25 | 75 | 9 | 141 | 1 | -10.64% | 0.19 | -67.02 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 66 | 14 | 7 | 13 | 1 | 52 | 0 | -17.52% | 0.04 | -18.40 |
| LONG_FILTER_B_VOLUME_12 | 132 | 68 | 23 | 55 | 13 | 62 | 1 | -5.68% | 0.60 | -28.96 |
| LONG_FILTER_C_ADX_30 | 121 | 54 | 24 | 41 | 13 | 64 | 2 | -5.12% | 0.65 | -20.74 |
| LONG_FILTER_E_VOLUME_ADX | 81 | 35 | 18 | 25 | 10 | 44 | 1 | -1.26% | 0.91 | -3.30 |
| LONG_FILTER_H_ALL_THREE | 67 | 29 | 17 | 20 | 9 | 37 | 0 | -0.55% | 0.95 | -1.19 |
| LONG_NO_CHASE_VOLUME_12 | 95 | 46 | 19 | 36 | 10 | 48 | 0 | -3.27% | 0.78 | -11.28 |
| LENS_TREND_ALIGNMENT | 3175 | 1494 | 493 | 1271 | 223 | 1672 | 3 | -7.80% | 0.37 | -874.51 |
| LENS_MOMENTUM_VOLUME | 1208 | 599 | 200 | 501 | 98 | 603 | 1 | -6.32% | 0.51 | -284.03 |
| LENS_PULLBACK_ENTRY | 882 | 418 | 127 | 363 | 55 | 460 | 1 | -7.67% | 0.40 | -240.31 |
| LENS_BREAKOUT_CONFIRMATION | 1240 | 644 | 244 | 527 | 117 | 592 | 2 | -6.51% | 0.45 | -314.32 |
| LENS_EXHAUSTION_GUARD | 2095 | 980 | 308 | 837 | 143 | 1108 | 2 | -7.48% | 0.41 | -549.59 |
| LONG_CONFIRMATION | 1132 | 570 | 185 | 468 | 102 | 556 | 0 | -5.96% | 0.54 | -254.98 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

## Chronologinis Walk-Forward 60/20/20

- Statusas: READY; laikotarpis: 2026-12-19T19:46:39.490381+00:00 – 2027-01-02T12:06:03.383070+00:00
- Train pabaiga: 2026-12-28T04:20:06.639913+00:00; validation pabaiga: 2026-12-30T18:09:10.026388+00:00
- Visos strategijų taisyklės šiame palyginime užfiksuotos. Holdout nenaudojamas parametrams derinti. Snapshot replay nėra tikslus OHLC backtestas.
| Strategija | Segmentas | Signalai | Užbaigti | Censored | WR | Vid. net ROI | PF | P/L USDT |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | TRAIN | 272 | 122 | 135 | 13.93% | -5.94% | 0.50 | -54.35 |
| CURRENT_GATE | VALIDATION | 76 | 35 | 41 | 11.43% | -12.60% | 0.18 | -33.07 |
| CURRENT_GATE | HOLDOUT | 10 | 5 | 5 | 0.00% | -19.84% | 0.00 | -7.44 |
| CURRENT_GATE_NO_CHASE | TRAIN | 197 | 85 | 102 | 16.47% | -3.89% | 0.67 | -24.77 |
| CURRENT_GATE_NO_CHASE | VALIDATION | 70 | 33 | 37 | 9.09% | -13.35% | 0.17 | -33.04 |
| CURRENT_GATE_NO_CHASE | HOLDOUT | 9 | 5 | 4 | 0.00% | -19.84% | 0.00 | -7.44 |
| SHORT_CONTINUATION_BASE | TRAIN | 189 | 85 | 96 | 8.24% | -9.45% | 0.15 | -60.25 |
| SHORT_CONTINUATION_BASE | VALIDATION | 214 | 87 | 127 | 11.49% | -9.68% | 0.15 | -63.19 |
| SHORT_CONTINUATION_BASE | HOLDOUT | 160 | 49 | 109 | 8.16% | -9.24% | 0.31 | -33.96 |
| SHORT_CONTINUATION_30_12 | TRAIN | 116 | 57 | 54 | 8.77% | -8.57% | 0.19 | -36.62 |
| SHORT_CONTINUATION_30_12 | VALIDATION | 141 | 60 | 81 | 11.67% | -10.04% | 0.17 | -45.20 |
| SHORT_CONTINUATION_30_12 | HOLDOUT | 105 | 33 | 70 | 9.09% | -7.95% | 0.41 | -19.68 |
| SHORT_CONTINUATION_35_12 | TRAIN | 58 | 26 | 28 | 7.69% | -11.61% | 0.05 | -22.64 |
| SHORT_CONTINUATION_35_12 | VALIDATION | 85 | 33 | 52 | 15.15% | -10.63% | 0.22 | -26.31 |
| SHORT_CONTINUATION_35_12 | HOLDOUT | 86 | 24 | 60 | 8.33% | -9.32% | 0.29 | -16.78 |
| SHORT_MIXED_CONTINUATION | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | TRAIN | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | VALIDATION | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | HOLDOUT | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | TRAIN | 20 | 7 | 13 | 0.00% | -21.60% | 0.00 | -11.34 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | VALIDATION | 18 | 2 | 16 | 0.00% | -12.56% | 0.00 | -1.88 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | HOLDOUT | 28 | 5 | 23 | 20.00% | -13.79% | 0.14 | -5.17 |
| LONG_FILTER_B_VOLUME_12 | TRAIN | 105 | 57 | 46 | 17.54% | -3.46% | 0.71 | -14.79 |
| LONG_FILTER_B_VOLUME_12 | VALIDATION | 25 | 10 | 15 | 30.00% | -12.96% | 0.41 | -9.72 |
| LONG_FILTER_B_VOLUME_12 | HOLDOUT | 2 | 1 | 1 | 0.00% | -59.38% | 0.00 | -4.45 |
| LONG_FILTER_C_ADX_30 | TRAIN | 98 | 45 | 50 | 24.44% | -2.06% | 0.84 | -6.94 |
| LONG_FILTER_C_ADX_30 | VALIDATION | 20 | 8 | 12 | 25.00% | -15.58% | 0.22 | -9.35 |
| LONG_FILTER_C_ADX_30 | HOLDOUT | 3 | 1 | 2 | 0.00% | -59.38% | 0.00 | -4.45 |
| LONG_FILTER_E_VOLUME_ADX | TRAIN | 63 | 28 | 33 | 28.57% | 3.82% | 1.34 | 8.03 |
| LONG_FILTER_E_VOLUME_ADX | VALIDATION | 16 | 6 | 10 | 33.33% | -15.28% | 0.28 | -6.88 |
| LONG_FILTER_E_VOLUME_ADX | HOLDOUT | 2 | 1 | 1 | 0.00% | -59.38% | 0.00 | -4.45 |
| LONG_FILTER_H_ALL_THREE | TRAIN | 53 | 24 | 28 | 29.17% | 1.63% | 1.18 | 2.93 |
| LONG_FILTER_H_ALL_THREE | VALIDATION | 13 | 5 | 8 | 40.00% | -10.98% | 0.39 | -4.12 |
| LONG_FILTER_H_ALL_THREE | HOLDOUT | 1 | 0 | 1 | — | — | — | — |
| LONG_NO_CHASE_VOLUME_12 | TRAIN | 70 | 36 | 33 | 22.22% | 1.34% | 1.12 | 3.62 |
| LONG_NO_CHASE_VOLUME_12 | VALIDATION | 23 | 9 | 14 | 22.22% | -15.47% | 0.36 | -10.44 |
| LONG_NO_CHASE_VOLUME_12 | HOLDOUT | 2 | 1 | 1 | 0.00% | -59.38% | 0.00 | -4.45 |
| LENS_TREND_ALIGNMENT | TRAIN | 1890 | 907 | 971 | 13.56% | -8.01% | 0.32 | -545.16 |
| LENS_TREND_ALIGNMENT | VALIDATION | 614 | 262 | 349 | 15.65% | -8.58% | 0.35 | -168.53 |
| LENS_TREND_ALIGNMENT | HOLDOUT | 671 | 304 | 366 | 17.76% | -6.66% | 0.48 | -151.93 |
| LENS_MOMENTUM_VOLUME | TRAIN | 726 | 386 | 335 | 13.47% | -7.28% | 0.41 | -210.81 |
| LENS_MOMENTUM_VOLUME | VALIDATION | 208 | 85 | 120 | 23.53% | -4.65% | 0.66 | -29.66 |
| LENS_MOMENTUM_VOLUME | HOLDOUT | 274 | 122 | 152 | 20.49% | -3.96% | 0.72 | -36.26 |
| LENS_PULLBACK_ENTRY | TRAIN | 550 | 261 | 285 | 14.56% | -8.22% | 0.31 | -160.97 |
| LENS_PULLBACK_ENTRY | VALIDATION | 156 | 66 | 89 | 9.09% | -9.19% | 0.32 | -45.50 |
| LENS_PULLBACK_ENTRY | HOLDOUT | 176 | 86 | 90 | 12.79% | -3.76% | 0.74 | -24.24 |
| LENS_BREAKOUT_CONFIRMATION | TRAIN | 696 | 398 | 293 | 15.58% | -7.15% | 0.36 | -213.47 |
| LENS_BREAKOUT_CONFIRMATION | VALIDATION | 243 | 95 | 145 | 22.11% | -8.51% | 0.39 | -60.62 |
| LENS_BREAKOUT_CONFIRMATION | HOLDOUT | 301 | 143 | 158 | 20.28% | -4.76% | 0.63 | -51.08 |
| LENS_EXHAUSTION_GUARD | TRAIN | 1273 | 610 | 657 | 14.92% | -7.76% | 0.35 | -354.81 |
| LENS_EXHAUSTION_GUARD | VALIDATION | 408 | 168 | 237 | 12.50% | -8.17% | 0.40 | -102.94 |
| LENS_EXHAUSTION_GUARD | HOLDOUT | 414 | 191 | 222 | 15.18% | -5.78% | 0.57 | -82.79 |
| LONG_CONFIRMATION | TRAIN | 745 | 388 | 355 | 18.04% | -5.69% | 0.51 | -165.52 |
| LONG_CONFIRMATION | VALIDATION | 144 | 53 | 86 | 24.53% | -5.19% | 0.71 | -20.63 |
| LONG_CONFIRMATION | HOLDOUT | 243 | 122 | 121 | 14.75% | -6.93% | 0.53 | -63.42 |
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
