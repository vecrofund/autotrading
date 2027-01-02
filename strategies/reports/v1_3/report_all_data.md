# PAPER Strategy Lab v1.2 – strategijų palyginimas

- DB: `/home/aurimas/autotrading/version/v5.8.98/paper_trading.sqlite3`
- Snapshot įrašai: 9,031; simboliai: 575
- DB laikotarpis UTC: 2026-12-18T14:51:15.856946+00:00 – 2026-12-22T08:16:24.598032+00:00
- Atrinkti BUY/SELL kandidatai: 811; data: visa DB istorija (Europe/Vilnius)
- Forward horizontas: 4h; cooldown: 60 min.; leverage: 10×; MARGIN: 3% Equity = 7.50 USDT, kai Equity=250 USDT.
- Stopas: 1.8 ATR; max stopo filtras: 7% kainos; komisinių prielaida: 0.055% kiekvienai pusei.

> Tai nepriklausomų signalų palyginimas. Nėra pozicijų persidengimo, bendro maržos limito, koreliacijos ar equity compounding modeliavimo.

## Fiksuoto ROI tikslo testas: +40% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 76 | 29 | 8 | 21 | 13 | 33 | 27.59% | 1.47% | 1.16 | 3.20 |
| CURRENT_GATE_NO_CHASE | 38 | 18 | 8 | 10 | 9 | 11 | 44.44% | 9.37% | 2.18 | 12.65 |
| SHORT_CONTINUATION_BASE | 9 | 5 | 2 | 3 | 3 | 1 | 40.00% | 2.53% | 1.19 | 0.95 |
| SHORT_CONTINUATION_30_12 | 6 | 5 | 2 | 3 | 1 | 0 | 40.00% | 2.53% | 1.19 | 0.95 |
| SHORT_CONTINUATION_35_12 | 4 | 3 | 1 | 2 | 1 | 0 | 33.33% | -5.83% | 0.69 | -1.31 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 1 | 1 | 1 | 0 | 0 | 0 | 100.00% | 38.90% | ∞ | 2.92 |
| LONG_FILTER_B_VOLUME_12 | 14 | 9 | 4 | 5 | 1 | 4 | 44.44% | 10.66% | 2.61 | 7.20 |
| LONG_FILTER_C_ADX_30 | 8 | 6 | 2 | 4 | 2 | 0 | 33.33% | 0.29% | 1.02 | 0.13 |
| LONG_FILTER_E_VOLUME_ADX | 4 | 3 | 2 | 1 | 1 | 0 | 66.67% | 24.75% | 21.95 | 5.57 |
| LONG_FILTER_H_ALL_THREE | 3 | 3 | 2 | 1 | 0 | 0 | 66.67% | 24.75% | 21.95 | 5.57 |
| LONG_CONFIRMATION | 3 | 2 | 2 | 0 | 0 | 1 | 100.00% | 38.90% | ∞ | 5.84 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +80% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 76 | 25 | 3 | 22 | 13 | 37 | 12.00% | -2.53% | 0.79 | -4.74 |
| CURRENT_GATE_NO_CHASE | 38 | 15 | 4 | 11 | 9 | 14 | 26.67% | 9.45% | 1.82 | 10.63 |
| SHORT_CONTINUATION_BASE | 9 | 5 | 1 | 4 | 3 | 1 | 20.00% | -3.51% | 0.82 | -1.32 |
| SHORT_CONTINUATION_30_12 | 6 | 5 | 1 | 4 | 1 | 0 | 20.00% | -3.51% | 0.82 | -1.32 |
| SHORT_CONTINUATION_35_12 | 4 | 3 | 1 | 2 | 1 | 0 | 33.33% | 7.51% | 1.40 | 1.69 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 1 | 1 | 1 | 0 | 0 | 0 | 100.00% | 78.90% | ∞ | 5.92 |
| LONG_FILTER_B_VOLUME_12 | 14 | 6 | 1 | 5 | 1 | 7 | 16.67% | 3.21% | 1.32 | 1.44 |
| LONG_FILTER_C_ADX_30 | 8 | 5 | 1 | 4 | 2 | 1 | 20.00% | 0.57% | 1.04 | 0.21 |
| LONG_FILTER_E_VOLUME_ADX | 4 | 2 | 1 | 1 | 1 | 1 | 50.00% | 37.68% | 22.26 | 5.65 |
| LONG_FILTER_H_ALL_THREE | 3 | 2 | 1 | 1 | 0 | 1 | 50.00% | 37.68% | 22.26 | 5.65 |
| LONG_CONFIRMATION | 3 | 1 | 1 | 0 | 0 | 2 | 100.00% | 78.90% | ∞ | 5.92 |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Fiksuoto ROI tikslo testas: +130% nuo maržos

| Strategija | Signalai | Galioja | TP | SL | WideSL | Nepilni | WR | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 76 | 23 | 1 | 22 | 13 | 39 | 4.35% | -7.43% | 0.43 | -12.82 |
| CURRENT_GATE_NO_CHASE | 38 | 12 | 1 | 11 | 9 | 17 | 8.33% | -3.75% | 0.74 | -3.37 |
| SHORT_CONTINUATION_BASE | 9 | 4 | 0 | 4 | 3 | 2 | 0.00% | -24.11% | 0.00 | -7.23 |
| SHORT_CONTINUATION_30_12 | 6 | 4 | 0 | 4 | 1 | 1 | 0.00% | -24.11% | 0.00 | -7.23 |
| SHORT_CONTINUATION_35_12 | 4 | 2 | 0 | 2 | 1 | 1 | 0.00% | -28.19% | 0.00 | -4.23 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 1 | 0 | 0 | 0 | 0 | 1 | — | — | — | — |
| LONG_FILTER_B_VOLUME_12 | 14 | 5 | 0 | 5 | 1 | 8 | 0.00% | -11.93% | 0.00 | -4.47 |
| LONG_FILTER_C_ADX_30 | 8 | 4 | 0 | 4 | 2 | 2 | 0.00% | -19.01% | 0.00 | -5.70 |
| LONG_FILTER_E_VOLUME_ADX | 4 | 1 | 0 | 1 | 1 | 2 | 0.00% | -3.54% | 0.00 | -0.27 |
| LONG_FILTER_H_ALL_THREE | 3 | 1 | 0 | 1 | 0 | 2 | 0.00% | -3.54% | 0.00 | -0.27 |
| LONG_CONFIRMATION | 3 | 0 | 0 | 0 | 0 | 3 | — | — | — | — |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |

## Dabartinis valdymas: 2R → BE → 1,5 ATR trailing

Ši lentelė papildomai modeliuoja pradinį 1,8 ATR stopą; pasiekus 2R, stopas perkeliamas į apytikslį komisinius padengiantį BE; po to trailing seka palankiausią kainą 1,5 dabartinio ATR atstumu.
| Strategija | Signalai | Galioja | TP aktyvuotas | Pradinis SL | Trailing SL | Nepilni | WideSL | Vid. net ROI | PF | P/L USDT |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 76 | 25 | 11 | 21 | 4 | 37 | 13 | -2.13% | 0.80 | -3.99 |
| CURRENT_GATE_NO_CHASE | 38 | 13 | 6 | 10 | 3 | 16 | 9 | 4.19% | 1.38 | 4.09 |
| SHORT_CONTINUATION_BASE | 9 | 4 | 3 | 3 | 1 | 2 | 3 | -8.52% | 0.48 | -2.56 |
| SHORT_CONTINUATION_30_12 | 6 | 4 | 2 | 3 | 1 | 1 | 1 | -8.52% | 0.48 | -2.56 |
| SHORT_CONTINUATION_35_12 | 4 | 2 | 1 | 2 | 0 | 1 | 1 | -28.19% | 0.00 | -4.23 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 1 | 0 | 1 | 0 | 0 | 1 | 0 | — | — | — |
| LONG_FILTER_B_VOLUME_12 | 14 | 7 | 4 | 5 | 2 | 6 | 1 | 2.59% | 1.30 | 1.36 |
| LONG_FILTER_C_ADX_30 | 8 | 5 | 2 | 4 | 1 | 1 | 2 | -6.15% | 0.60 | -2.31 |
| LONG_FILTER_E_VOLUME_ADX | 4 | 2 | 2 | 1 | 1 | 1 | 1 | 20.88% | 12.78 | 3.13 |
| LONG_FILTER_H_ALL_THREE | 3 | 2 | 2 | 1 | 1 | 1 | 0 | 20.88% | 12.78 | 3.13 |
| LONG_CONFIRMATION | 3 | 0 | 2 | 0 | 0 | 3 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_SIMPLE | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| LONG_MIXED_BREAKOUT_RETEST | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |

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
