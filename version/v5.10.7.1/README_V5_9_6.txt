AUTOTRADING V5.9.6 — UNIFIED MULTI-TIMEFRAME LIVE ANALYSIS

Pakeitimai:
- Dashboard -> Live Analize dabar yra viena sujungta lentele. Ankstesnė atskira PASS/REJECT apatinė lentelė pašalinta.
- Kiekvienos valiutos eilutėje sujungiami sprendimo įrašas ir naujausias LONG/SHORT patvirtinimų rinkinys.
- Trumpa analizė rodo 15m, 1h ir 4h kryptis, LONG/SHORT PASS skaičių, svarbiausius praėjusius ir atmestus filtrus.
- Užvedus pelės žymeklį ant laiko intervalų santraukos, matomi RSI, ADX, MACD ir Volume kiekviename intervale.
- AI analizės puslapio PASS/REJECT žurnale pridėtas 15m/1h/4h kontekstas.
- AI gauna tuos pačius daugialaikius filtrų rezultatus ir aiškų nurodymą palyginti 15m įėjimo laiką, 1h kryptį ir 4h režimą.
- Kiekvieno filtro patikra vertina tik uždarytas 15m, 1h ir 4h žvakes, suderintas su 15m ciklo uždarymo laiku. Aukštesnio intervalo neuždaryta žvakė nenaudojama (apsauga nuo look-ahead).
- Skenavimo ciklas lieka po naujos 15m žvakės: 15m naudojamas įėjimo laikui, o ne kaip vienintelis analizės intervalas. 1h / 4h pateikia kryptį ir platesnį režimą.
- Rinkų duomenų paruošimas išlieka lygiagretus; bendros DB rašymas ir sandorių vykdymas išlieka nuoseklūs.
- Versijos žymė atnaujinta į V5.9.6.

Svarbu:
- Patvirtinimo PASS nėra pelningumo garantija ir pats savaime neatidaro sandorio.
- 4h konteksto trūkumas reiškia, kad filtrai jo nelaiko patvirtintu; UI turi rodyti NĖRA / UNAVAILABLE.
- Istoriniai v5.9.5 patvirtinimų įrašai išsaugomi. Jų senesnėse eilutėse 15m detali metrika gali būti neprieinama; pilni 15m/1h/4h duomenys kaupiami nuo v5.9.6.
- Pagrindinė prekyba lieka PAPER.

Patikros:
- Python compile: dashboard.py, ai_paper_trader.py, strategy_forward.py
- Node --check: inline dashboard JavaScript
- strategy_forward.self_test(): PASS
- Persisted signal-lens DB round-trip: PASS (15m/1h/4h metrics)
- Multi-timeframe conflict test: PASS (4h priešinga kryptis atmeta pilną Trend Alignment)
