ENTRY INTELLIGENCE V5.10.7.1 – KODO PERŽIŪROS IR PATAISŲ LEIDIMAS
===================================================================

Paskirtis
---------
Tai V5.10.7 priežiūros leidimas po išplėstinės kodo peržiūros. Jis taiso
įvesties validacijos, analizės parserio, pozicijos apskaitos ir duomenų
vientisumo problemas. Jis nekeičia vartotojo aktyvios versijos savaime.

Palaikoma ankstesnė aktyvi versija
----------------------------------
Diegiklis leidžia atnaujinti iš:
  - v5.10.6-mtf2-exit3-entry21
  - v5.10.7

Nauja versija:
  ~/autotrading/version/v5.10.7.1

Pagrindiniai pataisymai
-----------------------
1. AI JSON parseris:
   - teisingai ištraukia JSON iš fenced / tekstu apsuptų atsakymų;
   - atmeta dubliuotus JSON raktus;
   - netinkamas atsakymas virsta saugiu HOLD.
2. AI atsakymų skaičiai:
   - confidence, stop_atr, target_r ir koreguojamos kainos tikrinami kaip
     baigtiniai skaičiai teisinguose intervaluose;
   - bool, NaN, Infinity, neigiamos ir netinkamos kainos negali būti
     palaikytos galiojančiais sprendimais.
3. Entry Gate ir LENS:
   - netinkami / nebaigtiniai indikatoriai atmetami;
   - LENS įrašai normalizuojami pagal kryptį;
   - dubliuoti ar netaisyklingi LENS įrašai negali dirbtinai padidinti
     patvirtinimų skaičiaus.
4. Portfelio rizika ir equity:
   - griežčiau tikrinami atidarytų pozicijų dydžiai, kainos, kryptys ir
     portfelio kotiruotės;
   - neteisinga pozicijos būsena nebegali būti tyliai laikoma LONG ar
     pakeičiama įėjimo kaina.
5. Pozicijos atidarymas:
   - cash, state, liquidation snapshot ir agentų auditas įrašomi vienoje
     SQLite transakcijoje;
   - jei bet kuris įrašas nepavyksta, visa atidarymo transakcija atšaukiama.
6. Pozicijos uždarymas:
   - cash, trade history, cooldown, state reset ir risk snapshot trynimas
     atliekami atominiu būdu;
   - DB klaida negali palikti pinigų įskaitytų, kai pozicija liko atidaryta;
   - netaisyklingas optional liquidation snapshot ignoruojamas;
   - sugadinti exit-stage flag'ai neužblokuoja galimybės uždaryti poziciją,
     bet pažymimi UNKNOWN_STATE.
7. Three-stage exit ir pozicijos kryptis:
   - peak/trough ir exit flag'ų validacija;
   - trūkstama / neteisinga LONG/SHORT kryptis nebeinterpretuojama kaip LONG;
   - sugadintos atviros pozicijos būsena sustabdo to simbolio automatinius veiksmus ir žymima loge;
   - liquidation ir post-TP trailing kainos tikrinamos kaip baigtinės teigiamos reikšmės;
   - neįmanoma įjungti trailing iki BE ar išsaugoti nenuoseklios LONG/SHORT būsenos.
8. Bybit:
   - išlaikomas tik kripto USDT LinearPerpetual naujiems įėjimams;
   - ST special-treatment tag blokuoja naują įėjimą;
   - visų linear tickers atnaujinimas ir esamų senų pozicijų valdymas paliekami
     veikti, įskaitant pozicijas, kurių simboliai jau neleidžiami naujiems įėjimams;
   - instrumentų-info užklausoje naudojami tik Bybit dokumentuoti request laukai
     (category, limit, cursor); USDT quote/settle filtras taikomas atsakymo metaduomenims;
   - instrumentų ir risk-limit puslapiavimas tikrinamas nuo pasikartojančių
     cursor ir nepilnų atsakymų.

Diegiklis
---------
- klonuoja dabartinį aktyvų katalogą į v5.10.7.1;
- išsaugo .env, .venv, PAPER DB, dashboard ir naudotojo nustatymus;
- atnaujina visus su botu susijusius Python modulius kaip vieną versijų rinkinį;
- kopijuoja atnaujintą trade_intelligence.py (ankstesniame V5.10.7 diegimo
  variante ši priklausomybė nebuvo perkopijuojama);
- vykdo py_compile, --self-test, regresijos testus ir DB integrity_check;
- perjungia current tik po lokalių patikrų;
- patikrina, kad veikiantis ai_paper_trader.py procesas paleistas iš naujo
  katalogo;
- automatiškai grąžina seną current nuorodą nepavykus paleidimui;
- nekeičia jokio gyvo pavedimo režimo.

Diegimo komanda
--------------
1. Atsisiųsk PAPER_ENTRY_INTELLIGENCE_V5071_REVIEWED.zip į ~/Downloads.
2. Paleisk pateiktą vienos eilutės komandą pokalbyje.
3. Patikrink VERSION, SERVICE, BOT_CWD ir DB integrity_check rezultatus.

Rankinis rollback
-----------------
bash "$HOME/autotrading/version/v5.10.7.1/rollback_v51071_reviewed.sh"

Svarbūs apribojimai
-------------------
- Nėra absoliučios garantijos, kad programoje neliko nežinomų klaidų.
- Patikros atliktos lokaliai su mock Bybit atsakymais; gyvo Bybit API
  prisijungimo šiame audite neatlikome.
- Jokių biržos pavedimų nebuvo išsiųsta.
- Nepakeistas pozicijų valdymo 15m laikas į 1m. Tai liks atskira būsima
  pataisa po 1m duomenų gavimo / apkrovos testavimo.
- V5.10.7.1 nėra pelningumo garantija ir nekeičia strategijos prognozinio
  pranašumo įrodymais. Tai programinio saugumo ir duomenų vientisumo pataisų
  leidimas.


DIEGIKLIO PATAISA: jei ankstesnė diegimo versija pranešė apie nerastą atominę pozicijos atidarymo transakciją, naudok šį pataisytą INSTALL FIX 1 ZIP. Boto transakcijos kodas buvo, klaidinga buvo diegiklio tekstinė patikra.
