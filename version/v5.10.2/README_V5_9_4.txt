AUTOTRADING V5.9.4 – STRATEGIJŲ REZULTATŲ PUSLAPIO PATOBULINIMAS

STRATEGIJŲ PUSLAPIS
- Pašalinti naudotojo sąsajos pavadinimai „Testas 1“ ir „Testas 2“.
- Viena standartizuota, kompaktiška lentelė kiekvienai versijai:
  strategija, tipas/kryptis, visa istorija, nuolatinis PAPER, valdymas.
- Istorinių ir Forward PAPER rodikliai pateikiami tais pačiais pagrindiniais matavimo
  laukais; papildomos detalės pasiekiamos išskleidus strategijos informaciją.
- Kiekvienoje strategijoje pateikiamas +40 %, +80 %, +130 % ROI ir
  2R → BE → 1,5 ATR trailing scenarijų palyginimas.
- Versijų grupės rodomos chronologine tvarka: senesnės viršuje, naujausia apačioje.
- Išsaugoma išskleisto strategijos detalių kortelės būsena periodinio atnaujinimo metu.
- Pridėta scenarijų vertinimo žyma. „Perspektyvus · 3/4“ reiškia bent 3 teigiamus
  iš 4 modeliuojamų išėjimo scenarijų ir bent 10 pradinių signalų; tai nėra
  pelningumo garantija ar patvirtinimas realiai prekybai.
- Pagrindinio boto PAPER P/L atskirtas nuo strategijų virtualių sąskaitų P/L.

NAUJA STRATEGIJA
- LONG_NO_CHASE_VOLUME_12: priimtas CURRENT_GATE BUY kandidatas, kaina 0–1,5 ATR
  virš EMA20, RSI ≤75 ir Volume ratio ≥1,2×.
- Strategija įtraukta į istorinio Strategy Lab ir izoliuotą Forward PAPER.
- Ji yra eksperimentinė ir neįjungiama į pagrindinio boto gyvą prekybos logiką.

DUOMENŲ IR ISTORIJOS SAUGOJIMAS
- Versijų istorija išlieka išorinėje DB: ~/autotrading/strategies/strategy_version_history.sqlite3
- Naujos versijos snapshot įrašomas po ankstesnių versijų, todėl naujausia versija
  rodoma sąrašo apačioje.
- Forward PAPER DB ir konfigūracija laikomos už versijos aplanko ribų.

TIKRINIMAS
- Strategy Lab vykdomas per visą turimą market_snapshots istoriją.
- Patikrinami +40 %, +80 %, +130 % ROI ir 2R → BE → ATR trailing išėjimo scenarijai.
- Snapshot testas nėra OHLC žvakių tikslumo backtestas; finansavimo mokesčiai,
  praslydimas ir realus orderių fill nėra pilnai modeliuojami.
- Nauja strategija lieka PAPER eksperimente, kol sukaups pakankamą naujų sandorių imtį.

DUOMENŲ BAZĖS PALYGINIMAS (įkelta v5.9.3 DB)
- 9 430 rinkos snapshot įrašų, 575 simboliai, 815 BUY/SELL kandidatų.
- No-Chase: teigiamas PF 3 iš 4 išėjimo scenarijų (+40 %: 1,72; +80 %: 1,49;
  +130 %: 0,61; 2R/trailing: 1,09), todėl rodomas kaip perspektyvus, nepatvirtintas kandidatas.
- LONG Filter B · Volume ≥1.2: teigiamas PF 3 iš 4 scenarijų (+40 %: 2,61;
  +80 %: 1,32; +130 %: 0,00; 2R/trailing: 1,30), taip pat kandidatas.
- LONG No-Chase + Volume ≥1.2: 6 signalai; teigiamas +40 %, +80 % ir
  2R/trailing modeliuose, bet ne +130 % modelyje. Pažymimas kaip maža imtis.
- Nė viena pakankamos imties strategija nebuvo teigiama visuose keturiuose
  modeliuotuose išėjimo scenarijuose. Dėl to automatiškai nepažymima kaip
  patvirtinta pelninga ir neaktyvinama pagrindiniame prekybos variklyje.
