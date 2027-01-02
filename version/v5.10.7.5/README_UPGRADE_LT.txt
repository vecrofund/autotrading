ENTRY INTELLIGENCE V5.10.7.2 – DASHBOARD BUILD VERSION FIX
============================================================

Paskirtis
---------
Sutvarkyti dashboard šoninio meniu BUILD versijos rodymą. Ankstesnė dashboard.py
turėjo hardcode'intą BUILD V5.10.6, todėl aktyvus procesas iš
version/v5.10.7.1 rodė pasenusią versiją.

Kas pakeista
------------
1. Dashboard BUILD etiketė dabar dinamiškai gaunama iš aktyvaus ROOT katalogo
   pavadinimo (pvz. version/v5.10.7.2 -> BUILD V5.10.7.2).
2. VERSION failas lyginamas su katalogo versija. Jei nesutampa, dashboard
   perspėja žurnale, bet rodo aktyvaus katalogo versiją kaip tiesos šaltinį.
3. Pridėtas GET /api/build-info, kuris grąžina build_version, version_directory
   ir VERSION failo turinį.
4. Flask dashboard renderio regresinis testas tikrina, kad sidebar ir API
   rodo tą pačią versiją.

Svarbu
------
- Šis leidimas skirtas upgrade iš aktyvios version/v5.10.7.1.
- Naujas katalogas: ~/autotrading/version/v5.10.7.2
- Bybit Market Update ir bot'o prekybos logika nekeičiama.
- Išsaugoma PAPER DB, .env, .venv, nustatymai ir kiti aktyvios versijos failai.
- Diegimas sustabdo service, klonuoja dabartinį katalogą, pakeičia dashboard.py
  ir VERSION, paleidžia testus, patikrina DB, perjungia current ir patikrina abu
  procesus.
- Jei testas ar paleidimas nepraeina, atliekamas rollback į v5.10.7.1.
- SHA256 kontrolinė suma nenaudojama; atliekama ZIP struktūros patikra.
- Šis paketas nekelia naujos trading strategijos: jis taiso UI versijos etiketę.

Diegimas
--------
Atsisiųsk PAPER_ENTRY_INTELLIGENCE_V5072_BUILD_LABEL.zip į ~/Downloads ir
paleisk žemiau esančią vienos eilutės komandą (taip pat įtraukta į atskirą
INSTALL_ONE_LINER.txt).

Po diegimo patikrink:
  http://127.0.0.1:8765/api/build-info

Tikėtinas atsakymas:
  {"ok":true,"build_version":"V5.10.7.2",
   "version_directory":"v5.10.7.2","version_file":"5.10.7.2"}

Rollback:
  bash "$HOME/autotrading/version/v5.10.7.2/rollback_v51072.sh"
