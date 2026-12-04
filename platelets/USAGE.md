# Using the platelet order model

`platelets/src/forecast.py` recommends how many platelet units to order each evening for next-morning delivery.
It is the "Our forecast" policy in the charts (`platelets/outputs/figures/`): it reads the appointment calendar,
follows the recent weekday pattern of emergency use, and adds safety stock for a chosen coverage level.

Requirements: Python 3.10+ with `pandas` and `numpy` (`pip install -r requirements.txt` from the repo root).

## Quick start

Try it on the simulated hospital:

```
python platelets/src/forecast.py --demo --date 2024-06-11 --on-hand 7 --booked 14
```
```
         order: 20
        covers: ['2024-06-12']
  expected_use: 16.8
  safety_stock: 9.7
   order_up_to: 26.5
       on_hand: 7
```

This reads: on the evening of June 11 there are 7 usable units on the shelf and 14 units booked for June 12.
The model expects about 17 units to be used, adds about 10 units of safety stock, and orders 20 to reach 27.

On your own data:

```
python platelets/src/forecast.py --history my_history.csv --date 2024-06-14 --on-hand 9 --booked 12 3
```

| Option | Meaning |
|---|---|
| `--history` | CSV of daily history (format below) |
| `--date` | Evening the order is placed. Default: the last day in the history |
| `--on-hand` | Usable units on the shelf that evening |
| `--booked` | Units booked for tomorrow. On a Friday, give two numbers: Saturday and Sunday |
| `--coverage` | Coverage level in percent: 90, 95, 98, 99, 99.5 or 99.9. The planned chance that the stock covers the day's use (default 98; see "Choosing the coverage level") |
| `--safety-z` | Advanced: the z behind the coverage level, used instead of `--coverage` (default 2.1 = 98%) |
| `--demo` | Use the simulated hospital's history instead of `--history` |

Deliveries follow the simulation's rules: one delivery each morning, none on Sunday. A Friday-evening order
therefore covers Saturday and Sunday. A Saturday-evening order returns `order: 0`.

## Input format

One row per day, consecutive days with no gaps, at least 30 days (a year or more is better):

| Column | Meaning |
|---|---|
| `date` | `YYYY-MM-DD` |
| `units_total` | Platelet units transfused that day |
| `units_scheduled` | Of those, units given to booked (scheduled) patients |
| `units_booked` | Units booked for that day as of the evening before |

```csv
date,units_total,units_scheduled,units_booked
2024-06-10,12,6,9
2024-06-11,9,5,7
```

A blood bank's information system and the infusion or transfusion schedule usually hold all four. The model
treats `units_total - units_scheduled` as emergency use.

## Python

```python
import sys; sys.path.insert(0, "platelets/src")
import pandas as pd
from forecast import PlateletForecaster

history = pd.read_csv("my_history.csv")
model = PlateletForecaster(safety_z=2.1).fit(history)

rec = model.recommend_order(history, order_date="2024-06-14", on_hand=9,
                            booked={"2024-06-15": 12, "2024-06-16": 3})
rec["order"]            # units to order tonight
model.predict(history, "2024-06-12", booked=14)   # (expected units, standard deviation) for one day
```

`fit` learns three things from the history:

- `use_rate`: the share of booked units that actually get transfused.
- `weekday_factor`: how emergency use on each weekday compares with the recent average.
- `dispersion`: how far actual use typically lands from the forecast. This is measured out of sample on the
  last year of the history (or from `calibrate_from=`).

## How it decides

For each day the delivery must cover:

```
expected  = use_rate × units booked  +  weekday_factor × average emergency use over the 28 days ending 2 days before
sd        = sqrt(dispersion × expected)
order     = max(0, total expected + safety_z × combined sd − units on hand)
```

The 28-day window ends 2 days before the target day, so the Friday order for Sunday never uses data it
wouldn't have.

## Choosing the coverage level

The coverage level is the planned chance that the stock covers a day's use. It trades waste against shortages:
higher coverage means fewer shortages and more expired units. You can choose 90, 95, 98, 99, 99.5 or 99.9%.

In code the level is `safety_z`: how many typical forecast errors of safety stock to hold. `forecast.COVERAGE_LEVELS`
lists each level's z, and the app uses the same table. Each z gives its label's coverage, rounded: 99% is z 2.35,
which is 99.06%. `forecast.coverage_to_z(99)` looks a level up, and `forecast.z_to_coverage(z)` gives the exact
coverage of any z.

The default, 98% (z 2.1), is the least-waste setting that kept shortages to 2% of days or fewer in **2023**, with
the model fit on 2016–2022. To choose one for your own hospital:

```python
from forecast import choose_safety_z, z_to_coverage
z = choose_safety_z(history, year=2023)   # fits on years before 2023, replays 2023, returns the best z
print(f"{z_to_coverage(z):.0f}% coverage")
```

To replay any period through the inventory simulator and see the waste and shortages:

```python
from forecast import backtest
model = PlateletForecaster().fit(history[history.date < "2024-01-01"], calibrate_from="2023-01-01")
backtest(history, "2024-01-01", "2024-12-31", safety_z=2.1, model=model)
```

## How well it does (simulated)

Simulated 400-bed hospital, default scenario, one simulation seed, test year 2024. The model was fit on 2016–2023
and the coverage level chosen on 2023, so 2024 was not used to tune anything (the 3-seed average in `README.md` is 27
units expired):

| | Value |
|---|---|
| Units ordered | 4,113 |
| Units expired | 29 (0.7% of units ordered) |
| Days with a shortage | 8 (2.2% of days) |
| Units short | 24 |
| Average units on the shelf at night | 9.4 |

For comparison, a monthly-reset par level ("monthly par") wastes 199 units in the default scenario and 168–218
across the booking scenarios tested, with its coverage level also chosen on 2023 (see `README.md`). These are simulation
results, not measured savings at a real hospital. The hospital's demand is simulated and calibrated to published
data.

## Limits

- **Simulation rules:** next-morning delivery and no Sunday delivery are assumptions. Units arrive with 2–4 days
  of shelf life left. A hospital with a different supplier schedule needs those rules changed in `recommend_order`.
- **Not modelled:** blood-group matching, irradiated or CMV-safe units, and pathogen-reduced products.
- **Emergency surges:** a massive transfusion protocol activation can still cause a shortage. The model plans for
  typical days, not single catastrophic events.
- **No flu or weather input.** Testing showed they don't reduce waste at this hospital's scale (README,
  sensitivity checks).
