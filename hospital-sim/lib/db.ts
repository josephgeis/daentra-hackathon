import { DatabaseSync } from "node:sqlite";
import { dirname } from "node:path";
import { mkdirSync } from "node:fs";
let connection: DatabaseSync;
export function db() {
  if (connection) return connection;
  const path = process.env.HOSPITAL_DB || "data/hospital.sqlite";
  mkdirSync(dirname(path), { recursive: true });
  const database = new DatabaseSync(path);
  database.exec(`PRAGMA foreign_keys=ON;
 CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY,name TEXT NOT NULL, weight REAL NOT NULL,height REAL NOT NULL,birthdate TEXT NOT NULL,sex TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY,memo TEXT NOT NULL,patient INTEGER NOT NULL REFERENCES patients(id),date_time TEXT NOT NULL,confirmed INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS supplies(id INTEGER PRIMARY KEY,description TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS inventory(id INTEGER PRIMARY KEY,supply_id INTEGER NOT NULL REFERENCES supplies(id),units INTEGER NOT NULL,expiration TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS appointment_supplies(id INTEGER PRIMARY KEY,appointment_id INTEGER NOT NULL REFERENCES appointments(id) ON DELETE CASCADE,supply_id INTEGER NOT NULL REFERENCES supplies(id),units INTEGER NOT NULL,UNIQUE(appointment_id,supply_id));`);
  database.exec("BEGIN IMMEDIATE");
  try {
    if (database.prepare("PRAGMA user_version").get()?.user_version === 0) {
      database.exec(`ALTER TABLE inventory ADD COLUMN units_used INTEGER NOT NULL DEFAULT 0 CHECK(units_used >= 0);
        ALTER TABLE inventory ADD COLUMN units_disposed INTEGER NOT NULL DEFAULT 0 CHECK(units_disposed >= 0);
        ALTER TABLE appointments ADD COLUMN happened INTEGER NOT NULL DEFAULT 0 CHECK(happened IN (0,1));
        ALTER TABLE appointment_supplies ADD COLUMN actual_units_used INTEGER NOT NULL DEFAULT 0 CHECK(actual_units_used >= 0);
        ALTER TABLE appointment_supplies ADD COLUMN lot_ids TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(lot_ids) AND json_type(lot_ids)='array');
        PRAGMA user_version=1;`);
    }
    if (database.prepare("PRAGMA user_version").get()?.user_version === 1) {
      database.exec(`ALTER TABLE appointment_supplies RENAME COLUMN lot_ids TO legacy_lot_ids;
        ALTER TABLE appointment_supplies ADD COLUMN lot_ids TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(lot_ids) AND json_type(lot_ids)='object');
        UPDATE appointment_supplies SET lot_ids = (
          SELECT json_group_object(id, CASE WHEN lot_count = 1 THEN actual_units_used ELSE 0 END)
          FROM (SELECT id, count(*) OVER () AS lot_count FROM (SELECT DISTINCT value AS id FROM json_each(legacy_lot_ids)))
        );
        ALTER TABLE appointment_supplies DROP COLUMN legacy_lot_ids;
        PRAGMA user_version=2;`);
    }
    if (database.prepare("PRAGMA user_version").get()?.user_version === 2) {
      // Earlier versions allowed manually recording usage already attributed to appointments.
      const allocated = `SELECT COALESCE(SUM(lot.value),0)
        FROM appointment_supplies AS r, json_each(r.lot_ids) AS lot
        WHERE r.supply_id=inventory.supply_id AND lot.key=CAST(inventory.id AS TEXT)`;
      database.exec(`UPDATE inventory SET units_used=MAX(units_used,(${allocated}));
        CREATE TRIGGER inventory_usage_floor BEFORE UPDATE OF units_used ON inventory
        WHEN NEW.units_used < (SELECT COALESCE(SUM(lot.value),0)
          FROM appointment_supplies AS r, json_each(r.lot_ids) AS lot
          WHERE r.supply_id=NEW.supply_id AND lot.key=CAST(NEW.id AS TEXT))
        BEGIN SELECT RAISE(ABORT,'Used units cannot be below allocated units.'); END;`);
      for (const event of ["INSERT", "UPDATE OF lot_ids,supply_id", "DELETE"]) {
        const previous = event === "INSERT" ? "0" : lotAmount("OLD");
        const next = event === "DELETE" ? "0" : lotAmount("NEW");
        database.exec(`CREATE TRIGGER reconcile_lots_${event.split(" ")[0]} AFTER ${event} ON appointment_supplies
          BEGIN
            UPDATE inventory SET units_used=units_used-(${previous})+(${next})
            WHERE (${previous}) != (${next});
          END;`);
      }
      database.exec("PRAGMA user_version=3");
    }
    if (database.prepare("PRAGMA user_version").get()?.user_version === 3) {
      database.exec(`ALTER TABLE appointments ADD COLUMN emergency INTEGER NOT NULL DEFAULT 0 CHECK(emergency IN (0,1));
        ALTER TABLE appointments ADD COLUMN status TEXT NOT NULL DEFAULT 'booked' CHECK(status IN ('booked','happened','canceled'));
        UPDATE appointments SET emergency=(memo LIKE 'Emergency%'),
          status=CASE WHEN happened=1 THEN 'happened' ELSE 'booked' END;
        ALTER TABLE appointments DROP COLUMN happened;
        PRAGMA user_version=4;`);
    }
    database.exec("COMMIT");
  } catch (error) {
    database.exec("ROLLBACK");
    database.close();
    throw error;
  }
  connection = database;
  return database;
}

function lotAmount(row: "OLD" | "NEW") {
  return `COALESCE((SELECT value FROM json_each(${row}.lot_ids)
    WHERE key=CAST(inventory.id AS TEXT) AND inventory.supply_id=${row}.supply_id),0)`;
}
