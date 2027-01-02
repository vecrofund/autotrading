V5.8.32 – AI biudžeto ir nustatymų pataisa

- Numatytasis dienos OpenAI API limitas pakeistas į 1.00 USD.
- Bendras limitas paliktas 4.50 USD, kad neviršytų vartotojo turimo 5 USD kredito.
- AI nustatymų laukai patikimiau užpildomi ir rodomi.
- AI naudojimo lange atskirai rodoma bendra ir šiandienos (UTC) išlaidų suma bei likutis pagal limitus.
- Dienos limito HOLD pranešime rodoma sunaudota suma ir limitas.
- Jei šiandien jau išleista daugiau nei 1 USD, AI liks sustabdytas iki UTC dienos pasikeitimo arba kol dienos limitas bus padidintas. Istorinės išlaidos nenulinamos.

Svarbu: išlaidos yra boto apskaičiuotas įvertis pagal API tokenų naudojimą ir modelio kainodarą, ne oficiali OpenAI sąskaita. PAPER ONLY.

Įdiegimas: sustabdyti botą, išsaugoti esamą .env ir paper_trading.sqlite3, įdiegti šio ZIP kodą, perkelti .env ir DB į naują aplanką, paleisti dashboard.py.
