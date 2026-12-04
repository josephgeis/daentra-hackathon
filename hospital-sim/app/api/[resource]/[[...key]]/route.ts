import { db } from "../../../../lib/db.ts";
import { tables, valuesFor, type Table } from "../../../../lib/schema.ts";

const error = (message: string, status: number) =>
  Response.json({ error: message }, { status });
function apiRow(row: Record<string, unknown>) {
  return typeof row.lot_ids === "string"
    ? { ...row, lot_ids: JSON.parse(row.lot_ids) }
    : row;
}
const missing = () => error("Record not found.", 404);

async function handle(
  req: Request,
  context: { params: Promise<{ resource: string; key?: string[] }> },
) {
  const { resource, key } = await context.params;
  if (!Object.hasOwn(tables, resource)) return error("Unknown resource.", 404);
  const table = resource as Table;
  const id = key ? Number(key[0]) : undefined;
  if (
    key &&
    (key.length !== 1 ||
      !/^[1-9]\d*$/.test(key[0]) ||
      !Number.isSafeInteger(id))
  )
    return missing();

  const method = req.method;
  const origin = req.headers.get("origin");
  const url = new URL(req.url);
  const requestOrigin =
    url.protocol + "//" + (req.headers.get("host") ?? url.host);
  if (method !== "GET" && origin && origin !== requestOrigin) {
    return error("Cross-origin writes are not allowed.", 403);
  }
  if (
    (method === "POST" && id !== undefined) ||
    (["PUT", "DELETE"].includes(method) && id === undefined)
  ) {
    return error("Invalid route for this method.", 405);
  }

  try {
    const sql = db();
    if (method === "GET") {
      if (id === undefined) {
        const order = table === "appointments" ? "date_time, id" : "id";
        return Response.json(
          sql
            .prepare(`SELECT * FROM ${table} ORDER BY ${order}`)
            .all()
            .map(apiRow),
        );
      }
      const row = sql.prepare(`SELECT * FROM ${table} WHERE id = ?`).get(id);
      return row ? Response.json(apiRow(row)) : missing();
    }
    if (method === "DELETE" && id !== undefined) {
      const result = sql.prepare(`DELETE FROM ${table} WHERE id = ?`).run(id);
      return result.changes ? new Response(null, { status: 204 }) : missing();
    }
    let input;
    try {
      input = valuesFor(table, await req.json(), method === "PUT");
    } catch (e) {
      return error(
        e instanceof SyntaxError
          ? "Invalid JSON."
          : e instanceof Error
            ? e.message
            : "Invalid input.",
        400,
      );
    }
    const { fields, values } = input;
    if (method === "POST") {
      const placeholders = fields.map(() => "?").join(", ");
      const row = sql
        .prepare(
          `INSERT INTO ${table} (${fields.join(", ")}) VALUES (${placeholders}) RETURNING *`,
        )
        .get(...values);
      return Response.json(apiRow(row!), { status: 201 });
    }
    const assignments = fields.map((field) => field + " = ?").join(", ");
    const row = sql
      .prepare(`UPDATE ${table} SET ${assignments} WHERE id = ? RETURNING *`)
      .get(...values, id!);
    return row ? Response.json(apiRow(row)) : missing();
  } catch (e) {
    const message = String(e);
    if (message.includes("Used units cannot be below allocated units."))
      return error("Used units cannot be below allocated units.", 409);
    if (message.includes("FOREIGN KEY"))
      return error("A linked record is missing or still in use.", 409);
    if (message.includes("UNIQUE"))
      return error(
        "This supply already has a requirement for this appointment.",
        409,
      );
    console.error(e);
    return error("Database operation failed.", 500);
  }
}

export { handle as GET, handle as POST, handle as PUT, handle as DELETE };
