import type { DatabaseSync } from "node:sqlite";
export type SupplyTotal = {
  id: number;
  description: string;
  appointments: number;
  units: number;
};
export function dailySupplies(sql: DatabaseSync, date: string): SupplyTotal[] {
  return sql
    .prepare(
      `SELECT s.id, s.description, COUNT(DISTINCT a.id) AS appointments, SUM(r.units) AS units
    FROM appointments AS a
    JOIN appointment_supplies AS r ON r.appointment_id = a.id
    JOIN supplies AS s ON s.id = r.supply_id
    WHERE substr(a.date_time,1,10) = ? AND a.status <> 'canceled'
    GROUP BY s.id ORDER BY s.description COLLATE NOCASE, s.id`,
    )
    .all(date)
    .map((row) => ({ ...row }) as SupplyTotal);
}
