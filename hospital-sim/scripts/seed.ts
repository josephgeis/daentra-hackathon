import assert from "node:assert/strict";
import { db } from "../lib/db.ts";

const patients = [
  ["Mara Ellison", 68, 165, "1987-03-19", "Female"],
  ["Jonah Varela", 82, 179, "1963-11-07", "Male"],
  ["Nadia Mercer", 74, 171, "1975-06-22", "Female"],
  ["Elias Bennett", 91, 184, "1992-09-14", "Male"],
  ["Tessa Rowan", 59, 160, "1958-01-30", "Female"],
  ["Micah Chen", 77, 175, "1980-08-05", "Male"],
] as const;

const stock = {
  gloves: [
    "Sterile procedure gloves (pair)",
    [
      [80, 90],
      [120, 360],
    ],
  ],
  gauze: [
    "Sterile gauze pack",
    [
      [60, 45],
      [100, 270],
    ],
  ],
  drape: ["Fenestrated procedure drape", [[30, 180]]],
  dressing: ["Adhesive island dressing", [[45, 150]]],
  cup: ["Sterile specimen container", [[24, 365]]],
  kit: ["Suture removal kit", [[12, 240]]],
} as const;

type Visit = [
  number,
  number,
  string,
  string,
  boolean,
  Partial<Record<keyof typeof stock, number>>,
];
const visits: Visit[] = [
  [1, -1, "10:00", "Dressing change", true, { gloves: 1, gauze: 2 }],
  [
    0,
    0,
    "09:00",
    "Outpatient skin biopsy",
    true,
    { gloves: 2, drape: 1, cup: 1, dressing: 1 },
  ],
  [
    1,
    0,
    "11:30",
    "Postoperative dressing change",
    true,
    { gloves: 1, gauze: 2, dressing: 1 },
  ],
  [2, 1, "08:30", "Suture removal", true, { gloves: 1, kit: 1, gauze: 1 }],
  [
    3,
    1,
    "14:00",
    "Wound assessment and dressing change",
    false,
    { gloves: 1, gauze: 2, dressing: 1 },
  ],
  [
    4,
    2,
    "10:15",
    "Excisional biopsy",
    true,
    { gloves: 2, drape: 1, cup: 1, gauze: 2 },
  ],
  [5, 3, "13:30", "Postoperative suture removal", false, { gloves: 1, kit: 1 }],
  [0, 7, "09:00", "Biopsy site follow-up", false, { gloves: 1, dressing: 1 }],
];
const today = new Date();
function localDate(offset: number) {
  const d = new Date(
    today.getFullYear(),
    today.getMonth(),
    today.getDate() + offset,
    12,
  );
  return [
    d.getFullYear(),
    String(d.getMonth() + 1).padStart(2, "0"),
    String(d.getDate()).padStart(2, "0"),
  ].join("-");
}

const sql = db();
sql.exec("BEGIN IMMEDIATE");
try {
  sql.exec("CREATE TABLE IF NOT EXISTS demo_seeds (name TEXT PRIMARY KEY)");
  const marker = sql
    .prepare("INSERT OR IGNORE INTO demo_seeds VALUES (?)")
    .run("starter-schedule-v1");
  if (marker.changes) {
    const patient = sql.prepare(
      "INSERT INTO patients(name,weight,height,birthdate,sex) VALUES (?,?,?,?,?)",
    );
    const patientIds = patients.map(
      (row) => patient.run(...row).lastInsertRowid,
    );
    const supply = sql.prepare("INSERT INTO supplies(description) VALUES (?)");
    const lot = sql.prepare(
      "INSERT INTO inventory(supply_id,units,expiration) VALUES (?,?,?)",
    );
    const ids = new Map<string, number | bigint>();
    const firstLots = new Map<string, number>();
    for (const [key, [description, lots]] of Object.entries(stock)) {
      const id = supply.run(description).lastInsertRowid;
      ids.set(key, id);
      for (const [units, days] of lots) {
        const lotId = Number(
          lot.run(id, units, localDate(days)).lastInsertRowid,
        );
        if (!firstLots.has(key)) firstLots.set(key, lotId);
      }
    }
    const appointment = sql.prepare(
      "INSERT INTO appointments(patient,date_time,memo,confirmed,status) VALUES (?,?,?,?,?)",
    );
    const requirement = sql.prepare(
      "INSERT INTO appointment_supplies(appointment_id,supply_id,units,actual_units_used,lot_ids) VALUES (?,?,?,?,?)",
    );
    for (const [person, day, time, memo, confirmed, needs] of visits) {
      const id = appointment.run(
        patientIds[person],
        localDate(day) + "T" + time,
        memo,
        Number(confirmed),
        day < 0 ? "happened" : "booked",
      ).lastInsertRowid;
      for (const [key, units] of Object.entries(needs)) {
        const supplyId = ids.get(key);
        assert(supplyId !== undefined);
        const used = day < 0 ? units : 0;
        const lotId = firstLots.get(key);
        assert(lotId !== undefined);
        requirement.run(
          id,
          supplyId,
          units,
          used,
          JSON.stringify(used ? { [lotId]: used } : {}),
        );
      }
    }
  }
  sql.exec("COMMIT");
  console.log(
    marker.changes
      ? "Demo schedule and supplies added."
      : "Demo data already seeded.",
  );
} catch (e) {
  sql.exec("ROLLBACK");
  throw e;
} finally {
  sql.close();
}
