import { db } from "@/lib/db";
import { tables, type Data } from "@/lib/schema";
export function workspaceData() {
  return Object.fromEntries(
    Object.keys(tables).map((t) => [
      t,
      db()
        .prepare(
          `SELECT * FROM ${t} ORDER BY ${t === "appointments" ? "date_time, id" : "id"}`,
        )
        .all()
        .map((row) => ({ ...row })),
    ]),
  ) as Data;
}
