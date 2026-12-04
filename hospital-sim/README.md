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
4. Record whether an appointment happened independently of confirmation. Each requirement tracks planned units, actual units used, and the quantity used from each selected inventory lot. Inventory lots track used and disposed units separately. Saving or deleting an allocation adjusts each affected lot’s used units by the change. Available units equal lot units minus used and disposed units.

Deleting an appointment also deletes its supply requirements. Patients and supplies with dependent records are protected from deletion.

## API

The collection routes are `/api/patients`, `/api/appointments`, `/api/appointment_supplies`, `/api/inventory`, and `/api/supplies`. Use GET to list records and POST to create one. Append a record ID to read with GET, replace with PUT, or delete with DELETE. POST and PUT accept JSON. IDs are assigned by SQLite. Inventory accepts `units_disposed`. SQLite updates `units_used` when allocations change. Appointments accept `happened` (boolean or 0/1). Requirements calculate `actual_units_used` from `lot_ids` (a JSON object mapping lot IDs to nonnegative whole-unit quantities, for example `{"12": 3, "18": 1}`). When migrating earlier lot lists, a single lot inherits the recorded actual total. Multiple lots start at zero pending allocation, and the recorded actual total is preserved.

## Checks

```sh
corepack pnpm test
corepack pnpm lint
corepack pnpm build
```

Use `corepack pnpm format` to apply Prettier. This prototype is intended for synthetic records on a local machine.
