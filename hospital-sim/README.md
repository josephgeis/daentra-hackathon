# Hospital Sim

A local procedure scheduler and supply tracker. Use Node.js 24 or newer with Corepack.

```sh
corepack pnpm install
corepack pnpm dev
```

Open [the workspace](http://127.0.0.1:3000). The app creates an empty SQLite database at `data/hospital.sqlite` on first use. Set `HOSPITAL_DB` to use another database file.

Run `corepack pnpm seed` to add fictional patients, a week of procedures, and related supply requirements and inventory lots. The seed runs once per database and preserves subsequent edits.

## Workflow

1. Add a patient and create an appointment with a procedure memo and local date and time.
2. Add supplies to the catalog. Record inventory in lots with unit counts and expiration dates.
3. Add supply requirements to an appointment. Requirements describe planned demand. Planned demand alone does not consume stock.
4. Set the appointment status to booked, happened, or canceled. Confirmation is a separate scheduling field. Each requirement tracks planned units, actual units used, and the quantity used from each selected inventory lot. Inventory lots track used and disposed units separately. Saving or deleting an allocation adjusts each affected lot’s used units by the change. Available units equal lot units minus used and disposed units.

Deleting an appointment also deletes its supply requirements. Patients and supplies with dependent records are protected from deletion.

## Platelet order

The **Platelet order** page (`/platelet-order`, in the sidebar under Supplies) recommends tonight's platelet order for next-morning delivery. It runs the order model from `platelets/` (ported to TypeScript in `lib/platelet-model.ts`) on the platelet history recorded in this app.

- Platelets are the supply described as `Platelets (apheresis unit)`.
- Historical booked units include non-emergency bookings that were later canceled. Upcoming demand excludes known cancellations. Actual use counts only appointments marked happened.
- Use the Emergency tag to record unscheduled demand. When upgrading an existing database, appointments matching the previous `Emergency%` memo rule receive the tag once. Subsequent memo edits have no effect on the forecast.
- Units on the shelf are the available units in platelet lots that expire after tonight.

The page shows the order and how it was built: booked units × the hospital's use rate, plus expected emergency use (28-day average ending 2 days before, adjusted by weekday), plus safety stock for the chosen coverage level, minus units on the shelf. There is no Sunday delivery, so a Friday-evening order covers Saturday and Sunday and a Saturday-evening order is 0. The coverage level (the planned chance that the stock covers the day's use: 90%, 95%, 98%, 99%, 99.5% or 99.9%) can be changed on the page. The page shows the safety stock in units. The model rounds positive net demand up after subtracting shelf stock.

The inventory table holds the current shelf, so units on the shelf are filled in only for the latest recorded evening. To replay an earlier evening, enter that evening's count. Replay uses original booked totals for historical coverage dates because cancellation times are unavailable. A warning reports dates without platelet records in the 28 days ending on the selected evening. Dates without records within the forecast history are treated as zero use.

To load two years of the simulated 400-bed hospital (2023–2024):

```sh
corepack pnpm seed:platelets
```

The seed loads every booked platelet transfusion, each day's emergency use, and inventory lots from replaying the model's nightly orders (2–4 days of shelf life, oldest units used first, leftovers disposed on their expiration date, shortfalls covered by same-day STAT lots). Dates are not shifted. The last recorded day is 2024-12-30. Appointments for 2024-12-31 stay booked because the source lacks cancellation times, so the page opens on the evening of 2024-12-30 using that original booking snapshot. The seed checks that the history the app reads back matches the simulation exactly. Rerun it on a database loaded by the previous seed to recover historical cancellations that uniquely match the original bookings.

`tests/platelet-model.test.ts` checks the TypeScript model against `platelets/src/forecast.py`. Regenerate its fixture with `python platelets/src/export_parity_fixture.py` from the repository root.

## API

The collection routes are `/api/patients`, `/api/appointments`, `/api/appointment_supplies`, `/api/inventory`, and `/api/supplies`. Use GET to list records and POST to create one. Append a record ID to read with GET, replace with PUT, or delete with DELETE. POST and PUT accept JSON. IDs are assigned by SQLite. Inventory accepts `units_disposed`. SQLite updates `units_used` when allocations change. Appointments accept `status` (`booked`, `happened`, or `canceled`) and `emergency` (boolean or 0/1). Requirements calculate `actual_units_used` from `lot_ids` (a JSON object mapping lot IDs to nonnegative whole-unit quantities, for example `{"12": 3, "18": 1}`). When migrating earlier lot lists, a single lot inherits the recorded actual total. Multiple lots start at zero pending allocation, and the recorded actual total is preserved.

## Checks

```sh
corepack pnpm test
corepack pnpm lint
corepack pnpm build
```

Use `corepack pnpm format` to apply Prettier. This prototype is intended for synthetic records on a local machine.
