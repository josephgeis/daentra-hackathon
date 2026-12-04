# Platelet ordering assistant

A tool that tells a hospital blood bank how many platelet units to order each evening. It combines two things the
blood bank already has: the **transfusion appointment calendar** (who is booked for tomorrow) and a **daily
forecast of emergency use** (trauma, ICU, bleeding), plus safety stock sized by a **coverage level** the hospital chooses (recommended: 98%).

**Demo app:** [https://hospital-sim.josephgeis.dev](https://hospital-sim.josephgeis.dev)

## Why it matters

Platelets are stored at room temperature and last only 5–7 days from collection. After testing and shipping,
units reach the hospital with 2–4 days left. Order too many and they expire unused; order too few and a bleeding
patient waits for an emergency delivery. According to Mintz & Sanders(Annals of Clinical and Laboratory Science, 2020), about 16% of U.S. platelets expire before use under the standard five-day shelf life. Many blood banks keep a standing order (a "par level") that is reset about once a month from recent usage. It doesn't know who is booked tomorrow, so it holds a large fixed cushion, and much of that cushion expires.

## Results (simulated)

Simulated 400-bed hospital, test year 2024, mean of 3 simulation seeds. Every policy's coverage level was chosen on
2023 (least waste with shortages on at most 2% of days) and then locked, so 2024 was never used for tuning.
Orders are rounded up to the next whole unit, as the recommender and the app do.

| | Our forecast | Monthly par (typical practice) |
|---|---|---|
| Units expired in 2024, default scenario | **28** (−86%) | 198 |
| Change vs monthly par, across 5 booking scenarios | **−64% to −87%** | |
| Share of ordered units that expire | **0.6–1.9%** | 4.3–6.1% |
| Days with a shortage (of 366) | 5.0–10.3 | 5.0–11.7 |

Read these with the caveats:

- **This is a simulation, not measured savings.** Real hospital transfusion logs aren't public, so the hospital is
  simulated. Its demand is driven by real public data and calibrated to the national blood utilization survey.
- **Waste and shortages trade off.** Both policies aim for shortages on about 2% of days. In the default and
  Wales-audit scenarios our forecast has about 3–4 more shortage days than monthly par (9 vs 5–6); in the
  Parkland and pessimistic scenarios it has fewer. Quote the two numbers together.
- **Most of the gain comes from updating the order daily.** A daily weekday forecast without the calendar already
  cuts waste 41–69% vs monthly par. The appointment calendar then roughly halves what's left when bookings are
  reasonably reliable.

## How the evidence was built

1. **A simulated hospital calibrated to real data.** About 10 platelet units a day (44% booked transfusions, 56%
   emergency), driven by real Utah flu activity and Salt Lake City weather, 2016–2024.
2. **Effect sizes checked against real data**, so the result isn't just reading back made-up numbers. Weekend,
   summer, heat and snow effects on trauma were estimated from NHTSA fatal-crash records, and flu effects on
   hospital census from HHS capacity data. The original simulator overstated flu about 8× and got heat and snow
   the wrong way round; every result was rerun across these effect sizes.
3. **Booked-vs-used rates swept across published values**: the Wales "Where Do Platelets Go" audit and Parkland
   Health infusion no-shows, plus pessimistic and 25%-cancellation stress tests.
4. **Held-out tuning.** Models fit on 2016–2022, coverage levels chosen on 2023, then refit on 2016–2023 and tested on 2024.
5. **Flu and weather were tested and dropped.** Machine-learning models with flu and weather never beat the simple
   weekday average, even at twice the original effect sizes.
6. **What didn't help.** A separate Saturday coverage level, per-weekday uncertainty and shelf-life-aware stock counting
   did not beat a single coverage level, and ordering two days ahead cost more waste for the same shortages.
   The model is close to the limit set by random daily demand.

Full methods, tables and sources: [`platelets/README.md`](platelets/README.md).

## Repository

| Folder | What's in it |
|---|---|
| [`platelets/`](platelets/) | The order model, the hospital simulation, the real-data calibration, sensitivity checks and charts |
| [`platelets/outputs/figures/`](platelets/outputs/figures/) | Ten comparison charts; open [`index.html`](platelets/outputs/figures/index.html) for the gallery |
| [`docs/`](docs/) | The GitHub Pages site: a one-page memo on the model ([`index.html`](docs/index.html)) and the results in charts ([`results.html`](docs/results.html)) |
| [`hospital-sim/`](hospital-sim/) | Demo app that runs the model: a Next.js + SQLite procedure scheduler and supply tracker ([README](hospital-sim/README.md)) |
| [`context/`](context/) | The hackathon brief |

More on the model:

- [`platelets/MODEL_EXPLAINED.md`](platelets/MODEL_EXPLAINED.md): how the model works, its weights, and worked examples.
- [`platelets/USAGE.md`](platelets/USAGE.md): how to call it from the command line or Python on a hospital's own data.

## Run

Python 3.10+:

```
pip install -r requirements.txt
python platelets/src/forecast.py --demo --date 2024-06-11 --on-hand 7 --booked 14   # one evening's order
```

The full pipeline (simulation, calibration, sweeps, charts) is listed under "Run" in
[`platelets/README.md`](platelets/README.md).

The app (Node.js 24+):

```
cd hospital-sim
corepack pnpm install
corepack pnpm dev
```
