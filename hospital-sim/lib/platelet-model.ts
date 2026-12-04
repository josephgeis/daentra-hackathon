// Platelet order recommender: a TypeScript port of platelets/src/forecast.py.
//
// For a target day d:
//   scheduled(d) = useRate x units booked for d (as of the evening before)
//   emergency(d) = weekdayFactor[weekday(d)] x mean emergency units over the 28 days ending d-2
//   expected(d)  = scheduled(d) + emergency(d)
//   sd(d)        = sqrt(dispersion x max(expected(d), 1))
// Order tonight = max(0, round(expected units for the days the delivery covers + safetyZ x combined sd
//                 - units on hand)).
// No Sunday deliveries: a Friday-evening order covers Saturday and Sunday, a Saturday-evening order is 0.
// tests/platelet-model.test.ts checks this file against forecast.py on the simulated hospital.

export const LEVEL_DAYS = 28;
export const LAG = 2;
export const NO_DELIVERY_WEEKDAY = 6; // Sunday, with Monday = 0 as in pandas
export const DEFAULT_SAFETY_Z = 2.1;

// Coverage level: the planned chance that the stock covers the day's use, P(demand <= expected + z x sd)
// under a normal approximation. Users pick a coverage level; the model works with its z. Each z below is
// chosen so the label is its coverage rounded (e.g. z 2.1 -> 98.2%, shown as 98%). platelets/src/forecast.py
// has the same table (COVERAGE_LEVELS); tests/platelet-model.test.ts fails if the two drift apart.
export const COVERAGE_LEVELS = [
  { key: "90", label: "90%", z: 1.3 },
  { key: "95", label: "95%", z: 1.65 },
  { key: "98", label: "98% (recommended)", z: DEFAULT_SAFETY_Z },
  { key: "99", label: "99%", z: 2.35 },
  { key: "99.5", label: "99.5%", z: 2.6 },
  { key: "99.9", label: "99.9%", z: 3.1 },
] as const;
export const DEFAULT_COVERAGE = "98";

export type HistoryDay = {
  date: string; // YYYY-MM-DD
  units_total: number;
  units_scheduled: number;
  units_booked: number;
};

export type Recommendation = {
  order: number;
  covers: string[];
  expected_use: number;
  expected_booked: number;
  expected_emergency: number;
  safety_stock: number;
  order_up_to: number;
  on_hand: number;
  note?: string;
};

const DAY_MS = 86_400_000;
const toTime = (date: string) => Date.parse(date + "T00:00:00Z");
const toDate = (time: number) => new Date(time).toISOString().slice(0, 10);
export const addDays = (date: string, days: number) =>
  toDate(toTime(date) + days * DAY_MS);
/** Monday = 0 ... Sunday = 6, matching pandas dayofweek. */
export const weekday = (date: string) =>
  (new Date(toTime(date)).getUTCDay() + 6) % 7;

/** Python's round(): halves go to the nearest even integer. */
function roundHalfEven(x: number) {
  const r = Math.round(x);
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
}
const round1 = (x: number) => Math.round(x * 10) / 10;

type Prepared = {
  start: number; // time of first day
  dates: string[];
  total: number[];
  scheduled: number[];
  booked: number[];
  emergency: number[];
};

function prepare(history: HistoryDay[]): Prepared {
  const rows = [...history].sort((a, b) => a.date.localeCompare(b.date));
  if (!rows.length) throw Error("history is empty");
  const start = toTime(rows[0].date);
  const n = (toTime(rows[rows.length - 1].date) - start) / DAY_MS + 1;
  if (n !== rows.length || new Set(rows.map((r) => r.date)).size !== n)
    throw Error(
      `history has ${n - rows.length} missing days; supply one row per day`,
    );
  return {
    start,
    dates: rows.map((r) => r.date),
    total: rows.map((r) => r.units_total),
    scheduled: rows.map((r) => r.units_scheduled),
    booked: rows.map((r) => r.units_booked),
    emergency: rows.map((r) => r.units_total - r.units_scheduled),
  };
}

/** Mean emergency use over the LEVEL_DAYS days ending LAG days before index i (NaN if not enough). */
function levelAt(emergency: number[], i: number) {
  const end = i - LAG;
  if (end - LEVEL_DAYS + 1 < 0 || end >= emergency.length) return NaN;
  let sum = 0;
  for (let k = end - LEVEL_DAYS + 1; k <= end; k++) sum += emergency[k];
  return sum / LEVEL_DAYS;
}

const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;
function variance(xs: number[]) {
  const m = mean(xs);
  return xs.reduce((a, x) => a + (x - m) ** 2, 0) / (xs.length - 1);
}

export class PlateletForecaster {
  safetyZ: number;
  useRate = NaN;
  weekdayFactor: Record<number, number> = {};
  dispersion = NaN;

  constructor(safetyZ = DEFAULT_SAFETY_Z) {
    this.safetyZ = safetyZ;
  }

  /** Learn use rate and weekday factors. Dispersion is measured on days >= calibrateFrom using a fit on
   *  days before it (out of sample); by default the last 365 days are used for that. */
  fit(history: HistoryDay[], calibrateFrom?: string) {
    const h = prepare(history);
    const cal = calibrateFrom ?? addDays(h.dates[h.dates.length - 1], -364);
    const before = h.dates.filter((d) => d < cal).length;
    this.fitRates(h, before);
    const fc = this.expectedSeries(h);
    const resid: number[] = [];
    const used: number[] = [];
    for (let i = before; i < h.dates.length; i++) {
      if (Number.isNaN(fc[i])) continue;
      resid.push(h.total[i] - fc[i]);
      used.push(fc[i]);
    }
    this.fitRates(h, h.dates.length);
    this.dispersion = variance(resid) / mean(used);
    return this;
  }

  /** Fit on the first n days of the prepared history. */
  private fitRates(h: Prepared, n: number) {
    let sched = 0;
    let booked = 0;
    const sums: Record<number, [number, number]> = {};
    for (let i = 0; i < n; i++) {
      sched += h.scheduled[i];
      booked += h.booked[i];
      // the rolling level only looks back, so it is the same whether or not later days exist
      const rel = h.emergency[i] / levelAt(h.emergency, i);
      if (Number.isNaN(rel)) continue;
      const dow = weekday(h.dates[i]);
      sums[dow] ??= [0, 0];
      sums[dow][0] += rel;
      sums[dow][1] += 1;
    }
    this.useRate = sched / booked;
    this.weekdayFactor = Object.fromEntries(
      Object.entries(sums).map(([d, [s, c]]) => [Number(d), s / c]),
    );
  }

  /** Expected units for every day of a prepared history, using only data known in time. */
  private expectedSeries(h: Prepared) {
    return h.dates.map(
      (d, i) =>
        this.useRate * h.booked[i] +
        (this.weekdayFactor[weekday(d)] ?? NaN) * levelAt(h.emergency, i),
    );
  }

  private parts(h: Prepared, day: string, booked: number) {
    const i = (toTime(day) - h.start) / DAY_MS;
    const level = levelAt(h.emergency, i);
    if (Number.isNaN(level))
      throw Error(`need ${LEVEL_DAYS + LAG} days of history before ${day}`);
    const fromBooked = this.useRate * booked;
    const fromEmergency = this.weekdayFactor[weekday(day)] * level;
    const m = fromBooked + fromEmergency;
    return {
      m,
      sd: Math.sqrt(this.dispersion * Math.max(m, 1)),
      fromBooked,
      fromEmergency,
    };
  }

  /** Expected units and sd for one target day, given units booked for it. */
  predict(history: HistoryDay[], day: string, booked: number) {
    const { m, sd } = this.parts(prepare(history), day, booked);
    return { expected: m, sd };
  }

  /** Units to order on the evening of orderDate for next-morning delivery. booked maps each covered
   *  date (tomorrow, plus Sunday when tomorrow is Saturday) to units booked; a missing date counts as 0. */
  recommendOrder(
    history: HistoryDay[],
    orderDate: string,
    onHand: number,
    booked: Record<string, number>,
  ): Recommendation {
    const tomorrow = addDays(orderDate, 1);
    const empty = {
      covers: [],
      expected_use: 0,
      expected_booked: 0,
      expected_emergency: 0,
      safety_stock: 0,
      order_up_to: 0,
      on_hand: onHand,
    };
    if (weekday(tomorrow) === NO_DELIVERY_WEEKDAY)
      return {
        order: 0,
        ...empty,
        note: "No delivery on Sunday; Saturday's order already covered it.",
      };
    const days =
      weekday(tomorrow) === 5 ? [tomorrow, addDays(tomorrow, 1)] : [tomorrow];
    const h = prepare(history);
    const parts = days.map((d) => this.parts(h, d, booked[d] ?? 0));
    const expected = parts.reduce((a, p) => a + p.m, 0);
    const sd = Math.sqrt(parts.reduce((a, p) => a + p.sd ** 2, 0));
    const target = expected + this.safetyZ * sd;
    return {
      order: Math.max(0, roundHalfEven(target - onHand)),
      covers: days,
      expected_use: round1(expected),
      expected_booked: round1(parts.reduce((a, p) => a + p.fromBooked, 0)),
      expected_emergency: round1(
        parts.reduce((a, p) => a + p.fromEmergency, 0),
      ),
      safety_stock: round1(this.safetyZ * sd),
      order_up_to: round1(target),
      on_hand: onHand,
    };
  }
}

/** What forecast.py's command line does: fit on history up to the order date, then recommend. */
export function recommendFromHistory(
  history: HistoryDay[],
  orderDate: string,
  onHand: number,
  booked: Record<string, number>,
  safetyZ = DEFAULT_SAFETY_Z,
) {
  const upTo = history.filter((d) => d.date <= orderDate);
  const model = new PlateletForecaster(safetyZ).fit(upTo);
  return {
    model,
    recommendation: model.recommendOrder(upTo, orderDate, onHand, booked),
  };
}
