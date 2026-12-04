// Loads the simulated 400-bed hospital's platelet history (platelets/data/sim) into the app database.
//
//   corepack pnpm seed:platelets
//
// What it writes (dates are the simulation's own, 2023-01-01 .. 2024-12-31; nothing is shifted):
//   * the supply "Platelets (apheresis unit)" and a small pool of fictional patients
//   * every booked platelet transfusion from appointments.csv as an appointment with a platelet requirement
//     (completed bookings use their final happened/canceled status, including visits with zero use)
//   * each day's emergency platelet use from daily_demand.csv as "Emergency: ..." appointments, one per
//     category with use that day (emergency = 1, status = happened)
//   * inventory lots: each evening's order is the platelet model's recommendation (98% coverage, z 2.1, fit nightly
//     on the history up to that evening), delivered next morning (none on Sunday) in lots of 2-4 days of
//     shelf life. Units are issued oldest-first; leftovers are recorded as disposed on their expiration
//     date. A shortfall is covered by a same-day STAT lot.
// The last recorded day is 2024-12-30. Bookings for 2024-12-31 are loaded but have not happened yet, and
// no order is placed on the evening of 2024-12-30, so the app opens on that evening's order decision.
// The source has no cancellation timestamps. Replay orders use the original booked totals and
// bookings on 2024-12-31 remain booked as of the decision.
// Marker rows in demo_seeds prevent duplicate loads and repeat upgrades.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { db } from "../lib/db.ts";
import {
  dailyHistory,
  PLATELET_SUPPLY,
  plateletDays,
  plateletSupplyId,
} from "../lib/platelet-history.ts";
import {
  addDays,
  NO_DELIVERY_WEEKDAY,
  recommendFromHistory,
  weekday,
  type HistoryDay,
} from "../lib/platelet-model.ts";

const START = "2023-01-01";
const LAST_DONE = "2024-12-30";
const END = "2024-12-31";
const SIM = new URL("../../platelets/data/sim/", import.meta.url);

function readCsv(name: string) {
  const [head, ...lines] = readFileSync(new URL(name, SIM), "utf8")
    .trim()
    .split(/\r?\n/);
  const cols = head.split(",");
  return lines.map((line) => {
    const cells = line.split(",");
    return Object.fromEntries(cols.map((c, i) => [c, cells[i]]));
  });
}

// deterministic shelf lives (mulberry32)
let state = 20261203;
function random() {
  state = (state + 0x6d2b79f5) | 0;
  let t = Math.imul(state ^ (state >>> 15), 1 | state);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
}
const shelfLife = () => 2 + Math.floor(random() * 3); // 2-4 days, counting the arrival day

const patients = [
  ["Avery Quill", 71, 168, "1961-04-12", "Female"],
  ["Rowan Tamsin", 84, 181, "1954-09-03", "Male"],
  ["Juniper Hale", 63, 162, "1978-02-27", "Female"],
  ["Silas Wren", 90, 186, "1949-12-15", "Male"],
  ["Marlow Ives", 58, 157, "1983-07-08", "Female"],
  ["Ezra Fenwick", 77, 174, "1966-11-21", "Male"],
  ["Linden Shaw", 69, 170, "1972-05-30", "Female"],
  ["Calder Moss", 95, 183, "1958-03-18", "Male"],
  ["Briar Lowell", 61, 165, "1990-10-02", "Female"],
  ["Thane Corley", 80, 178, "1945-01-25", "Male"],
] as const;

const scheduledMemo: Record<string, [string, number]> = {
  outpatient_onc: ["Outpatient oncology platelet transfusion", 9 * 60],
  inpatient_hemonc: [
    "Inpatient hematology-oncology platelet transfusion",
    8 * 60,
  ],
  elective_surgery: ["Elective surgery, platelets on hold", 7 * 60 + 30],
};
const emergencyMemo: Record<string, [string, number]> = {
  emerg_icu_sepsis: ["Emergency: ICU platelet transfusion", 6 * 60],
  emerg_medicine: ["Emergency: medicine platelet transfusion", 10 * 60],
  emerg_surgery_ob: ["Emergency: surgery or obstetric bleeding", 13 * 60],
  emerg_trauma_ed: ["Emergency: trauma, emergency department", 16 * 60],
  emerg_mtp: ["Emergency: massive transfusion protocol", 21 * 60],
};
const at = (day: string, minutes: number) =>
  `${day}T${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;

const features = readCsv("features_daily.csv");
const history: HistoryDay[] = features.map((r) => ({
  date: r.date,
  units_total: Number(r.y_total_units),
  units_scheduled: Number(r.y_sched_total),
  units_booked: Number(r.booked_total),
}));
const bookedOn = new Map(history.map((h) => [h.date, h.units_booked]));
const bookings = readCsv("appointments.csv").filter(
  (r) => r.appt_date >= START && r.appt_date <= END,
);
const slots: Record<string, number> = {};
const scheduled = bookings.map((row) => {
  const [memo, base] = scheduledMemo[row.type];
  const key = `${row.appt_date}:${row.type}`;
  const slot = (slots[key] = (slots[key] ?? -1) + 1);
  return { row, memo, dateTime: at(row.appt_date, base + 20 * slot) };
});
const demand = new Map(
  readCsv("daily_demand.csv")
    .filter((r) => r.date >= START && r.date <= LAST_DONE)
    .map((r) => [r.date, r]),
);

const sql = db();
sql.exec("BEGIN IMMEDIATE");
try {
  sql.exec("CREATE TABLE IF NOT EXISTS demo_seeds (name TEXT PRIMARY KEY)");
  const marker = sql
    .prepare("INSERT OR IGNORE INTO demo_seeds VALUES (?)")
    .run("platelet-history-v1");
  const statusMarker = sql
    .prepare("INSERT OR IGNORE INTO demo_seeds VALUES (?)")
    .run("platelet-history-status-v1");
  if (!marker.changes) {
    if (statusMarker.changes) {
      const matches = sql.prepare(
        `SELECT a.id, a.status, a.confirmed, p.name, p.birthdate,
          r.actual_units_used, r.lot_ids
        FROM appointments AS a
        JOIN patients AS p ON p.id = a.patient
        JOIN appointment_supplies AS r ON r.appointment_id = a.id
        WHERE a.memo = ? AND a.date_time = ? AND a.emergency = 0
          AND r.supply_id = ? AND r.units = ?`,
      );
      const cancel = sql.prepare(
        "UPDATE appointments SET status = 'canceled' WHERE id = ?",
      );
      const supplyId = plateletSupplyId(sql);
      let recovered = 0;
      if (supplyId !== undefined)
        for (const { row, memo, dateTime } of scheduled) {
          if (row.appt_date > LAST_DONE || row.cancelled !== "1") continue;
          const candidates = matches.all(
            memo,
            dateTime,
            supplyId,
            Number(row.units_booked),
          );
          const [candidate] = candidates;
          if (
            candidates.length !== 1 ||
            candidate.status !== "booked" ||
            candidate.confirmed !== 0 ||
            candidate.actual_units_used !== 0 ||
            candidate.lot_ids !== "{}" ||
            !patients.some(
              ([name, , , birthdate]) =>
                candidate.name === name && candidate.birthdate === birthdate,
            )
          )
            continue;
          cancel.run(candidate.id);
          recovered++;
        }
      console.log(
        `Recovered ${recovered} canceled bookings from the original platelet seed.`,
      );
    }
    console.log("Platelet history is already loaded in this database.");
  } else {
    const supplyId =
      plateletSupplyId(sql) ??
      Number(
        sql
          .prepare("INSERT INTO supplies(description) VALUES (?)")
          .run(PLATELET_SUPPLY).lastInsertRowid,
      );
    const addPatient = sql.prepare(
      "INSERT INTO patients(name,weight,height,birthdate,sex) VALUES (?,?,?,?,?)",
    );
    const pool = patients.map((p) =>
      Number(addPatient.run(...p).lastInsertRowid),
    );
    let nextPatient = 0;
    const patient = () => pool[nextPatient++ % pool.length];

    const addAppointment = sql.prepare(
      "INSERT INTO appointments(memo,patient,date_time,confirmed,emergency,status) VALUES (?,?,?,?,?,?)",
    );
    const addRequirement = sql.prepare(
      "INSERT INTO appointment_supplies(appointment_id,supply_id,units,actual_units_used,lot_ids) VALUES (?,?,?,?,?)",
    );
    const addLot = sql.prepare(
      "INSERT INTO inventory(supply_id,units,expiration) VALUES (?,?,?)",
    );
    const dispose = sql.prepare(
      "UPDATE inventory SET units_disposed = ? WHERE id = ?",
    );

    type Lot = { id: number; expiration: string; left: number };
    let lots: Lot[] = [];
    const deliveries = new Map<string, number>();
    const totals = { ordered: 0, expired: 0, stat: 0, statDays: 0 };
    const receive = (day: string, units: number) => {
      const byLife = new Map<number, number>();
      for (let k = 0; k < units; k++) {
        const life = shelfLife();
        byLife.set(life, (byLife.get(life) ?? 0) + 1);
      }
      for (const [life, n] of [...byLife].sort((a, b) => a[0] - b[0])) {
        const expiration = addDays(day, life - 1);
        const id = Number(addLot.run(supplyId, n, expiration).lastInsertRowid);
        lots.push({ id, expiration, left: n });
      }
    };
    let shortToday = 0;
    const issue = (day: string, units: number) => {
      const used: Record<string, number> = {};
      lots.sort(
        (a, b) => a.expiration.localeCompare(b.expiration) || a.id - b.id,
      );
      for (const lot of lots) {
        if (!units) break;
        if (lot.expiration < day || !lot.left) continue;
        const n = Math.min(units, lot.left);
        lot.left -= n;
        units -= n;
        used[lot.id] = n;
      }
      if (units) {
        // shortfall: a STAT delivery covers it the same day
        const id = Number(
          addLot.run(supplyId, units, addDays(day, 2)).lastInsertRowid,
        );
        used[id] = units;
        totals.stat += units;
        shortToday += units;
      }
      return used;
    };

    receive(START, 10); // opening stock on the shelf on the first morning
    for (let day = START; day <= END; day = addDays(day, 1)) {
      const done = day <= LAST_DONE;
      if (deliveries.has(day)) receive(day, deliveries.get(day)!);
      shortToday = 0;
      const todays = scheduled.filter(({ row }) => row.appt_date === day);
      for (const { row, memo, dateTime } of todays) {
        const status = !done
          ? "booked"
          : row.cancelled === "1"
            ? "canceled"
            : "happened";
        const id = addAppointment.run(
          memo,
          patient(),
          dateTime,
          status === "canceled" ? 0 : 1,
          0,
          status,
        ).lastInsertRowid;
        const used = status === "happened" ? Number(row.units_transfused) : 0;
        const lotsUsed = used ? issue(day, used) : {};
        addRequirement.run(
          id,
          supplyId,
          Number(row.units_booked),
          used,
          JSON.stringify(lotsUsed),
        );
      }
      const today = demand.get(day);
      if (done && today)
        for (const [column, [memo, minutes]] of Object.entries(emergencyMemo)) {
          const units = Number(today[column]);
          if (!units) continue;
          const id = addAppointment.run(
            memo,
            patient(),
            at(day, minutes),
            0,
            1,
            "happened",
          ).lastInsertRowid;
          addRequirement.run(
            id,
            supplyId,
            units,
            units,
            JSON.stringify(issue(day, units)),
          );
        }
      if (shortToday) totals.statDays += 1;
      if (!done) continue;
      // evening: whatever expires today is thrown away
      for (const lot of lots)
        if (lot.expiration === day && lot.left) {
          dispose.run(lot.left, lot.id);
          totals.expired += lot.left;
          lot.left = 0;
        }
      lots = lots.filter((l) => l.left > 0 && l.expiration > day);
      // evening order for tomorrow, except on the last recorded evening (left for the app to recommend)
      const tomorrow = addDays(day, 1);
      if (day === LAST_DONE || weekday(tomorrow) === NO_DELIVERY_WEEKDAY)
        continue;
      const covers =
        weekday(tomorrow) === 5 ? [tomorrow, addDays(tomorrow, 1)] : [tomorrow];
      const onHand = lots.reduce((n, l) => n + l.left, 0);
      const { recommendation } = recommendFromHistory(
        history,
        day,
        onHand,
        Object.fromEntries(covers.map((d) => [d, bookedOn.get(d) ?? 0])),
      );
      if (recommendation.order) deliveries.set(tomorrow, recommendation.order);
      totals.ordered += recommendation.order;
    }

    // the app must reproduce the simulation's daily history exactly
    const fromApp = dailyHistory(plateletDays(sql, supplyId), LAST_DONE);
    const expected = history.filter(
      (h) => h.date >= START && h.date <= LAST_DONE,
    );
    assert.deepEqual(
      fromApp,
      expected,
      "app history differs from features_daily.csv",
    );

    console.log(
      `Loaded ${START} to ${END}: ${bookings.length} booked transfusions, emergency use for ` +
        `${demand.size} days. Ordered ${totals.ordered} units; ${totals.expired} expired ` +
        `(${((100 * totals.expired) / totals.ordered).toFixed(1)}%); ${totals.stat} units short on ` +
        `${totals.statDays} days, covered by STAT lots. Next decision: the evening of ${LAST_DONE}.`,
    );
  }
  sql.exec("COMMIT");
} catch (error) {
  sql.exec("ROLLBACK");
  throw error;
}
