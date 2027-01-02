LENS V2 — 15 krypties modulių

Kiekvienai uždarytai 15m žvakei išsaugomi 15 LONG ir 15 SHORT vertinimų.
Analizėje kiekvienas modulis rodomas atskirai su PASS arba REJECT ir paaiškinimu.
Naujo įėjimo patvirtinimo paketas turi būti pilnas; trūkstami / netinkami
duomenys nelaikomi PASS.

Moduliai
- Liquidity Sweep: ankstesnio 20 žvakių support/resistance wick paėmimas ir
  užsidarymas atgal diapazone.
- Failed Breakout: ankstesnio pramušimo grįžimas už pramušto lygio.
- Breakout + Retest: ankstesnis užsidarymas už lygio ir dabartinis pakartotinis
  testas su užsidarymu pramušimo kryptimi.
- FVG + Order Block: paskutinių 12 žvakių disbalansas, priešingos žvakės blokas
  ir kaina atitinkamoje zonoje.
- VWAP Analysis: kaina UTC sesijos VWAP atžvilgiu.
- Relative Strength: Bybit 24h kainos pokytis, palygintas su stebimos kripto
  perpetual rinkos mediana.
- BTC Correlation: Pearson koreliacija ir BTC grąža per paskutines 20 uždarytų
  15m žvakių.
- CVD Divergence: kainos ir pirkimo/pardavimo agresijos divergencija pagal
  Bybit paskutinių viešų sandorių kryptį ir dydį; nepakankama istorija atmetama.
- Open Interest: dviejų uždarytų 15m Bybit OI mėginių pokytis.
- Volatility Squeeze: Bollinger pločio apatinis 20-asis procentilis su
  kryptį rodančia žvake.
- Mean Reversion: bent 2 standartinių nuokrypių nuokrypis ir apsisukimo žvakė.
- Trend Pullback: sutampanti 1h/4h kryptis, 15m grįžimas iki EMA20 ir atšokimas.
- Market Structure Shift: paskutinio swing lygio pralaužimas prieš buvusią
  trumpalaikę kryptį.
- Liquidation Cascade: didesnis nei 2 ATR diapazonas ir bent 2x apyvarta yra tik
  OHLCV proxy, ne tiesioginis likvidacijų srautas.
- Statistical Momentum: paskutinės grąžos z-score riba ±1.5.

Įėjimo taisyklės
- Pagal nutylėjimą reikia bent 6/15 krypties LENS patvirtinimų; nustatymą galima
  keisti `ENTRY_MIN_LENS_PASSES` reikšme 1–15.
- Papildomas lokalus dydžio vertinimas: 6 patvirtinimai lieka WAIT; pilnam
  dydžiui reikia bent 10/15 ir kitų dokumentuotų sąlygų.
- SHORT įėjimui papildomai reikia Trend Pullback, Breakout + Retest arba Market
  Structure Shift patvirtinimo. Pozicijos uždarymo / rizikos valdymo taisyklės
  nepakeistos.
- Jei nėra CVD ar Open Interest šaltinio duomenų, atitinkamas modulis rodo
  REJECT; likvidacijų proxy aiškiai pažymimas analizėje.

Istoriniai įrašai neperrašomi. Nauji 15 modulių vertinimai pradedami saugoti
nuo atnaujintos programos paleidimo.
