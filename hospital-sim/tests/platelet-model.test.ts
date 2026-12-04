// Parity test: the TypeScript port must match platelets/src/forecast.py on the simulated hospital.
// Regenerate the fixture with: python platelets/src/export_parity_fixture.py
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";
import {
  dailyHistory,
  latestRecordedDay,
  missingRecentDays,
  plateletDays,
} from "../lib/platelet-history.ts";
import {
  PlateletForecaster,
  recommendFromHistory,
  type HistoryDay,
} from "../lib/platelet-model.ts";

const here = new URL(".", import.meta.url);
const fixture = JSON.parse(
  readFileSync(new URL("fixtures/platelet-parity.json", here), "utf8"),
);
const csv = readFileSync(
  new URL("../../platelets/data/sim/features_daily.csv", here),
  "utf8",
)
  .trim()
  .split(/\r?\n/);
const header = csv[0].split(",");
const col = (name: string) => header.indexOf(name);
const full: HistoryDay[] = csv.slice(1).map((line) => {
  const c = line.split(",");
  return {
    date: c[col("date")],
    units_total: Number(c[col("y_total_units")]),
    units_scheduled: Number(c[col("y_sched_total")]),
    units_booked: Number(c[col("booked_total")]),
  };
});
const histories: Record<string, HistoryDay[]> = {
  "2016-2024": full,
  "2023-2024": full.filter((d) => d.date >= "2023-01-01"),
};

type Params = {
  use_rate: number;
  dispersion: number;
  weekday_factor: Record<string, number>;
};
function assertParams(model: PlateletForecaster, expected: Params) {
  const close = (a: number, b: number, what: string) =>
    assert.ok(
      Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(b)),
      `${what}: ${a} vs ${b}`,
    );
  close(model.useRate, expected.use_rate, "use_rate");
  close(model.dispersion, expected.dispersion, "dispersion");
  for (const [dow, v] of Object.entries(expected.weekday_factor))
    close(model.weekdayFactor[Number(dow)], v, `weekday_factor[${dow}]`);
}

test("fit matches forecast.py (2016-2023, dispersion calibrated on 2023)", () => {
  const model = new PlateletForecaster().fit(
    full.filter((d) => d.date < "2024-01-01"),
    "2023-01-01",
  );
  assertParams(model, fixture.fit_2016_2023_calibrated_on_2023);
});

for (const c of fixture.cases) {
  test(`order on ${c.date} (${c.history} history, ${Object.values(c.booked).join(" + ")} booked) matches forecast.py`, () => {
    const { model, recommendation } = recommendFromHistory(
      histories[c.history],
      c.date,
      c.on_hand,
      c.booked,
    );
    assertParams(model, c.params);
    assert.equal(recommendation.order, c.order);
    if (c.covers) {
      assert.deepEqual(recommendation.covers, c.covers);
      assert.equal(recommendation.expected_use, c.expected_use);
      assert.equal(recommendation.safety_stock, c.safety_stock);
      assert.equal(recommendation.order_up_to, c.order_up_to);
      assert.ok(
        Math.abs(
          recommendation.expected_booked +
            recommendation.expected_emergency -
            recommendation.expected_use,
        ) <= 0.11,
      );
    } else {
      assert.deepEqual(recommendation.covers, []);
      assert.equal(recommendation.note, c.note);
    }
  });
}

test("refuses a history with gaps", () => {
  const gappy = full.slice(0, 60).filter((_, i) => i !== 30);
  assert.throws(() => new PlateletForecaster().fit(gappy), /missing days/);
});

test("forecast history distinguishes booked, canceled, emergency, and missing records", () => {
  using sql = new DatabaseSync(":memory:");
  sql.exec(`
    CREATE TABLE appointments (id, date_time, memo, emergency, status);
    CREATE TABLE appointment_supplies (appointment_id, supply_id, units, actual_units_used);
    INSERT INTO appointments VALUES
      (1, '2024-12-28T09:00', 'Emergency rehearsal', 0, 'happened'),
      (2, '2024-12-28T10:00', 'Unscheduled', 1, 'happened'),
      (3, '2024-12-28T11:00', '', 0, 'canceled'),
      (4, '2024-12-30T09:00', '', 0, 'happened'),
      (5, '2024-12-31T09:00', '', 0, 'booked'),
      (6, '2024-12-31T10:00', '', 0, 'canceled');
    INSERT INTO appointment_supplies VALUES
      (1, 1, 4, 3), (2, 1, 2, 2), (3, 1, 2, 1),
      (4, 1, 1, 0), (5, 1, 3, 1), (6, 1, 4, 0);
  `);
  const days = plateletDays(sql, 1);
  assert.equal(latestRecordedDay(sql, 1), "2024-12-30");
  assert.equal(days.get("2024-12-31")?.upcomingBooked, 3);
  assert.deepEqual(dailyHistory(days, "2024-12-30"), [
    { date: "2024-12-28", units_booked: 6, units_scheduled: 3, units_total: 5 },
    { date: "2024-12-29", units_booked: 0, units_scheduled: 0, units_total: 0 },
    { date: "2024-12-30", units_booked: 1, units_scheduled: 0, units_total: 0 },
  ]);
  const missing = missingRecentDays(days, "2024-12-30");
  assert.deepEqual(
    missing.filter((date) => date >= "2024-12-28"),
    ["2024-12-29"],
  );
});

test("rounds the full-precision shortfall up to a nonnegative whole unit", () => {
  const model = new PlateletForecaster(0);
  model.useRate = 1;
  model.weekdayFactor = { 2: 0 };
  model.dispersion = 1;
  const history = full.filter((d) => d.date <= "2024-06-11");
  for (const [bookedUnits, order] of [
    [3.01, 3],
    [3.5, 3],
    [3, 2],
    [0.9, 0],
  ]) {
    assert.equal(
      model.recommendOrder(history, "2024-06-11", 1, {
        "2024-06-12": bookedUnits,
      }).order,
      order,
    );
  }
});
