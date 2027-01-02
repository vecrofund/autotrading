# AutoTrading PAPER Strategy Lab v1.2

Atskiras, tik skaitantis Python tyrimo skriptas. Jis nekeičia aktyvaus boto, `.env`, SQLite duomenų bazės, pozicijų ar systemd serviso.

## Įdiegimas

```bash
mkdir -p /home/aurimas/autotrading/strategies && unzip -o "$HOME/Downloads/autotrading_strategy_lab_v1_2.zip" -d /home/aurimas/autotrading/strategies && chmod +x /home/aurimas/autotrading/strategies/strategy_lab.py
```

## Paleidimas – visa DB istorija

```bash
DB="/home/aurimas/autotrading/version/v5.8.94/paper_trading.sqlite3"; python3 /home/aurimas/autotrading/strategies/strategy_lab.py --db "$DB" --out-dir /home/aurimas/autotrading/strategies/reports/v1_2_all
```

## Paleidimas – gruodžio 21 d. pagal Lietuvos laiką

```bash
DB="/home/aurimas/autotrading/version/v5.8.94/paper_trading.sqlite3"; python3 /home/aurimas/autotrading/strategies/strategy_lab.py --db "$DB" --date 2026-12-21 --timezone Europe/Vilnius --out-dir /home/aurimas/autotrading/strategies/reports/v1_2_2026-12-21
```

## Numatyti nustatymai

- Equity 250 USDT.
- MARGIN 3% Equity = 7,50 USDT vienam signalui.
- Leverage 10×.
- ROI stebėjimo ribos +40%, +80%, +130% nuo MARGIN.
- Pradinis stopas 1,8 ATR; signalai, kurių stopas viršija 7% kainos, pažymimi `WIDE_STOP` ir neįtraukiami į grąžos statistiką.
- Forward horizontas 4 val.; vieno simbolio cooldown 60 min.
- Komisiniai 0,055% kiekvienai pusei.

## Ką lygina

`CURRENT_GATE`, `CURRENT_GATE_NO_CHASE`, trys SHORT Continuation stiprumo versijos, SHORT Mixed Continuation, SHORT Oversold Breakdown, LONG Confirmation, LONG Mixed Breakout be retesto ir su snapshot pagrindu nustatytu retesto/reclaim patvirtinimu.

Papildomai vertinamas dabartinis valdymas `2R -> BE -> 1,5 ATR trailing`.

## Apribojimai

`market_snapshots` yra maždaug 15 min. mėginiai, ne 1 min. OHLC. Retesto patvirtinimas taip pat tik apytiksliai atkuriamas iš mėginių. Neįtraukiami funding, praslydimas, tikslūs exchange fill, pozicijų persidengimas, maržos limito konkurencija ir koreliacija. Rezultatai skirti palyginimui ir tolesniam PAPER forward-testui, ne automatiniam aktyvaus boto pakeitimui.

`SHORT_OVERSOLD_BREAKDOWN_EXTENDED` yra tik diagnostinis variantas: leidžia RSI<25 breakdown tęsinį iki 4 ATR nuo EMA20. Jis įtrauktas tam, kad tiesiogiai palygintume ankstesnį ONDO atvejį su griežtu no-chase filtru; tai nėra rekomendacija pirkti/parduoti be papildomo patvirtinimo.
