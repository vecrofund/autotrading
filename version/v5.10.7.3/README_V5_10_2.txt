AutoTrading v5.10.2

Tiksliniai pataisymai:
- Ištaisyta IndexError: No item with that key pozicijos valdymo cikle.
  Priežastis: po rinkos skenavimo pakartotinai įkelta state eilutė neturėjo
  entry_fee lauko, nors ADJUST_SL / fee-adjusted breakeven logika jį skaitė.
- Visi pozicijos valdymo keliai dabar naudoja vieną bendrą state užklausą,
  kurioje yra entry_fee, entry_ts ir visi pozicijos valdymo laukai.
- Pridėta regresinė savitikra, kuri vykdo tikrą state eilutės nuskaitymą,
  patikrina entry_fee lauko pasiekiamumą ir uždaryto sandorio įrašymą.

Sandorių audito atsekamumas:
- Naujiems atidarymams state įraše saugoma build versija, confidence,
  ENTRY GATE priežastis, LOCAL/AI rationale ir pilnas įėjimo analizės JSON.
- Uždarant poziciją, ši informacija nukopijuojama į trades lentelę.
- Į JSON įtraukiami 15m indikatoriai, 1h/4h kontekstas ir visi LENS vertinimai.
- Esami sandoriai ir atidarytos pozicijos neperrašomi; nauji laukai užpildomi
  tik naujoms pozicijoms. Senų sandorių versija lieka nežinoma, jei jos nebuvo
  išsaugota anksčiau.

Saugumas:
- Nepakeisti ENTRY GATE slenksčiai, strategijų signalai, SL/TP formulės,
  pozicijų dydžiai, 8 pozicijų limitas ar PAPER vykdymo režimas.
- DB schema atnaujinama saugiai per CREATE TABLE / ALTER TABLE migracijas.
- Nėra Bybit orderių siuntimo ar API užklausų savitikros metu.

Patikros:
- Python compile: PASS
- --self-test: PASS (be API / exchange užklausų)
- DB migracijos testas su v5.10.1 kopija: PASS; išsaugoti 82 uždaryti sandoriai
  ir 6 atidarytos pozicijos.
