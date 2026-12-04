import { notFound } from "next/navigation";
import Workspace from "@/components/workspace";
import { db } from "@/lib/db";
import type { Row } from "@/lib/schema";

export const dynamic = "force-dynamic";
export default async function AppointmentPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!/^[1-9]\d*$/.test(id) || !Number.isSafeInteger(Number(id))) notFound();
  const sql = db();
  const record = sql.prepare("SELECT * FROM appointments WHERE id=?").get(id);
  if (!record) notFound();
  const appointment = { ...record } as Row;
  const rows = (query: string, ...params: (number | string)[]) =>
    sql
      .prepare(query)
      .all(...params)
      .map((row) => ({ ...row }) as Row);
  const data = {
    appointments: [appointment],
    patients: rows(
      "SELECT id,name FROM patients WHERE id=?",
      appointment.patient,
    ),
    appointment_supplies: rows(
      "SELECT * FROM appointment_supplies WHERE appointment_id=? ORDER BY id",
      appointment.id,
    ),
    supplies: rows("SELECT * FROM supplies ORDER BY description,id"),
    inventory: rows(
      "SELECT id,supply_id,expiration,units,units_used,units_disposed FROM inventory ORDER BY expiration,id",
    ),
  };
  return (
    <Workspace
      key={id}
      initial={data}
      initialTable="appointment_supplies"
      appointment={appointment}
    />
  );
}
