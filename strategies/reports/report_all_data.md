# PAPER strategijų laboratorija – ataskaita

- DB: `/home/aurimas/autotrading/version/v5.8.94/paper_trading.sqlite3`
- Snapshot įrašai: 8,161; simboliai: 575
- DB laikotarpis (UTC): 2026-12-18T14:51:15.856946+00:00 – 2026-12-21T21:31:50.775042+00:00
- Kandidatiniai BUY/SELL signalai pasirinktame periode: 764
- Testo data: visa DB istorija (jei nurodyta, data interpretuojama pagal Europe/Vilnius); horizontas: 4 val.; vieno simbolio cooldown: 60 min.
- Modelis: 10×; MARGIN: 3% Equity (7.5000 USDT, kai Equity=250); stopas: 1.8 ATR; maksimalus modeliuojamas stopo atstumas: 7% kainos; komisiniai: 0.055% kiekvienai pusei.

## Strategijų palyginimas

Visi rezultatai yra nepriklausomų signalų modeliavimas; ne modeliuojamas kelių pozicijų kapitalo apribojimas ar pozicijų tarpusavio koreliacija.
### ROI tikslas +40% nuo maržos

| Strategija | Atrinkta | Su duomenim | Galioja | TP | Stopas | Timeout | Nepilnas langas | Nesaugus stopas | Win rate | Vid. net ROI | PF | P/L USDT* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 54 | 54 | 20 | 7 | 13 | 0 | 26 | 8 | 35.00% | 4.18% | 1.44 | 6.27 |
| CURRENT_GATE_NO_CHASE | 30 | 30 | 14 | 7 | 7 | 0 | 11 | 5 | 50.00% | 11.62% | 2.48 | 12.20 |
| SHORT_CONTINUATION | 6 | 6 | 1 | 1 | 0 | 0 | 2 | 3 | 100.00% | 38.90% | ∞ | 2.92 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 100.00% | 38.90% | ∞ | 2.92 |
| LONG_CONFIRMATION | 3 | 3 | 2 | 2 | 0 | 0 | 1 | 0 | 100.00% | 38.90% | ∞ | 5.84 |
| LONG_MIXED_BREAKOUT | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | 0.00% | -47.72% | 0.00 | -7.16 |

### ROI tikslas +80% nuo maržos

| Strategija | Atrinkta | Su duomenim | Galioja | TP | Stopas | Timeout | Nepilnas langas | Nesaugus stopas | Win rate | Vid. net ROI | PF | P/L USDT* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 54 | 54 | 16 | 3 | 13 | 0 | 30 | 8 | 18.75% | 3.00% | 1.25 | 3.60 |
| CURRENT_GATE_NO_CHASE | 30 | 30 | 11 | 4 | 7 | 0 | 14 | 5 | 36.36% | 18.72% | 2.88 | 15.45 |
| SHORT_CONTINUATION | 6 | 6 | 1 | 1 | 0 | 0 | 2 | 3 | 100.00% | 78.90% | ∞ | 5.92 |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 100.00% | 78.90% | ∞ | 5.92 |
| LONG_CONFIRMATION | 3 | 3 | 1 | 1 | 0 | 0 | 2 | 0 | 100.00% | 78.90% | ∞ | 5.92 |
| LONG_MIXED_BREAKOUT | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | 0.00% | -47.72% | 0.00 | -7.16 |

### ROI tikslas +130% nuo maržos

| Strategija | Atrinkta | Su duomenim | Galioja | TP | Stopas | Timeout | Nepilnas langas | Nesaugus stopas | Win rate | Vid. net ROI | PF | P/L USDT* |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| CURRENT_GATE | 54 | 54 | 14 | 1 | 13 | 0 | 32 | 8 | 7.14% | -4.27% | 0.68 | -4.48 |
| CURRENT_GATE_NO_CHASE | 30 | 30 | 8 | 1 | 7 | 0 | 17 | 5 | 12.50% | 2.41% | 1.18 | 1.44 |
| SHORT_CONTINUATION | 6 | 6 | 0 | 0 | 0 | 0 | 3 | 3 | — | — | — | — |
| SHORT_MIXED_CONTINUATION | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | — |
| SHORT_OVERSOLD_BREAKDOWN | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | — | — | — | — |
| LONG_CONFIRMATION | 3 | 3 | 0 | 0 | 0 | 0 | 3 | 0 | — | — | — | — |
| LONG_MIXED_BREAKOUT | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | 0.00% | -47.72% | 0.00 | -7.16 |

* Suminis P/L USDT apskaičiuotas kaip kiekvieno signalo MARGIN × net ROI; nekomponuojamas ir neatsižvelgia į vienu metu atidarytų pozicijų limitą.

## Tiksliai ką reiškia strategijos

- `CURRENT_GATE`: dabartinio boto signalai, kuriems DB pažymėjo `gate_passed=1`.
- `CURRENT_GATE_NO_CHASE`: dabartiniai priimti signalai, papildomai ribojant atstumą nuo EMA20 iki 1,5 ATR ir ekstremalų RSI.
- `SHORT_CONTINUATION`: SHORT, 1h+4h bearish, ADX≥28, volume≥1,0×, kaina žemiau EMA20, EMA20<EMA50, RSI 25–70 ir ne daugiau kaip 1,5 ATR žemiau EMA20.
- `SHORT_MIXED_CONTINUATION`: eksperimentinė šaka, kai 1h bearish, 4h mixed, bet kaina patvirtintai pramuša support_20, ADX≥28, volume≥1,5× ir RSI 25–60.
- `SHORT_OVERSOLD_BREAKDOWN`: atskira RSI<25 išimtis tik tada, kai 1h+4h bearish, ADX≥35, volume≥1,2×, MACD neigiamas ir kaina bent 0,1 ATR žemiau support_20.
- `LONG_CONFIRMATION`: LONG, 1h+4h bullish, ADX≥22, volume≥1,2×, RSI 45–72, kaina virš EMA20, EMA20>EMA50, ne daugiau kaip 1,5 ATR nuo EMA20.
- `LONG_MIXED_BREAKOUT`: 1h mixed + 4h bullish leidžiama tik kai kaina viršija resistance_20, ADX≥22, volume≥1,5×, RSI 50–72 ir EMA struktūra bullish.

## Apribojimai ir interpretacija

1. `market_snapshots` kainos paprastai fiksuojamos maždaug kas 15 min. Tai nėra 1m OHLC žvakės; negalima tiksliai nustatyti, ar stopas ar tikslas buvo paliestas tarp įrašų.
2. Stopas modeliuojamas kaip 1.8 ATR. Jei jo atstumas viršija 7% nuo įėjimo kainos, signalas pažymimas `INVALID_STOP_TOO_WIDE` ir neįtraukiamas į pelningumo statistiką. Tai konservatyvus bendras saugiklis, o ne tiksli Bybit likvidacijos kainos formulė; tiksliam vertinimui reikia MMR/risk-tier duomenų.
3. Jei tarp dviejų snapshot įrašų kaina trumpam pasiekė stopą ir atsistatė, šis skriptas to nematys. Taip pat nemodeliuojamas trailing stop po 2R.
4. ROI atskaičiuoja apytikslius round-trip komisinius, bet ne funding ir praslydimą. Tikras Bybit mokestis priklauso nuo paskyros VIP lygio ir orderio tipo.
5. Kiekvienos strategijos signalai vertinami atskirai, su 60 min (arba CLI pakeičiamu) simbolio cooldown. Nėra pozicijų persidengimo, bendro maržos limito ar equity compounding modeliavimo.
6. Signalai, kuriems DB dar neužfiksavo viso forward horizonto, pažymimi `CENSORED_WINDOW` ir neįtraukiami į grąžos statistiką; tai saugo nuo šališko paskutinių signalų įvertinimo.
7. Mažas sandorių skaičius ar keli dideli laimėtojai nėra pakankamas pagrindas perkelti taisyklę į aktyvų PAPER botą. Pirma reikia patikrinti ją naujame forward PAPER laikotarpyje.

## Rezultatų failai
- `signals_all_data.csv` – atrinktų signalų detalės ir visi trys ROI scenarijai.
- `summary_all_data.csv` – strategijų suvestinės CSV.

