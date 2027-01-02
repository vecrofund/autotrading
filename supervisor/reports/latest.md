# Elite Supervisor — WARN

- Ataskaita: `2026-12-29T08:25:00.136895+00:00` UTC
- Aktyvi versija: `V5.10.7.6`
- PAPER DB: `/home/aurimas/autotrading/version/v5.10.7.3/paper_trading.sqlite3`
- systemd būsena: `active`

## Veikimo ir duomenų patikros

- Resource monitor: amžius 8.4 s; bot PID `2386`; dashboard PID `2041`.
- Scanner: 20/424 simbolių; atnaujinta `2026-12-29T08:24:43.238029+00:00`.
- V5.10.7.6 MTF per 24 h: 369 įrašų; ne-OK 10; vėlesnio šaltinio žvakių 0.
- V5.10.7.6 uždaryti PAPER sandoriai: 5; P/L 1.482358 USDT; win rate 80.0%; PF 2.0308.
- Forward PAPER: 1010 uždaryta, 38 atvira; tai atskiri virtualūs portfeliai.

## Išvados

- **WARN** — Aktyvus kodas V5.10.7.6, o PAPER DB yra v5.10.7.3 aplanke. Patikrinti, ar bendrinama istorija numatyta.
- **WARN** — Aktyvios versijos MTF įrašų su ne-OK būsena per 24 h: 10.
- Šie skaičiai yra stebėjimo įrodymai, o ne būsimo pelningumo prognozė. Nepriklausomai Forward PAPER portfeliai nėra faktiniai boto sandoriai.
- Šis prižiūrėtojas tik skaito duomenis. Jis neatidaro sandorių ir nekeičia aktyvaus kodo, strategijos ar DB.

## Forward PAPER strategijos (uždarytų virtualių sandorių suvestinė)

| Strategija | Sandoriai | P/L USDT | Win % | PF |
|---|---:|---:|---:|---:|
| LONG_FILTER_E_VOLUME_ADX | 59 | 26.2345 | 37.29 | 1.5397 |
| LONG_FILTER_H_ALL_THREE | 57 | 25.3519 | 36.84 | 1.6049 |
| LONG_CONFIRMATION | 48 | 20.7404 | 41.67 | 1.5576 |
| LONG_NO_CHASE_VOLUME_12 | 48 | 20.0764 | 31.25 | 1.3818 |
| LONG_FILTER_B_VOLUME_12 | 59 | 16.4184 | 32.2 | 1.2888 |
| LONG_FILTER_C_ADX_30 | 57 | 16.2803 | 29.82 | 1.2949 |
| LENS_PULLBACK_ENTRY | 85 | 8.7198 | 38.82 | 1.1459 |
| SHORT_CONTINUATION_30_12 | 38 | 5.3870 | 28.95 | 1.2049 |
| SHORT_OVERSOLD_BREAKDOWN_EXTENDED | 31 | 2.9211 | 38.71 | 1.1175 |
| LONG_MIXED_BREAKOUT_SIMPLE | 16 | 1.7097 | 50.0 | 1.2583 |
| SHORT_MIXED_CONTINUATION | 4 | -0.9584 | 50.0 | 0.5478 |
| SHORT_CONTINUATION_BASE | 37 | -3.5150 | 21.62 | 0.8739 |
| SHORT_CONTINUATION_35_12 | 44 | -3.9564 | 29.55 | 0.8719 |
| CURRENT_GATE_NO_CHASE | 76 | -4.0334 | 31.58 | 0.9381 |
| LENS_TREND_ALIGNMENT | 14 | -5.6422 | 21.43 | 0.4956 |
| LENS_BREAKOUT_CONFIRMATION | 69 | -6.6712 | 39.13 | 0.8922 |
| CURRENT_GATE_PARTIAL_30_70 | 74 | -15.8248 | 32.43 | 0.7447 |
| CURRENT_GATE | 73 | -16.6952 | 32.88 | 0.7268 |
| LENS_EXHAUSTION_GUARD | 68 | -25.6892 | 25.0 | 0.4897 |
| LENS_MOMENTUM_VOLUME | 53 | -31.6955 | 24.53 | 0.3597 |

## MTF šaltinių amžius pagal timeframe

Uždarytos 1h/4h/1d žvakės amžius gali siekti beveik vieno intervalo trukmę; tai savaime nereiškia pasenusio API atsakymo.

| TF | Įrašai | Ne-OK | Max amžius min | Laukiama riba min | Vėlesnis šaltinis |
|---|---:|---:|---:|---:|---:|
| 1d | 123 | 10 | 1425.0 | 1455 | 0 |
| 1h | 123 | 0 | 45.0 | 75 | 0 |
| 4h | 123 | 0 | 225.0 | 255 | 0 |
