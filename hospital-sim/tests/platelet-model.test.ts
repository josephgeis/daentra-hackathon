// Parity test: the TypeScript port must match platelets/src/forecast.py on the simulated hospital.
// Regenerate the fixture with: python platelets/src/export_parity_fixture.py
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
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
  test(`order on ${c.date} (${c.history} history) matches forecast.py`, () => {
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
    }
  });
}

test("refuses a history with gaps", () => {
  const gappy = full.slice(0, 60).filter((_, i) => i !== 30);
  assert.throws(() => new PlateletForecaster().fit(gappy), /missing days/);
});

test("each coverage level's label is its z's coverage, rounded", async () => {
  const { COVERAGE_LEVELS, DEFAULT_COVERAGE, DEFAULT_SAFETY_Z } =
    await import("../lib/platelet-model.ts");
  // Standard normal CDF (Abramowitz & Stegun 7.1.26, error < 2e-7).
  const phi = (z: number) => {
    const t = 1 / (1 + 0.3275911 * (z / Math.SQRT2));
    const poly =
      t *
      (0.254829592 +
        t *
          (-0.284496736 +
            t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))));
    return 1 - 0.5 * poly * Math.exp(-(z * z) / 2);
  };
  for (const level of COVERAGE_LEVELS) {
    const pct = 100 * phi(level.z);
    const decimals = level.key.includes(".") ? 1 : 0;
    assert.equal(
      pct.toFixed(decimals),
      level.key,
      `${level.label}: z ${level.z} gives ${pct}%`,
    );
  }
  const recommended = COVERAGE_LEVELS.find((c) => c.key === DEFAULT_COVERAGE);
  assert.equal(recommended?.z, DEFAULT_SAFETY_Z);
});

test("coverage levels match platelets/src/forecast.py", async () => {
  const { COVERAGE_LEVELS, DEFAULT_COVERAGE } = await import(
    "../lib/platelet-model.ts"
  );
  const py = readFileSync(
    new URL("../../platelets/src/forecast.py", here),
    "utf8",
  );
  const table = py.match(/^COVERAGE_LEVELS = (\{.*\})$/m);
  const pyDefault = py.match(/^DEFAULT_COVERAGE = "(.*)"$/m);
  assert.ok(table && pyDefault, "COVERAGE_LEVELS / DEFAULT_COVERAGE not found in forecast.py");
  assert.deepEqual(
    Object.fromEntries(COVERAGE_LEVELS.map((c) => [c.key, c.z])),
    JSON.parse(table[1]),
  );
  assert.equal(DEFAULT_COVERAGE, pyDefault[1]);
});
