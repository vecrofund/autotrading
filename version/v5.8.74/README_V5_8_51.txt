V5.8.52 – PAPER OPEN POSITION TECHNICAL ANALYSIS

Pakeitimai:
- Atidarytų PAPER pozicijų eilutėje rodomi ENTRY techniniai duomenys, jei jie yra
  išsaugoti market_snapshots lentelėje.
- LIVE techninė analizė skaičiuojama iš paskutinių uždarytų 1H Bybit žvakių:
  EMA20/50/200, RSI14, ADX, MACD histogram, ATR14 ir volume ratio.
- Pridedama BULLISH / BEARISH / NEUTRAL prognozė, paaiškinimas ir HOLD /
  WARNING / DANGER būsenos žyma.
- LIVE analizės rezultatas vienai monetai saugomas 60 sekundžių cache.
- PAPER vykdymo, pozicijų atidarymo/uždarymo, SL/TP ir rizikos logika nepakeista.
- Realūs pavedimai nevykdomi.

Atnaujinimas:
1. Sustabdykite esamą dashboard/bot procesą.
2. Pasidarykite esamo aplanko ir paper_trading.sqlite3 atsarginę kopiją.
3. Išarchyvuokite šį paketą į naują aplanką arba perrašykite atitinkamus failus:
   dashboard.py, dashboard.js ir README_V5_8_52.txt.
4. Išsaugokite savo esamą .env failą – jis sąmoningai neįtrauktas į paketą.
5. Paleiskite sistemą įprastu būdu.

ENTRY snapshot gali nebūti senesnėms pozicijoms, jeigu jų atidarymo metu
market_snapshots įrašas nebuvo išsaugotas. LIVE duomenys gaunami iš Bybit viešo API.
