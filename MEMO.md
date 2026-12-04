# A platelet ordering model for hospital blood banks

We built a forecasting model that tells a blood bank how many platelet units to order each evening. In a simulated hospital it cut expired platelets by 86% against a typical monthly standing order, with shortages held to about 2% of days. The model is what we are submitting; a small web app shows it working.

Web version with all ten charts: [`docs/`](docs/index.html) (published with GitHub Pages).

## The problem

Platelets last only 5–7 days from collection and usually reach the hospital with 2–4 days left. Order too many and they expire. Order too few and a bleeding patient waits for an emergency delivery. According to Mintz & Sanders (*Annals of Clinical and Laboratory Science*, 2020)[^1], about 16% of U.S. platelets expire before use under the standard five-day shelf life. Many blood banks keep a standing order (a "par level") that is reset about once a month. It does not know who is booked tomorrow, so it holds a large cushion, and much of that cushion expires.

## The model

Every evening the model works out how much stock the hospital needs tomorrow morning and orders the difference:

```
expected use = use rate × units booked for tomorrow
             + weekday factor × average emergency use over the last 28 days
safety stock = z × √(dispersion × expected use)
order        = expected use + safety stock − units on the shelf, rounded up
```

Each part is learned from the hospital's own history, so the same code fits a different hospital once it has that hospital's records:

| Part | Learned value | What it does |
|---|---|---|
| Use rate | 0.65 | Share of booked units that are actually transfused. Turns the appointment calendar into expected use. |
| Emergency level | 28-day mean | Average emergency use over the 28 days ending 2 days before. Tracks slow changes in demand. |
| Weekday factor | 0.99–1.06 | Scales the emergency level by day of the week. Fridays run about 6% high. |
| Dispersion | 1.11 | How far real use lands from the forecast, measured on a year the model was not fitted on. |
| Coverage level | 98% (z 2.1) | The one setting the hospital chooses: the planned chance that stock covers a day's use. 98% was chosen on 2023 data. |

There is no Sunday delivery, so a Friday-evening order covers both Saturday and Sunday. Its safety stock is only about 20% bigger than one day's, because random swings on two days partly cancel.

**A worked example.** On a Tuesday evening 14 units are booked for Wednesday and 7 are on the shelf. Booked use is 0.65 × 14 = 9.1, emergency use is about 7.7, so expected use is 16.8. Safety stock at 98% coverage adds 9.7, for a target of 26.5. The model orders 20, bringing the shelf to 27.

**What it leaves out on purpose.** We tested flu activity, weather, holidays and machine-learning models trained on the same signals. None of them reduced waste in the held-out year, so the model gives them no weight. It stays small enough to explain on one page and to check by hand.

The model is one Python file, [`platelets/src/forecast.py`](platelets/src/forecast.py). It runs from the command line or as a library:

```
python platelets/src/forecast.py --demo --date 2024-06-11 --on-hand 7 --booked 14
```

## The demo app

To show the model in use, a Next.js app ([`hospital-sim/`](hospital-sim/)) runs a simulated hospital with a procedure scheduler and supply tracker. Its Platelet order page runs a TypeScript copy of the model, checked against the Python version by tests, and shows tonight's order and how it was built.

## What data we used

Real hospital transfusion records are not public. So we simulated a 400-bed tertiary and trauma hospital in Salt Lake City, 2016–2024, using about 10 platelet units a day, and built it from real public data:

- **National Blood Collection and Utilization Survey (2021)** for overall use and where platelets are transfused.
- **NHTSA Fatality Analysis Reporting System (FARS):** 24,704 fatal crashes in 8 Mountain West states, 2016–2023, to estimate weekend, holiday, summer, heat and snow effects on trauma.
- **HHS Protect hospital census data** (Utah, 2020–2024) to estimate how flu raises ICU and medical admissions.
- **Utah flu activity** (CDC ILINet) and **Salt Lake City daily weather** (Open-Meteo) to drive day-to-day demand.
- **Booked-versus-used rates** from the Wales "Where Do Platelets Go" audit and Parkland Health infusion no-show rates, plus pessimistic and high-cancellation stress tests.

## Results (simulated)

We compared the model with a typical monthly par level. Both were tuned on 2023 to keep shortages to about 2% of days, then tested on 2024, which was not used for tuning.

| Measure, 2024 | Our model | Monthly par |
|---|---|---|
| Units expired, default scenario (mean of 3 simulated years) | 28 | 198 |
| Change vs monthly par, 5 booking scenarios | −64% to −87% | — |
| Share of ordered units that expire | 0.6–1.9% | 4.3–6.1% |

Most of the gain comes from updating the order daily. The appointment calendar then roughly halves the waste that is left.

## Scope and limitations

- **This is a simulation, not measured savings.** The hospital is simulated and calibrated to public data. We have not validated the model on a real hospital's records.
- **Waste and shortages trade off.** In some scenarios the model has a few more shortage days than the monthly par; in others it has fewer. Read the two together.
- **Delivery rules are assumptions:** one delivery each morning, none on Sunday, 2–4 days of shelf life on arrival.
- **Not modelled:** blood-group matching, irradiated or CMV-safe units, and pathogen-reduced products.
- **Rare surges**, such as a massive transfusion, can still cause shortages. The model plans for typical days.

A real pilot would need a hospital's own history: daily units used, units used by booked patients, and units booked the evening before. The model would refit on that data and choose its coverage level on a held-out year.

## References

[^1]: Mintz & Sanders, *Annals of Clinical and Laboratory Science*, 2020. <https://pubmed.ncbi.nlm.nih.gov/32581035/>
