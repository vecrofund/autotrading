V5.8.33 – BYBIT RATE LIMIT FIX

Pataisymai:
- Globalus Bybit užklausų tarpas (numatyta 0.25 s).
- HTTP 429 ir Bybit retCode 10006 apdorojami su eksponentiniu laukimu ir pakartojimais.
- Skenavimo partija sumažinta nuo 20 iki 5 rinkų; tarp rinkų 0.40 s pauzė.
- 15m/1h/4h/1D žvakės trumpai kaupiamos cache (90 s), kad nesikartotų tie patys API kvietimai.
- 1h ir 4h išlieka privalomi krypties patvirtinimui; 1D tapo papildomu, neprivalomu kontekstu.
- Nepakankami 1h/4h duomenys reiškia saugų praleidimą ir pakartotinį bandymą, ne sandorį.
- OpenAI biudžeto nustatymai išsaugoti: dienos 1.00 USD, bendras 4.50 USD.
- PAPER ONLY; jokių realių pavedimų.

Pastaba: 847 rinkų pilnas apsukimas užtruks ilgiau, nes užklausos ribojamos sąmoningai. Jei Bybit vis tiek ribos viešą API, kodas palauks ir tęs, bet konkrečios rinkos ciklas gali būti atidėtas.
