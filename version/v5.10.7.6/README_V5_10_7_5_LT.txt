AUTOTRADING — V5.10.7.5 ĮĖJIMO FILTRAI
=====================================

Paskirtis
---------
V5.10.7.5 sugriežtina naujų SHORT PAPER pozicijų įėjimo laiką po ACEUSDT SHORT
peržiūros. LONG įėjimo vietos taisyklė lieka tokia pati.

ĮĖJIMO TAISYKLĖS
----------------
1. Iš penkių krypties LENS vis dar reikia bent `ENTRY_MIN_LENS_PASSES` (pagal
   nutylėjimą 2) patvirtinimų.
2. SHORT įėjimui tarp praėjusių LENS privalo būti bent vienas įėjimo vietos
   patvirtinimas:
   - `LENS_PULLBACK_ENTRY` — kaina grįžo į EMA20 zoną;
   - `LENS_BREAKOUT_CONFIRMATION` — patvirtino support/resistance pramušimą.
   Jei abu neigiami, naujas sandoris blokuojamas ir įraše pateikiamos abiejų
   filtrų atmetimo priežastys. SHORT taip pat privalo praeiti
   `LENS_EXHAUSTION_GUARD`. LONG LENS taisyklės nekeičiamos.
3. SHORT išsekimo apsauga skaito užsidariusių 1 h ir 4 h žvakių RSI. SHORT
   blokuojamas, kai abu RSI mažesni už `ENTRY_HTF_RSI_EXHAUSTION_LOW` (numatyta
   30). Trūkstamas arba netinkamas 1 h / 4 h RSI blokuoja naują SHORT.
4. Naujo įėjimo PAPER fill’ui naudojama šviežia Bybit Last kaina, ne užsidariusios
   15 min. signalo žvakės kaina. Įėjimas blokuojamas, jei Last kaina nuo signalo
   užsidarymo nutolusi daugiau nei `ENTRY_MAX_SIGNAL_GAP_ATR` (numatyta 0,5 ATR)
   arba gyvos kainos nepavyksta gauti. Signalo close, Last, atstumas ir fill
   įrašomi į `entry_analysis_json`.
5. Šios taisyklės taikomos naujiems įėjimams. Jos neuždaro jau atidarytų
   pozicijų ir nekeičia jų stopų ar 3 etapų išėjimo valdymo.

ACEUSDT PAVYZDYS
----------------
ACE įėjimo metu SHORT turėjo 3/5 LENS, bet Pullback ir Breakout abu buvo atmesti;
1 h RSI buvo 27,57, 4 h RSI — 26,99. V5.10.7.5 įėjimą blokuotų dviem
nepriklausomomis priežastimis: nėra nei pullback, nei pramušimo patvirtinimo,
o abu aukštesnių periodų RSI rodo išsekimą.

Retrospektyviai ši taisyklė atmestų 4 iš 14 uždarytų V5.10.7.4 SHORT sandorių;
jų bendra P/L buvo −2,62 USDT. Visi 7 LONG sandoriai liktų nepakeisti. Vienos
dienos imtis maža, todėl tai nėra pelningumo įrodymas. Reikia rinkti naują
Forward PAPER imtį ir vertinti atmestus signalus kartu su atidarytais sandoriais.

ONTUSDT IR VISOS ATVIROS POZICIJOS
---------------------------------
ONT įėjo su 3/5 LENS ir BREAKOUT patvirtinimu, todėl vien pullback/breakout
taisyklė jo neužblokuotų. Tačiau 15m kaina buvo 1,97 ATR nuo EMA20; Pullback ir
Anti-Exhaustion abu nepraėjo. V5.10.7.5 jį atmestų dėl privalomo
`LENS_EXHAUSTION_GUARD`. DB taip pat rodo, kad senasis PAPER fill buvo skaičiuotas
nuo 15m close 0,02907, nors grafiko įėjimo minutės intervalas buvo 0,02913–0,02918.
Naujas fill naudoja gyvą Last ir 0,5 ATR signalo nuokrypio ribą.

01:20 Vilniaus laiku DB turėjo 12 atvirų SHORT pozicijų; nauji SHORT filtrai
retrospektyviai būtų blokavę 5 jų pradinius setup’us: DOGE, HBAR, VET, ACE ir ONT.
Pagal tuo metu išsaugotus mark’us jų bendra nerealizuota P/L, atėmus entry fee,
buvo apie −6,15 USDT (be galimo uždarymo mokesčio ar finansavimo).
Atviros pozicijos liks valdomos pagal jų išsaugotą stopo politiką; šis leidimas
jų neuždaro.

DIEGIMAS IR DB
-------------
- Diegiklis sustabdo `autotrading.service`, nukopijuoja dabartinį versijos
  katalogą į `version/v5.10.7.5`, pakeičia boto failą, perjungia `current` ir
  paleidžia servisą tik jei jis veikė prieš diegimą.
- `.env` ir `DB_PATH` neliečiami. Esami sandoriai ir duomenų bazė lieka ten,
  kur yra dabar.
- Rankiniam grįžimui naudok `rollback_v51075.sh` naujame versijos kataloge.
- Automatinių testų šiame leidimo paruošime nepaleidau.
