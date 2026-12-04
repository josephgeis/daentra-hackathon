// Reads the platelet order model's inputs from the app's SQLite schema (no schema changes).
//
// Conventions:
//   * Platelets are the supply described as PLATELET_SUPPLY.
//   * An emergency transfusion is recorded as an appointment whose memo starts with "Emergency"
//     (confirmed = 0, happened = 1), with its units allocated from inventory lots.
//   * units_booked(d)    = planned platelet units on non-emergency appointments dated d
//   * units_scheduled(d) = platelet units actually used by non-emergency appointments that happened on d
//   * units_total(d)     = all platelet units actually used on d (scheduled + emergency)
//   * on hand tonight    = units - used - disposed, over platelet lots expiring after tonight
import type { DatabaseSync } from "node:sqlite";
import { addDays, type HistoryDay } from "./platelet-model.ts";

export const PLATELET_SUPPLY = "Platelets (apheresis unit)";
export const EMERGENCY_PREFIX = "Emergency";

export function plateletSupplyId(sql: DatabaseSync): number | undefined {
  const row = sql
    .prepare(
      "SELECT id FROM supplies WHERE description = ? ORDER BY id LIMIT 1",
    )
    .get(PLATELET_SUPPLY) as { id: number } | undefined;
  return row?.id;
}

type DayTotals = { booked: number; scheduled: number; total: number };

/** Platelet totals per appointment date. */
export function plateletDays(
  sql: DatabaseSync,
  supplyId: number,
): Map<string, DayTotals> {
  const rows = sql
    .prepare(
      `SELECT substr(a.date_time, 1, 10) AS day,
        SUM(CASE WHEN a.memo NOT LIKE '${EMERGENCY_PREFIX}%' THEN r.units ELSE 0 END) AS booked,
        SUM(CASE WHEN a.memo NOT LIKE '${EMERGENCY_PREFIX}%' AND a.happened = 1
            THEN r.actual_units_used ELSE 0 END) AS scheduled,
        SUM(CASE WHEN a.happened = 1 THEN r.actual_units_used ELSE 0 END) AS total
      FROM appointments AS a
      JOIN appointment_supplies AS r ON r.appointment_id = a.id
      WHERE r.supply_id = ?
      GROUP BY day ORDER BY day`,
    )
    .all(supplyId) as (DayTotals & { day: string })[];
  return new Map(
    rows.map((r) => [
      r.day,
      { booked: r.booked, scheduled: r.scheduled, total: r.total },
    ]),
  );
}

/** Latest date on which any platelet use was recorded. */
export function latestRecordedDay(sql: DatabaseSync, supplyId: number) {
  const row = sql
    .prepare(
      `SELECT MAX(substr(a.date_time, 1, 10)) AS day FROM appointments AS a
      JOIN appointment_supplies AS r ON r.appointment_id = a.id
      WHERE r.supply_id = ? AND a.happened = 1`,
    )
    .get(supplyId) as { day: string | null } | undefined;
  return row?.day ?? undefined;
}

/** One row per day from the first platelet record through `upTo`; days with no records count as 0. */
export function dailyHistory(
  days: Map<string, DayTotals>,
  upTo: string,
): HistoryDay[] {
  const first = [...days.keys()].sort()[0];
  const out: HistoryDay[] = [];
  if (!first) return out;
  for (let d = first; d <= upTo; d = addDays(d, 1)) {
    const t = days.get(d);
    out.push({
      date: d,
      units_total: t?.total ?? 0,
      units_scheduled: t?.scheduled ?? 0,
      units_booked: t?.booked ?? 0,
    });
  }
  return out;
}

/** Usable platelet units on the shelf on the evening of `date`, from inventory as it stands now. */
export function unitsOnHand(sql: DatabaseSync, supplyId: number, date: string) {
  const row = sql
    .prepare(
      `SELECT COALESCE(SUM(units - units_used - units_disposed), 0) AS n
      FROM inventory WHERE supply_id = ? AND expiration > ?`,
    )
    .get(supplyId, date) as { n: number };
  return row.n;
}
