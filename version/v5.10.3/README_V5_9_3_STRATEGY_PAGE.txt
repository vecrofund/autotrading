AUTOTRADING V5.9.3 – STRATEGIJŲ IR ANALIZĖS PUSLAPIO ATNAUJINIMAS

STRATEGIJŲ PUSLAPIS
- Vienas bendras strategijų puslapis, sugrupuotas pagal projekto versiją.
- Kiekvienoje versijoje viena eilutė vienam unikaliam strategijos raktui.
- Vienodi Testo 1 ir Testo 2 stulpeliai: signalai, užbaigti, nepilni, Win Rate,
  vidutinis ROI, Profit Factor, Net P/L ir Max Drawdown.
- Tikslios dublikatų kopijos pašalinamos pagal canonical strategy key.
  Jei skirtingų raktų rodomi vardai sutampa, vardas papildomas kryptimi/raktu.
- Strategijų įrašai, kurie dar neturi atskiros versijos žymos, priskiriami
  tuo metu aktyviausiai projekto versijai. Senesnių versijų rezultatai
  automatiškai neatspėjami ir jiems nesukuriamos išgalvotos etiketės.
- Virš lentelės rodomi strategijų skaičiaus, istorinių signalų, Forward PAPER
  testų ir tikros PAPER sąskaitos bendri rodikliai.

TESTAS 1 – ISTORINĖ DUOMENŲ BAZĖ
- Strategy Lab paleidžiamas automatiškai paleidus dashboard servisą.
- Testas skaito visus market_snapshots įrašus nuo pirmo iki naujausio.
- Kai duomenų bazėje atsiranda naujesnis snapshot, visas istorinis testas
  pakartojamas ne dažniau kaip kas 15 minučių.
- Šiuo metu tai snapshot pagrindu atliktas testas, o ne tikslus OHLC žvakių
  backtestas. Istorinis Max Drawdown neskaičiuojamas ir rodomas kaip „—“.
- Istorinių „nepilnų“ skaičius apima CENSORED + NO_FOLLOWUP; Wide Stop
  atmetimai neįtraukiami į užbaigtų testų statistiką.

TESTAS 2 – NUOLATINIS FORWARD PAPER
- Atskiras virtualus testavimo variklis ir DB:
  ~/autotrading/strategies/forward_paper.sqlite3
- Strategijos vertinamos po kiekvienos apdorotos naujos 15 min. žvakės.
- Puslapis automatiškai persikrauna kas 15 sekundžių, rankinis refresh nereikalingas.
- Tikros PAPER sąskaitos sandorių P/L rodomas atskirai, nes pagrindinėje
  trades lentelėje nėra strategijos rakto; šis P/L nepriskiriamas eksperimentams.

VERSIJŲ ISTORIJA
- Versijų snapshot saugomi ne versijos aplanke, kad atnaujinimas jų neištrintų:
  ~/autotrading/strategies/strategy_version_history.sqlite3

AI ANALIZĖS PUSLAPIS
- Penki LENS signalų kokybės filtrai perkelti iš Strategijų puslapio į AI analizę.
- Ten rodomi PASS/REJECT suvestiniai rodikliai ir naujausių vertinimų žurnalas.
- Į AI analizę taip pat įtraukta sandorių sprendimų laiko juosta su sprendimais,
  rinkos snapshot įrašais, ENTRY ir EXIT įvykiais.

PATIKROS
- Python sintaksės patikra: PASS.
- Dashboard įterpto JavaScript sintaksės patikra (Node): PASS.
- strategy_forward.self_test(): PASS.
- Strategy Lab atliktas su įkeltu SQLite failu: 9 373 snapshot įrašai,
  575 simboliai, 815 BUY/SELL kandidatų.
- Pilnas Flask HTTP maršrutų testas šioje laikinoje aplinkoje neatliktas,
  nes joje neįdiegtas Flask. Projekte Flask nurodytas requirements.txt faile.
