# Platelet ordering: data foundation and simulation

**The hospital is simulated. The outside signals are real.** Real hospital transfusion logs aren't
public, so we simulate one ~400-bed Salt Lake City tertiary/trauma hospital whose daily platelet use
is driven by real public data and calibrated to national survey numbers.

The comparison CSVs and figures under `outputs/` use the original nearest-unit ordering rule.
The current recommender and its [direct backtest](USAGE.md#how-well-it-does-simulated) round orders up.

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

First pass, kept for reference: these settings were picked on 2024 itself (least waste with shortages on ≤2% of
days), so they are optimistic. The held-out results, with every coverage level chosen on 2023 and scored on 2024, are in
check 3 below and are the ones to quote. `outputs/baseline_frontier_test2024.csv` has the full curves:

| Policy | Units ordered | Units expired | Waste % | Short units | Shortage days |
|---|---|---|---|---|---|
| Fixed par level (21/day) | 4,359 | 268 | 6.2% | 20 | 5 |
| Same weekday last week + 11 | 4,375 | 288 | 6.6% | 22 | 7 |
| Calendar + weekday-average emergency | 4,131 | 41 | 1.0% | 18 | 7 |
| Oracle (perfect foresight) | 4,101 | 0 | 0% | 0 | 0 |

## Checking the result isn't circular

The simulator's effect sizes were originally picked by hand, so any finding about them would just read them
back. Three checks follow, then one experiment on improving the model (4):

### 1. Real-data effect sizes (`src/calibrate_real.py` → `outputs/real_effects.csv`)
Estimated with the simulator's exact term definitions:

| Effect | Simulator default | Real estimate (95% CI) | Real data |
|---|---|---|---|
| Flu → ICU patients, per flu_z | 0.17 | 0.022 (0.016–0.029) | HHS Protect, Utah daily non-COVID adult ICU census, Aug 2020–Apr 2024 |
| Flu → medical inpatients, per flu_z | 0.10 | 0.040 (0.032–0.048) | same, non-COVID inpatients |
| Weekend/holiday → trauma | 0.30 | 0.17 (0.15–0.20) | NHTSA FARS, 24,704 fatal crashes, 8 Mountain West states, 2016–2023 |
| Summer → trauma | 0.15 | 0.19 (0.15–0.22) | same |
| Heat (per 8 °C above 27 °C) → trauma | 0.35 | −0.03 (−0.06–0.00) | same, with Open-Meteo daily weather |
| Snow (per 5 cm) → trauma | 0.12 | −0.24 (−0.35 to −0.14) | same: fewer fatal crashes on snowy days |
| Holiday window × summer → trauma | 0.25 | −0.01 (−0.06–0.04) | same |

The simulator overstated flu about 8× for the ICU and got heat and snow the wrong way round. Caveats: fatal crashes
stand in for severe trauma and leave out falls, which ice increases. The flu estimates assume platelet use per
patient is constant.

### 2. Flu/weather effect-strength sweep (`src/sensitivity.py` → `outputs/sensitivity_summary.csv`)
Units expired in 2024, mean of 3 seeds. Each policy's coverage level was chosen on 2023 (least waste with
shortages on ≤2% of days; models fit on 2016–2022), then locked and scored on 2024 (models refit on 2016–2023):

| Flu/weather effect strength | Fixed par | Calendar + weekday avg | GBM, hospital data | GBM + flu & weather |
|---|---|---|---|---|
| none | 268 | 33 | 45 | 51 |
| real-data estimate | 232 | 27 | 41 | 33 |
| real upper CI | 241 | 34 | 54 | 46 |
| as written | 297 | 27 | 39 | 48 |
| 2× as written | 267 | 36 | 41 | 40 |

**Flu and weather never earn their place.** Even at twice the hand-picked effects, the ML models don't beat a
weekday average, and their differences are within seed noise (the 3-seed ranges overlap in every row). At this hospital's scale, daily
emergency demand is dominated by randomness (in 2024, mean about 6.4 units/day, standard deviation about 3.2). The
forecastable part (R² ≤ 0.07) comes mostly from recent census, not outside signals.

### 3. Booked-vs-used rate sweep (`src/calendar_sensitivity.py` → `outputs/calendar_sensitivity_summary.csv`)

Units expired in 2024 / days with a shortage in 2024, mean of 3 seeds. Each policy's coverage level was chosen
on 2023 (least waste with shortages on ≤2% of days, about 7 days) and then locked, so 2024 was never used for
tuning. % change is vs the **monthly par**, the realistic baseline:

| Scenario (share of booked units transfused) | Fixed par (never changes) | **Monthly par** (realistic) | Monthly par by weekday | Weekday avg, no calendar | Calendar + weekday avg |
|---|---|---|---|---|---|
| as written (65%) | 297 / 7.7 | **199 / 5.3** | 118 / 7.3 (−41%) | 75 / 9.0 (−62%) | 27 / 8.3 (−86%) |
| Wales audit (~74%) | 267 / 7.7 | **200 / 5.3** | 120 / 7.3 (−40%) | 62 / 7.7 (−69%) | 23 / 9.0 (−88%) |
| Parkland 16% outpatient no-shows (63%) | 264 / 7.3 | **202 / 10.7** | 173 / 6.7 (−15%) | 58 / 10.3 (−71%) | 46 / 7.0 (−77%) |
| pessimistic (~49%) | 274 / 8.0 | **168 / 12.0** | 112 / 13.3 (−33%) | 98 / 4.7 (−42%) | 58 / 5.7 (−65%) |
| chaotic, 25% cancellations (~40%) | 339 / 4.7 | **218 / 5.0** | 244 / 5.0 (+12%) | 85 / 9.0 (−61%) | 65 / 9.7 (−70%) |

Shortage days land a little either side of the ~7-day target because the coverage levels were set on a different year.
In the default and Wales scenarios our forecast has about 3–4 more shortage days than the monthly par (8–9 vs 5);
in the Parkland and pessimistic scenarios it has fewer. Quote both numbers together.

"Monthly par" is what blood banks typically do: on the 1st of each month, reset the standing order to the
last 28 days' average usage plus safety stock (coverage level swept, best setting kept). It uses past usage only.

Rate sources:
- Wales "Where Do Platelets Go" audit (Welsh health boards): 70% of platelets ordered for a specific patient were
  transfused to that patient, 21% were not and 9% were not recorded. 85% of requests were medical, mostly
  haematology ([report](https://bhnog.wales.nhs.uk/wp-content/uploads/2022/04/Where-Do-Platelets-Go-Report-BT.pdf)).
- Parkland Health oncology infusion center: 16.4% no-show rate (ASCO Quality Training Program, 2020)
  ([PDF](https://old-prod.asco.org/sites/new-www.asco.org/files/content-files/practice-patients/documents/Reducing-Parkland-Medical-Oncology-Infusion-No-Show-Rate.pdf)).
- Vendor-reported (treat with caution): 10–18% same-day infusion cancellations
  ([Becker's / LeanTaaS](https://beckershospitalreview.com/hospital-management-administration/greater-capacity-stronger-care-how-ucsd-moores-cancer-center-reduced-infusion-patients-no-show-rate-by-up-to-50.html)).
- No published platelet-specific "booked for surgery but not transfused" rate was found. The surgical 42% stays
  an assumption, swept from 25% to 55%.

### 4. What didn't help (`src/improvements.py` → `outputs/improvements_summary.csv`)
In one 2024 run, half of our forecast's waste expired on Sundays (Saturday's delivery covers two days) and most
shortages fell on Fridays. We tested whether reshaping the safety stock fixes that. Each variant's settings were tuned
on 2023 and scored on 2024. The table averages all 5 booking scenarios × 3 seeds:

| Variant | Units expired | Shortage days | Units short |
|---|---|---|---|
| **Current model** (one coverage level) | **43.9** | **7.9** | **20.3** |
| Shelf-life-aware stock counting | 43.9 | 7.9 | 20.3 |
| Separate uncertainty per weekday | 45.8 | 9.2 | 25.5 |
| Separate coverage level for the Saturday delivery | 41.5 | 8.5 | 24.5 |
| All three combined | 35.7 | 9.2 | 28.3 |

- **Shelf-life-aware counting** (units expiring after Saturday don't count toward Sunday) changed nothing.
  Such units almost never outnumber Saturday's expected use.
- **Per-weekday uncertainty** made things worse: about 52 days per weekday is too few to estimate 7 spreads.
- **A separate Saturday coverage level** moves the best reachable point on 2024's own curve by about 17% (37 vs 45
  units expired at ≤2% shortage days), but tuning on 2023 captures only 5% of that, with a few more units
  short. That is within seed noise.
- **All three combined** cuts waste 19% but adds 40% more units short: a move along the trade-off curve, not
  a better curve.

The single-coverage-level model is close to the limit set by random daily demand. Further gains would more likely come
from operations the simulator doesn't model: fresher units on Saturday deliveries, passing near-expiry units to
a larger hospital, or an emergency same-day top-up.

**Ordering two days ahead** (`src/two_day.py` → `outputs/two_day_summary.csv`). Each evening's order covers
tomorrow *and* the day after (a Friday order covers Saturday to Monday), still with daily deliveries. Mean of 5
booking scenarios × 3 seeds:

| | 1 day (current) | 2 days ahead |
|---|---|---|
| Tuned on 2023, scored on 2024: units expired / shortage days / units short | 43.9 / 7.9 / 20.3 | 42.5 / 8.2 / 24.4 |
| Least waste on 2024 with shortages on ≤3 days | 69 | 97 |
| … ≤5 days | 57 | 66 |
| … ≤7 days | 45 | 51 |
| … ≤10 days | 37 | 35 |

At the 2% target it ties: tuning gives the two-day policy a negative safety stock that cancels most of the
extra day. For fewer shortages it costs 15–41% more waste. Units arrive with only 2–4 days of life, so stock
bought a day early is older when used; tomorrow's order covers the day after anyway; and day-two demand is
harder to forecast. With daily deliveries, a higher coverage level on tomorrow's order is the cheaper way to cut
shortages (chart 10). Ordering further ahead is only needed where deliveries are less frequent.

### What holds up
1. **Against a realistic, monthly-retuned par level, the calendar-based forecast cuts expired platelets by
   77–88%** under realistic booking rates, 65% in the pessimistic scenario and 70% when a quarter of bookings
   cancel. Every coverage level was tuned on 2023 and tested on 2024. Shortage days stay near the 2% target for every
   policy, though in the default scenario ours has about 8 against the monthly par's 5. A never-changing fixed
   par is a weak strawman (264–339 units); the monthly par (168–218) is the comparison to quote.
2. **Most of that gain comes from updating daily to a weekday pattern that tracks the recent level** (−42% to
   −71% vs monthly par). The appointment calendar then roughly halves what's left when bookings are reasonably
   reliable.
3. **Flu and weather forecasting is not worth it at this scale.** This conclusion holds across every effect size
   tested, including ones tilted in its favour, so it doesn't depend on the made-up numbers.
4. **Reshaping the safety stock doesn't beat a single coverage level** (check 4): the model is close to the limit set by
   random daily demand.

## Figures (`src/make_figures.py` → `outputs/figures/`)
1. `1_headline_units_expired.png`: units expired by policy, with the % change vs monthly par
2. `2_by_booking_scenario.png`: the same comparison under each booked-vs-used scenario
3. `3_waste_vs_shortage_tradeoff.png`: waste-vs-shortage curve for each policy as its coverage level varies
4. `4_cumulative_waste_2024.png`: running total of expired units through the year
5. `5_stock_vs_demand_zoom.png`: six weeks of daily stock vs usage, monthly par vs our forecast
6. `6_flu_weather_no_gain.png`: flu/weather ML adds nothing across effect strengths
7. `7_waste_and_shortage_rates.png`: % of ordered units wasted and % of days with a shortage, by booking scenario
8. `8_what_didnt_help.png`: safety-stock-shape experiments, waste and shortages side by side
9. `9_how_the_order_is_built.png`: one evening's order built step by step (the worked example in `MODEL_EXPLAINED.md`)
10. `10_coverage_level_tradeoff.png`: units expired and shortage days at each coverage level, vs monthly par

## Run
```
pip install -r requirements.txt               # from the repo root
python platelets/src/simulate_hospital.py     # regenerates data/sim (seeded)
python platelets/src/inventory.py             # baseline policy curves -> outputs/
python platelets/src/fetch_real.py            # real data for calibration -> data/real
python platelets/src/calibrate_real.py        # real effect sizes -> outputs/real_effects.*
python platelets/src/sensitivity.py           # flu/weather sweep (~12 min)
python platelets/src/calendar_sensitivity.py  # booked-vs-used sweep (~3 min)
python platelets/src/make_figures.py          # charts -> outputs/figures (~20 s)
python platelets/src/improvements.py          # safety-stock-shape experiments (~10 min)
python platelets/src/two_day.py               # ordering two days ahead (~3 min)
```

## Not used: MIMIC-IV demo
The open MIMIC-IV demo has only 100 ICU patients spread over many years, so it can't give a daily
demand series. Full MIMIC-IV needs credentialed access that won't arrive before the deadline.
