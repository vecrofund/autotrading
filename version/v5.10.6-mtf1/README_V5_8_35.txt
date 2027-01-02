V5.8.35 – STABILITY FIX (PAPER ONLY)

Pataisymai:
- AI nustatymų skaičių laukų CSS: plotis ir reikšmės matomos, nebesuspaustos iki checkbox dydžio.
- AI nustatymai užkraunami ir atidarius puslapį, ir paspaudus meniu.
- Dienos AI limitas 3.00 USD; bendras limitas 4.50 USD.
- Bybit GET užklausų globalus tarpas, 10006/HTTP 429 pakartojimai su didėjančiu laukimu.
- 15m/1h/4h/1D žvakių atsakymų trumpalaikis cache.
- Skenavimo partija pagal nutylėjimą 5 simboliai, mažiausiai 0.25 s tarpas.
- 1h patvirtinimas privalomas; 4h ir 1D neprivalomi. Jei 4h prieinamas ir aiškiai prieštarauja 1h, signalas atmetamas.
- Nėra look-ahead: naudojamos tik užsidariusios žvakės iki 15m signalo žvakės pabaigos.

Diegimas: sustabdykite seną botą. Perkelkite .env, paper_trading.sqlite3 ir, jei norite išlaikyti dabartinį biudžetą, seną ai_settings.json (tačiau patikrinkite, kad daily_budget_usd būtų 3.0).
Numatytas ai_settings.json šiame ZIP yra 3.00/4.50 USD, 650 tokenų, 30 užklausų/val.

Ribojimai: nepatikrinta gyva Bybit apkrova; 847 rinkų pilnas skenavimas vyksta rotuojamomis partijomis, todėl ne visos rinkos patikrinamos kiekviename 15m cikle. 4h/1D trūkumas nebeblokina, tačiau 1h duomenų trūkumas rinką praleidžia. PAPER ONLY – realių pavedimų nėra.
