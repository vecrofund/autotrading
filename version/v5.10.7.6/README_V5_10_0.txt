AutoTrading v5.10.0

Pakeitimai:
- Vienas kanoninis symbol_analysis() duomenų šaltinis 15m / 1h / 4h ir 5 LENS filtrams.
- Dashboard Live Analizė lieka trumpa; paspaudus rinką atidaroma išsami AI analizė.
- AI analizės puslapyje pridėtas bendras išsamus valiutos analizės blokas.
- Trading Details rodo tą pačią analizę pagal pozicijos atidarymo laiką.
- Pridėta /api/market-analysis/<symbol> sąsaja, bendra trims vaizdams.
- ENTRY grafike patikrinama tikroji įėjimo žvakė ir ar PAPER fill patenka į Bybit OHLC diapazoną; jei ne, tai aiškiai pažymima ir rodoma jungtis iki wick ribos.
- Nei žvakių OHLC, nei istorinių kainų reikšmės dirbtinai nekeičiamos.

Pastabos:
- Senų sandorių LENS analizei reikia, kad Forward PAPER duomenų bazėje būtų išsaugoti atitinkamo laikotarpio signal_lens_reviews įrašai. Jei jų nėra, rodoma, kad istorinės analizės įrašo nėra; rodikliai neatkuriami iš dabarties.
- PAPER režimas ir pozicijų ribojimas nepakeisti.
