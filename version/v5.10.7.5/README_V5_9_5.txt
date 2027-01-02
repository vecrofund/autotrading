AUTOTRADING V5.9.5 – PARALLELUS RINKŲ SKENAVIMAS IR AI PATVIRTINIMŲ MATOMUMAS

Pakeitimai:

1. LYGIAGRETUS RINKŲ TIKRINIMAS
- Pasirinktų USDT perpetual valiutų 15m žvakės, indikatoriai ir 1h/4h/1D kontekstas paruošiami per ThreadPoolExecutor.
- Darbuotojų skaičius: ANALYSIS_WORKERS (1–8), numatyta 4.
- Jei vartotojas aiškiai pasirinko mažesnį valiutų rinkinį nei visas Bybit instrumentų sąrašas, skenuojamos visos pasirinktos valiutos; top-liquidity riba taikoma automatiniam numatytam rinkiniui.
- Atviros pozicijos ir manual-close simboliai įtraukiami visada.
- Bybit užklausos paskirstomos per bendrą laiko tarpų tvarkyklę: darbai atliekami lygiagrečiai, bet užklausų pradžia išlieka rate-limited.
- Prekybos sprendimų vykdymas, SQLite rašymas, bendro portfelio keitimai ir AI API iškvietimai lieka nuoseklūs, kad nekiltų bendro balanso lenktynių.

2. SIGNALŲ PATVIRTINIMŲ ISTORIJA
- Kiekvienai naujai uždarytai 15m žvakei išsaugomi visi 5 filtrai abiem kryptimis (LONG ir SHORT): Trend Alignment, Momentum + Volume, EMA20 Pullback, Breakout Confirmation ir Anti-Exhaustion.
- Išsaugomi ir REJECT, ir PASS rezultatai, net jei nebuvo prekybos kandidato.
- Unikalus simbolio, žvakės, krypties ir filtro raktas neleidžia dubliuoti įrašų.
- Nauji įrašai kaupiasi atskiroje Forward PAPER duomenų bazėje; pagrindiniai trade duomenys nekeičiami.

3. AI KONTEKSTAS
- Kai kviečiamas AI, į jo įvestį įtraukiami penkių filtrų LONG/SHORT rezultatai, jų balai ir trumpi paaiškinimai.
- Filtrai yra papildoma diagnostinė informacija, o ne automatinis sandorio leidimas ar pelno garantija.
- LOCAL / HYBRID / AI sprendimų ir rizikos valdymo vykdymas išlieka saugus ir nuoseklus.

4. UI
- Dashboard → Live Analizė rodo tų pačių filtrų suvestinę ir naujausių valiutų LONG/SHORT patvirtinimų lentelę.
- AI analizė puslapyje rodoma ta pati sukaupta PASS/REJECT statistika ir paaiškinimų žurnalas.
- Abiejų puslapių duomenys atnaujinami automatiškai kas 15 sekundžių; botui nauji įrašai kuriami po naujos uždarytos 15m žvakės.
- Aiškiai rodoma darbuotojų skaičius ir valiutų skaičius paskutiniame užregistruotame skenavimo cikle.

Patikros:
- Python sintaksė: PASS.
- Forward PAPER self-test: PASS.
- LENS preview ir visų 10 PASS/REJECT rezultatų išsaugojimo testas: PASS.
- Lygiagretaus rinkos paruošimo testas: PASS (4 vienalaikiai workeriai).
- JavaScript sintaksė: PASS.
- Pilnas Bybit tinklo apkrovos testas ir Flask naršyklės E2E testas šioje aplinkoje neatlikti.

Sauga:
- Versija lieka PAPER-only; nėra realių Bybit pavedimų.
- Nauji LENS filtrai nekeičia pagrindinio boto prekybos taisyklių; jie papildo AI kontekstą ir analizės ekranus.
