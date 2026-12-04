export const tables = {
  appointments: [
    "date_time",
    "memo",
    "patient",
    "confirmed",
    "emergency",
    "status",
  ],
  patients: ["name", "weight", "height", "birthdate", "sex"],
  appointment_supplies: [
    "appointment_id",
    "supply_id",
    "units",
    "actual_units_used",
    "lot_ids",
  ],
  inventory: [
    "supply_id",
    "units",
    "expiration",
    "units_used",
    "units_disposed",
  ],
  supplies: ["description"],
} as const;
export type Table = keyof typeof tables;
export type Row = { id: number } & Record<string, string | number>;
export type Data = Record<Table, Row[]>;
export const titles: Record<Table, string> = {
  appointments: "Procedure schedule",
  patients: "Patients",
  appointment_supplies: "Supply requirements",
  inventory: "Inventory",
  supplies: "Supply catalog",
};
export const singular: Record<Table, string> = {
  appointments: "appointment",
  patients: "patient",
  appointment_supplies: "requirement",
  inventory: "inventory lot",
  supplies: "supply",
};
export const appointmentStatuses: Record<string, string> = {
  booked: "Booked",
  happened: "Happened",
  canceled: "Canceled",
};
export const labels: Record<string, string> = {
  date_time: "Scheduled for",
  memo: "Procedure memo",
  patient: "Patient",
  confirmed: "Confirmation",
  emergency: "Emergency",
  status: "Status",
  units_used: "Units used",
  units_disposed: "Units disposed",
  actual_units_used: "Actual units used",
  lot_ids: "Lots used",
  name: "Name",
  weight: "Weight (kg)",
  height: "Height (cm)",
  birthdate: "Birthdate",
  sex: "Sex",
  appointment_id: "Appointment",
  supply_id: "Supply",
  units: "Units",
  expiration: "Expiration",
  description: "Description",
};
export const references: Record<string, Table> = {
  patient: "patients",
  appointment_id: "appointments",
  supply_id: "supplies",
};
export const usageFields = [
  "units_used",
  "units_disposed",
  "actual_units_used",
];
export function inputType(field: string) {
  if (field === "date_time") return "datetime-local";
  if (field === "expiration" || field === "birthdate") return "date";
  if (["weight", "height", "units", ...usageFields].includes(field))
    return "number";
  return "text";
}
export function totalUnits(quantities: Record<string, number | string>) {
  return Object.values(quantities).reduce<number>(
    (total, units) => total + Number(units),
    0,
  );
}
export function valuesFor(table: Table, body: unknown, update = false) {
  if (!body || typeof body !== "object" || Array.isArray(body))
    throw Error("Enter a record.");
  const record = body as Record<string, unknown>;
  if (table === "appointments" && Object.hasOwn(record, "happened"))
    throw Error(
      "Use status (booked, happened, or canceled) in place of happened.",
    );
  const fields = tables[table].filter(
    (field) =>
      field !== "actual_units_used" &&
      field !== "units_used" &&
      !(
        update &&
        !(field in record) &&
        (usageFields.includes(field) ||
          field === "lot_ids" ||
          field === "emergency" ||
          field === "status")
      ),
  );
  let actualUnits: number | undefined;
  const values = fields.map((field) => {
    const value = Object.hasOwn(record, field)
      ? record[field]
      : field === "lot_ids"
        ? {}
        : field === "status"
          ? "booked"
          : field === "emergency" || usageFields.includes(field)
            ? 0
            : undefined;
    const fail = () => {
      throw Error("Check the " + labels[field] + " field.");
    };
    if (field === "lot_ids") {
      if (
        !value ||
        typeof value !== "object" ||
        Array.isArray(value) ||
        !Object.entries(value).every(
          ([id, qty]) =>
            /^[1-9]\d*$/.test(id) &&
            Number.isSafeInteger(Number(id)) &&
            typeof qty === "number" &&
            Number.isSafeInteger(qty) &&
            qty >= 0,
        )
      )
        return fail();
      actualUnits = totalUnits(value as Record<string, number>);
      if (!Number.isSafeInteger(actualUnits)) return fail();
      return JSON.stringify(value);
    }
    if (field === "confirmed" || field === "emergency") {
      if (value === true || value === 1) return 1;
      if (value === false || value === 0) return 0;
      return fail();
    }
    if (field === "status")
      return typeof value === "string" &&
        Object.hasOwn(appointmentStatuses, value)
        ? value
        : fail();
    if (inputType(field) === "number" || references[field]) {
      if (typeof value !== "number" || !Number.isFinite(value)) return fail();
      if (field === "weight" || field === "height")
        return value > 0 ? value : fail();
      return Number.isSafeInteger(value) &&
        value >=
          ((table === "inventory" && field === "units") ||
          usageFields.includes(field)
            ? 0
            : 1)
        ? value
        : fail();
    }
    if (typeof value !== "string" || (!value.trim() && field !== "memo"))
      return fail();
    if (["date", "datetime-local"].includes(inputType(field))) {
      const pattern =
        field === "date_time"
          ? /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/
          : /^\d{4}-\d{2}-\d{2}$/;
      const date = new Date(
        value + (field === "date_time" ? ":00Z" : "T00:00:00Z"),
      );
      if (
        !pattern.test(value) ||
        !Number.isFinite(+date) ||
        !date.toISOString().startsWith(value)
      )
        return fail();
    }
    return value.trim();
  });
  return actualUnits === undefined
    ? { fields, values }
    : {
        fields: [...fields, "actual_units_used"],
        values: [...values, actualUnits],
      };
}
