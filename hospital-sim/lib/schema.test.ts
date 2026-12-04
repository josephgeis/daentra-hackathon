import { dailySupplies } from "./daily-supplies.ts";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import * as routes from "../app/api/[resource]/[[...key]]/route.ts";
import { db } from "./db.ts";
import type { Table } from "./schema.ts";

function request(
  method: keyof typeof routes,
  resource: string,
  id?: number,
  body?: unknown,
) {
  const req = new Request("http://localhost/api/" + resource, {
    method,
    body: JSON.stringify(body),
  });
  return routes[method](req, {
    params: Promise.resolve({
      resource,
      key: id === undefined ? undefined : [String(id)],
    }),
  });
}

test("SQLite CRUD, input validation and foreign-key relationships", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "hospital-sim-"));
  const path = join(dir, "hospital.sqlite");
  const previous = process.env.HOSPITAL_DB;
  process.env.HOSPITAL_DB = path;
  t.after(() => {
    db().close();
    if (previous === undefined) delete process.env.HOSPITAL_DB;
    else process.env.HOSPITAL_DB = previous;
    rmSync(dir, { recursive: true, force: true });
  });

  const legacy = new DatabaseSync(path);
  legacy.exec(`CREATE TABLE patients(id INTEGER PRIMARY KEY,name TEXT NOT NULL,weight REAL NOT NULL,height REAL NOT NULL,birthdate TEXT NOT NULL,sex TEXT NOT NULL);
    CREATE TABLE appointments(id INTEGER PRIMARY KEY,memo TEXT NOT NULL,patient INTEGER NOT NULL REFERENCES patients(id),date_time TEXT NOT NULL,confirmed INTEGER NOT NULL,happened INTEGER NOT NULL DEFAULT 0 CHECK(happened IN (0,1)));
    CREATE TABLE inventory(id INTEGER PRIMARY KEY,supply_id INTEGER NOT NULL REFERENCES supplies(id),units INTEGER NOT NULL,expiration TEXT NOT NULL,units_used INTEGER NOT NULL DEFAULT 0 CHECK(units_used >= 0),units_disposed INTEGER NOT NULL DEFAULT 0 CHECK(units_disposed >= 0));
    CREATE TABLE appointment_supplies(id INTEGER PRIMARY KEY,appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,supply_id INTEGER NOT NULL REFERENCES supplies(id),units INTEGER NOT NULL,actual_units_used INTEGER NOT NULL DEFAULT 0 CHECK(actual_units_used >= 0),lot_ids TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(lot_ids) AND json_type(lot_ids)='array'),UNIQUE(appointment_id,supply_id));
    INSERT INTO patients VALUES (1,'Legacy patient',68,170,'2000-01-01','Unknown');
    INSERT INTO appointments VALUES (1,'emergency: legacy',1,'2026-12-31T09:30',0,1),
      (2,'Routine visit',1,'2027-01-01T09:30',1,0);
    PRAGMA user_version=1;`);
  legacy.close();
  assert.deepEqual(await (await request("GET", "appointments")).json(), [
    {
      id: 1,
      memo: "emergency: legacy",
      patient: 1,
      date_time: "2026-12-31T09:30",
      confirmed: 0,
      emergency: 1,
      status: "happened",
    },
    {
      id: 2,
      memo: "Routine visit",
      patient: 1,
      date_time: "2027-01-01T09:30",
      confirmed: 1,
      emergency: 0,
      status: "booked",
    },
  ]);
  db().exec("DELETE FROM appointments; DELETE FROM patients;");

  async function exercise(
    table: Table,
    fields: Record<string, unknown>,
    changed: Record<string, unknown>,
  ) {
    const created = await request("POST", table, undefined, fields);
    assert.equal(created.status, 201, table);
    const row = await created.json();
    assert.ok(Number.isSafeInteger(row.id));
    assert.deepEqual(await (await request("GET", table)).json(), [row]);
    assert.deepEqual(await (await request("GET", table, row.id)).json(), row);
    const updated = await request("PUT", table, row.id, { ...row, ...changed });
    assert.equal(updated.status, 200);
    assert.deepEqual(await updated.json(), { ...row, ...changed });
    return row.id as number;
  }
  const foreignRequest = new Request("http://localhost/api/supplies", {
    method: "POST",
    headers: { origin: "https://other.example" },
    body: JSON.stringify({ description: "Blocked" }),
  });
  assert.equal(
    (
      await routes.POST(foreignRequest, {
        params: Promise.resolve({ resource: "supplies" }),
      })
    ).status,
    403,
  );
  const patient = await exercise(
    "patients",
    {
      name: "Test patient",
      height: 170,
      weight: 68,
      birthdate: "2000-02-29",
      sex: "Unknown",
    },
    { weight: 69.5 },
  );
  const supply_id = await exercise(
    "supplies",
    { description: "Procedure pack" },
    { description: "Sterile pack" },
  );
  const appointmentFields = {
    date_time: "2027-01-01T09:30",
    memo: "",
    confirmed: false,
    patient,
  };
  const appointment_id = await exercise("appointments", appointmentFields, {
    confirmed: 1,
    emergency: 1,
    status: "happened",
  });
  for (const invalid of [{ status: "pending" }, { emergency: "true" }]) {
    assert.equal(
      (
        await request("PUT", "appointments", appointment_id, {
          ...appointmentFields,
          ...invalid,
        })
      ).status,
      400,
    );
  }
  const legacyAppointment = await request("POST", "appointments", undefined, {
    ...appointmentFields,
    happened: true,
  });
  assert.equal(legacyAppointment.status, 400);
  assert.match((await legacyAppointment.json()).error, /Use status/);
  const appointment = await (
    await request("PUT", "appointments", appointment_id, appointmentFields)
  ).json();
  assert.equal(appointment.status, "happened");
  assert.equal(appointment.emergency, 1);
  const lot = await exercise(
    "inventory",
    { supply_id, units: 0, expiration: "2027-12-31" },
    { units: 8, units_disposed: 1 },
  );
  const inventoryFields = {
    supply_id,
    units: 8,
    expiration: "2027-12-31",
    units_disposed: 1,
    units_used: 99,
  };
  const manualUpdate = await request("PUT", "inventory", lot, inventoryFields);
  assert.equal((await manualUpdate.json()).units_used, 0);
  const manualCreate = await request(
    "POST",
    "inventory",
    undefined,
    inventoryFields,
  );
  const createdLot = await manualCreate.json();
  assert.equal(createdLot.units_used, 0);
  await request("DELETE", "inventory", createdLot.id);
  db().prepare("UPDATE inventory SET units_used=2 WHERE id=?").run(lot);
  const requirement = { appointment_id, supply_id, units: 2 };
  const need = await exercise("appointment_supplies", requirement, {
    units: 3,
    actual_units_used: 2,
    lot_ids: { [lot]: 1, 999: 1 },
  });

  const legacyUpdate = await request("PUT", "appointment_supplies", need, {
    ...requirement,
    units: 3,
  });
  const preserved = await legacyUpdate.json();
  assert.deepEqual(preserved.lot_ids, { [lot]: 1, 999: 1 });
  assert.equal(preserved.actual_units_used, 2);
  for (const invalid of [
    { lot_ids: [1.5] },
    { lot_ids: { "0": 1 } },
    { lot_ids: { "1": -1 } },
    { lot_ids: { "1": 0.5 } },
    { lot_ids: "[1]" },
    { lot_ids: [0] },
    { lot_ids: { "1": Number.MAX_SAFE_INTEGER, "2": 1 } },
  ]) {
    assert.equal(
      (
        await request("PUT", "appointment_supplies", need, {
          ...requirement,
          ...invalid,
        })
      ).status,
      400,
    );
  }
  for (const [lots, expected] of [
    [{ "2": 2, "4": 5 }, 7],
    [{}, 0],
  ] as const) {
    const response = await request("PUT", "appointment_supplies", need, {
      ...requirement,
      units: 3,
      lot_ids: lots,
      actual_units_used: 99,
    });
    assert.equal(response.status, 200);
    assert.equal((await response.json()).actual_units_used, expected);
    assert.equal(
      (await (await request("GET", "appointment_supplies", need)).json())
        .actual_units_used,
      expected,
    );
  }
  await t.test(
    "daily totals combine appointments and respect local midnight",
    () => {
      const sql = db();
      sql.exec("SAVEPOINT report_test");
      try {
        for (const [time, status] of [
          ["2027-01-01T23:59", "booked"],
          ["2027-01-02T00:00", "booked"],
          ["2027-01-02T12:00", "canceled"],
        ]) {
          const added = sql
            .prepare(
              "INSERT INTO appointments(patient,date_time,memo,confirmed,status) VALUES (?,?,'',0,?)",
            )
            .run(patient, time, status);
          sql
            .prepare(
              "INSERT INTO appointment_supplies(appointment_id,supply_id,units) VALUES (?,?,5)",
            )
            .run(added.lastInsertRowid, supply_id);
        }
        assert.deepEqual(dailySupplies(sql, "2027-01-01"), [
          {
            id: supply_id,
            description: "Sterile pack",
            appointments: 2,
            units: 8,
          },
        ]);
        assert.equal(dailySupplies(sql, "2027-01-02")[0].units, 5);
        assert.deepEqual(dailySupplies(sql, "2027-01-03"), []);
      } finally {
        sql.exec("ROLLBACK TO report_test; RELEASE report_test");
      }
    },
  );
  await t.test(
    "lot reconciliation persists only allocation differences",
    async () => {
      const other = (
        await (
          await request("POST", "inventory", undefined, {
            supply_id,
            units: 20,
            expiration: "2028-01-01",
          })
        ).json()
      ).id;
      const usage = async (id: number) =>
        (await (await request("GET", "inventory", id)).json()).units_used;
      const allocate = (lots: Record<number, number>) =>
        request("PUT", "appointment_supplies", need, {
          ...requirement,
          lot_ids: lots,
        });
      for (let repeat = 0; repeat < 2; repeat++) {
        assert.equal((await allocate({ [lot]: 3, [other]: 2 })).status, 200);
        assert.equal(await usage(lot), 5);
        assert.equal(await usage(other), 2);
      }
      assert.equal((await allocate({ [other]: 4 })).status, 200);
      assert.equal(await usage(lot), 2);
      assert.equal(await usage(other), 4);
      const duplicate = await request(
        "POST",
        "appointment_supplies",
        undefined,
        { ...requirement, lot_ids: { [other]: 1 } },
      );
      assert.equal(duplicate.status, 409);
      assert.equal(await usage(other), 4);
      assert.equal((await allocate({})).status, 200);
      assert.equal(await usage(other), 0);
      await request("DELETE", "inventory", other);
    },
  );
  const reader = new DatabaseSync(path, { readOnly: true });
  try {
    assert.equal(
      reader.prepare("SELECT units FROM inventory WHERE id=?").get(lot)?.units,
      8,
    );
  } finally {
    reader.close();
  }

  assert.equal(
    (
      await request("POST", "inventory", undefined, {
        supply_id,
        units: -1,
        expiration: "2027-12-31",
      })
    ).status,
    400,
  );
  assert.equal(
    (
      await request("POST", "inventory", undefined, {
        supply_id,
        units: 1,
        expiration: "2027-02-29",
      })
    ).status,
    400,
  );
  assert.equal(
    (
      await request("POST", "appointment_supplies", undefined, {
        ...requirement,
        units: 1.1,
      })
    ).status,
    400,
  );
  assert.equal(
    (await request("POST", "appointment_supplies", undefined, requirement))
      .status,
    409,
  );
  assert.equal(
    (
      await request("POST", "inventory", undefined, {
        supply_id: 999,
        units: 1,
        expiration: "2027-12-31",
      })
    ).status,
    409,
  );
  assert.equal((await request("DELETE", "patients", patient)).status, 409);
  assert.equal((await request("DELETE", "supplies", supply_id)).status, 409);
  assert.equal((await request("GET", "constructor")).status, 404);

  async function remove(table: Table, id: number) {
    assert.equal((await request("DELETE", table, id)).status, 204);
    assert.equal((await request("GET", table, id)).status, 404);
  }
  const allocatedRequirement = { ...requirement, lot_ids: { [lot]: 3 } };
  assert.equal(
    (await request("PUT", "appointment_supplies", need, allocatedRequirement))
      .status,
    200,
  );
  await remove("appointment_supplies", need);
  const lotUsage = async () =>
    (await (await request("GET", "inventory", lot)).json()).units_used;
  assert.equal(await lotUsage(), 2);
  assert.equal(
    (
      await request(
        "POST",
        "appointment_supplies",
        undefined,
        allocatedRequirement,
      )
    ).status,
    201,
  );
  assert.equal(await lotUsage(), 5);
  await remove("appointments", appointment_id);
  assert.equal(await lotUsage(), 2);
  assert.deepEqual(
    await (await request("GET", "appointment_supplies")).json(),
    [],
  );
  await remove("patients", patient);
  await remove("inventory", lot);
  await remove("supplies", supply_id);
});
