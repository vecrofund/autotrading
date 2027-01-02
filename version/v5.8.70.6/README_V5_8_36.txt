V5.8.36 – GREITESNIS RINKŲ SKENAVIMAS

- Rinkos rikiuojamos pagal Bybit 24h turnover (apyvartą), ne abėcėlę.
- 20 rinkų vienoje partijoje.
- 100 didžiausios apyvartos rinkų tikrinamos prioritetiškai.
- Likusios rinkos tikrinamos fone: kas penktame cikle, po vieną partiją.
- Atviros pozicijos tikrinamos kiekviename cikle.
- 1h/4h/1D duomenys užklausiami tik kai 15m vietinis filtras randa kandidatą arba yra atvira pozicija.
- Išsaugoti API rate-limit retry/cache, AI dienos 3.00 USD ir bendras 4.50 USD limitai.
- PAPER ONLY; realių pavedimų nėra.

Pastaba: tai mažina bereikalingų užklausų skaičių ir pirmiausia tikrina likvidžiausias rinkas.
Neužtikrina pelningumo ir negarantuoja, kad visos 847 rinkos bus patikrintos per vieną 15m žvakę.
