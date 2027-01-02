V5.8.31 – AI SETTINGS

Nauja: kairiajame meniu AI nustatymai. Galima keisti OpenAI analizės įjungimą, dienos ir bendrą boto API išlaidų limitą (0–5 USD), atsakymo tokenų ribą (150–2000), užklausų per valandą ribą (1–600) ir AI atvirų pozicijų valdymą.

Pakeitimai išsaugomi ai_settings.json ir pritaikomi kitą kartą paleidus botą. Nustatymus galima keisti tik sustabdžius botą. Esami API apskaitos įrašai ir paper_trading.sqlite3 išsaugomi.

Svarbu: išlaidų skaičiavimas yra boto vietinis įvertis, ne OpenAI paskyros oficialus limitas. Tikrus modelio tarifus ir paskyros ribas tikrink OpenAI Platform. Jei biudžetas ar užklausų limitas pasiektas, nauji AI sprendimai tampa HOLD; vietiniai SL/TP saugikliai toliau veikia. AI valdymo išjungimas reiškia, kad AI nebesiūlys atvirų pozicijų pakeitimų.

PAPER ONLY – realūs pavedimai nevykdomi.
