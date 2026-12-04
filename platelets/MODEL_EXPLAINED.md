# How the platelet order model works

Every evening the model recommends how many platelet units to order for next-morning delivery. It adds up
what's booked for tomorrow, a guess at emergency use and some safety stock, then subtracts what's already on
the shelf.

The code is in [`src/forecast.py`](src/forecast.py). How to run it is in [`USAGE.md`](USAGE.md). The
numbers below were learned from the simulated hospital's 2016–2023 history.

## The formula

```
expected use = 0.65 × units booked for tomorrow
             + weekday factor × average emergency use over the last 28 days
safety stock = 2.1 × √(1.11 × expected use)          (2.1 = the z for 98% coverage)
order        = expected use + safety stock − units already on the shelf
```

## The weights

| Part | Value | What it means | Code |
|---|---|---|---|
| **Use rate** | **0.65** | About 65% of booked units actually get transfused. The rest are cancelled or turn out not to be needed. | [`forecast.py:82-83`](src/forecast.py#L82-L83) |
| **Emergency level** | 28-day average, ending 2 days ago | Each of the last 28 days counts equally (1/28 each). The 2-day gap means a Friday order never relies on data it wouldn't have yet. | [`forecast.py:36`](src/forecast.py#L36), [`forecast.py:52-58`](src/forecast.py#L52-L58) |
| **Weekday factor** | Mon 1.02, Tue 0.99, Wed 1.01, Thu 1.02, **Fri 1.06**, Sat 1.02, Sun 1.01 | Scales the emergency average by day of the week. Fridays run about 6% above average. | [`forecast.py:84-86`](src/forecast.py#L84-L86) |
| **Dispersion** | 1.11 | How far real use lands from the forecast, measured on a year the model wasn't fitted on. | [`forecast.py:73-79`](src/forecast.py#L73-L79) |
| **Coverage level** | 98% (z = 2.1) | The planned chance that the stock covers the day's use. Higher coverage holds more safety stock: fewer shortages, more waste. The model turns it into a multiplier z on the typical forecast error (98% → 2.1; 99% → 2.35). 98% was chosen on 2023 as the least waste that kept shortages to 2% of days or fewer. | [`forecast.py:38`](src/forecast.py#L38) |

Where the parts are combined:

- [`forecast.py:94-95`](src/forecast.py#L94-L95) adds the booked part and the emergency part.
- [`forecast.py:97-102`](src/forecast.py#L97-L102) adds the uncertainty.
- [`forecast.py:104-120`](src/forecast.py#L104-L120) turns it into an order and handles the two-day Saturday
  delivery.

The model gives **zero weight to flu, weather and holidays**. We tested them, and they didn't reduce waste
(see `README.md`, check 2).

## Example 1: a normal Tuesday evening

7 units are on the shelf, and 14 units are booked for Wednesday.

| Step | Calculation | Units |
|---|---|---|
| Booked part | 0.65 × 14 | 9.1 |
| Emergency part | recent average ≈ 7.6 × Wednesday factor 1.01 | 7.7 |
| **Expected use** | 9.1 + 7.7 | **16.8** |
| Safety stock (98% coverage) | 2.1 × √(dispersion × 16.8) | 9.7 |
| Target stock | 16.8 + 9.7 | 26.5 |
| **Order** | 26.5 − 7 on shelf | **20** |

## Example 2: a Friday evening

9 units are on the shelf. 12 units are booked for Saturday and 3 for Sunday. There's no Sunday delivery, so
this one order has to cover both days.

| Step | Units |
|---|---|
| Booked part: 0.65 × (12 + 3) | 9.8 |
| Emergency part, Saturday plus Sunday | 14.4 |
| **Expected use** | **24.2** |
| Safety stock for two days | 11.6 |
| **Order**: 24.2 + 11.6 − 9 | **27** |

The safety stock for two days is only about 20% bigger than for one day, not double. Random ups and downs on
two separate days partly cancel out.

To reproduce both examples:

```
python platelets/src/forecast.py --demo --date 2024-06-11 --on-hand 7 --booked 14
python platelets/src/forecast.py --demo --date 2024-06-14 --on-hand 9 --booked 12 3
```

The command line refits the model on all history up to the chosen date. That's why the safety stock in the
examples (9.7) is a little bigger than the 2016–2023 weights in the table would give (about 9.1).

## What this shows

- **The appointment calendar is the strongest signal.** Booked units make up about two-thirds of expected
  use. The model doesn't just ask "what did we use last month?", it asks "who's coming tomorrow?" Standing par
  levels can't do that.
- **Weekday factors barely matter for emergencies.** They range from 0.99 to 1.06, so emergency use is nearly
  flat across the week in this simulation. The emergency part mainly tracks the recent level, updated daily.
- **Only two settings are hand-set design choices:** the 28-day window and the 2-day gap. The coverage level
  is tuned on a held-out year (2023), and everything else is learned from the hospital's own history. For a real
  hospital, `fit()` relearns them from that hospital's data.

All numbers come from a simulated 400-bed hospital calibrated to published data. They are not measurements
from a real hospital.
