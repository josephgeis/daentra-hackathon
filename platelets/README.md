# Platelet ordering: data foundation and simulation

**The hospital is simulated. The outside signals are real.** Real hospital transfusion logs aren't
public, so we simulate one ~400-bed Salt Lake City tertiary/trauma hospital whose daily platelet use
is driven by real public data and calibrated to national survey numbers.

## Data

| File | What | Source |
|---|---|---|
| `data/external/weather_slc_daily.csv` | Daily max/min temp, precip, snowfall, Salt Lake City, 2016–2025 | Open-Meteo historical archive (real) |
| `data/external/flu_ili_utah_weekly.csv` | Weekly weighted ILI % for Utah, 2012–2024 | CDC ILINet via CMU Delphi FluView API (real) |
| `data/sim/appointments.csv` | ~19.5k booked scheduled transfusions: booking date, appointment date, type, units booked, units actually used | Simulated |
| `data/sim/daily_demand.csv` | Daily units by category (scheduled onc/heme-onc/surgery, emergency ICU-sepsis/medicine/trauma/surgery-OB/massive transfusion) | Simulated |
| `data/sim/features_daily.csv` | Model-ready table, one row per day, 2016–2024, with targets and a `split` column | Built from the above |

Calibration (2021 NBCUS, Free et al., *Transfusion* 2023, [PMC10543447](https://pmc.ncbi.nlm.nih.gov/articles/PMC10543447/)):
2.18M platelet units transfused vs 2.53M distributed (~14% never transfused). Transfusion location mix:
inpatient medicine incl. heme/onc 42%, critical care 21%, outpatient 17%, surgery 15%, ED 5%.
The simulated hospital averages ~10 units/day (44% scheduled, 56% emergency), growing ~2%/yr, with a
COVID elective-care dip in spring 2020.

What drives emergency demand in the simulation: flu activity (ICU/sepsis and medicine), heat, snow,
weekends, holidays and summer (trauma, massive transfusions), and a hidden autocorrelated "census/acuity"
process the model can only see through recent demand.

### Feature rules (no leakage)
Every feature in `features_daily.csv` is knowable the evening before `date`, when the order is placed:
- `booked_*`: units on the transfusion calendar for `date` as of the evening before.
- `wili_reported`: Utah ILI from the *previous* completed week (ILINet publishes with ~1 week lag).
- Weather on `date` stands in for a next-day weather forecast.
- `emerg_lag1`, `emerg_ma7`, `emerg_ma28`, `total_lag7`: past in-hospital demand only.
- Targets: `y_sched_total`, `y_emerg_total`, `y_total_units`.
- Split: **train 2016–2022, validate 2023, test 2024.**

## Ordering simulator (`src/inventory.py`)
One evening order, next-morning delivery, no Sunday delivery (Saturday covers the weekend), units
arrive with 2–4 days of shelf life left, oldest-first issuing, unmet demand = STAT shortage.
A policy returns an order-up-to level; plug a model in with `forecast_column("your_forecast_col")`.

Baseline results on the 2024 test year, picking each policy's least-waste setting that keeps
shortages to ≤2% of days (`outputs/baseline_frontier_test2024.csv` has the full curves):

| Policy | Units ordered | Units expired | Waste % | Short units | Shortage days |
|---|---|---|---|---|---|
| Fixed par level (21/day) | 4,359 | 268 | 6.2% | 20 | 5 |
| Same weekday last week + 11 | 4,375 | 288 | 6.6% | 22 | 7 |
| Calendar + weekday-average emergency | 4,131 | 41 | 1.0% | 18 | 7 |
| Oracle (perfect foresight) | 4,101 | 0 | 0% | 0 | 0 |

Just reading the appointment calendar removes most waste. The next step is a neural net that forecasts
the **emergency** part (from flu, weather, calendar and recent demand) to beat the calendar + average
row, especially on shortage days.

## Run
```
pip install numpy pandas
python platelets/src/simulate_hospital.py   # regenerates data/sim (seeded)
python platelets/src/inventory.py           # baseline policy curves -> outputs/
```

## Not used: MIMIC-IV demo
The open MIMIC-IV demo has only 100 ICU patients spread over many years, so it can't give a daily
demand series. Full MIMIC-IV needs credentialed access that won't arrive before the deadline.
