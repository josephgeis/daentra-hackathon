// Reads the platelet order model's inputs from the app's SQLite schema (no schema changes).
//
// Conventions:
//   * Platelets are the supply described as PLATELET_SUPPLY.
//   * units_booked(d)    = planned platelet units on non-emergency appointments dated d
//   * upcoming_booked(d) = planned non-emergency units excluding known cancellations
//   * units_scheduled(d) = platelet units actually used by non-emergency appointments that happened on d
//   * units_total(d)     = all platelet units actually used on d (scheduled + emergency)
//   * on hand tonight    = units - used - disposed, over platelet lots expiring after tonight
import type { DatabaseSync } from "node:sqlite";
import { addDays, LEVEL_DAYS, type HistoryDay } from "./platelet-model.ts";

export const PLATELET_SUPPLY = "Platelets (apheresis unit)";

export function plateletSupplyId(sql: DatabaseSync): number | undefined {
  const row = sql
    .prepare(
      "SELECT id FROM supplies WHERE description = ? ORDER BY id LIMIT 1",
    )
    .get(PLATELET_SUPPLY) as { id: number } | undefined;
  return row?.id;
}

type DayTotals = {
  booked: number;
  upcomingBooked: number;
  scheduled: number;
  total: number;
};

/** Platelet totals per appointment date. */
export function plateletDays(
  sql: DatabaseSync,
  supplyId: number,
): Map<string, DayTotals> {
  const rows = sql
    .prepare(
      `SELECT substr(a.date_time, 1, 10) AS day,
        SUM(CASE WHEN a.emergency = 0 THEN r.units ELSE 0 END) AS booked,
        SUM(CASE WHEN a.emergency = 0 AND a.status <> 'canceled'
            THEN r.units ELSE 0 END) AS upcomingBooked,
        SUM(CASE WHEN a.emergency = 0 AND a.status = 'happened'
            THEN r.actual_units_used ELSE 0 END) AS scheduled,
        SUM(CASE WHEN a.status = 'happened' THEN r.actual_units_used ELSE 0 END) AS total
      FROM appointments AS a
      JOIN appointment_supplies AS r ON r.appointment_id = a.id
      WHERE r.supply_id = ?
      GROUP BY day ORDER BY day`,
    )
    .all(supplyId) as (DayTotals & { day: string })[];
  return new Map(rows.map(({ day, ...totals }) => [day, totals]));
}

/** Latest date on which any platelet use was recorded. */
export function latestRecordedDay(sql: DatabaseSync, supplyId: number) {
  const row = sql
    .prepare(
      `SELECT MAX(substr(a.date_time, 1, 10)) AS day FROM appointments AS a
      JOIN appointment_supplies AS r ON r.appointment_id = a.id
      WHERE r.supply_id = ? AND a.status = 'happened'`,
    )
    .get(supplyId) as { day: string | null } | undefined;
  return row?.day ?? undefined;
}

/** Empty dates in the recent history, including dates before the first record. */
export function missingRecentDays(
  days: Map<string, DayTotals>,
  upTo: string,
): string[] {
  const missing = [];
  for (let offset = 1 - LEVEL_DAYS; offset <= 0; offset++) {
    const day = addDays(upTo, offset);
    if (!days.has(day)) missing.push(day);
  }
  return missing;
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
