import { Sidebar } from "@/components/sidebar";
import { Button } from "@/components/ui/button";
import { db } from "@/lib/db";
import {
  dailyHistory,
  latestRecordedDay,
  missingRecentDays,
  plateletDays,
  plateletSupplyId,
  unitsOnHand,
  PLATELET_SUPPLY,
} from "@/lib/platelet-history";
import {
  addDays,
  COVERAGE_LEVELS,
  DEFAULT_COVERAGE,
  LEVEL_DAYS,
  NO_DELIVERY_WEEKDAY,
  recommendFromHistory,
  weekday,
} from "@/lib/platelet-model";

export const dynamic = "force-dynamic";

type Search = { date?: string; on_hand?: string; coverage?: string };
const one = (v: string | string[] | undefined) =>
  typeof v === "string" ? v : undefined;
const isDate = (s: string | undefined): s is string =>
  !!s &&
  /^\d{4}-\d{2}-\d{2}$/.test(s) &&
  new Date(s + "T00:00:00Z").toISOString().startsWith(s);
const longDate = (s: string) =>
  new Date(s + "T12:00:00Z").toLocaleDateString("en-US", {
    weekday: "long",
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
const fmt = (x: number) => x.toFixed(1);

export default async function PlateletOrderPage({
  searchParams,
}: {
  searchParams: Promise<Record<keyof Search, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const sql = db();
  const supplyId = plateletSupplyId(sql);
  const latest = supplyId ? latestRecordedDay(sql, supplyId) : undefined;

  const frame = (body: React.ReactNode) => (
    <div className="workspace">
      <Sidebar active="platelets" />
      <main className="main">
        <header className="topbar">Workspace / Supplies</header>
        <div className="content">
          <h1>Platelet order</h1>
          <p className="platelet-lede">
            Tonight&apos;s recommended order for next-morning delivery: units
            booked on the calendar, plus a forecast of emergency use, plus
            safety stock for the coverage level you choose, minus what is
            already on the shelf.
          </p>
          {body}
        </div>
      </main>
    </div>
  );

  if (!supplyId || !latest)
    return frame(
      <p className="report-message" role="status">
        No platelet use is recorded yet. Add the supply &ldquo;
        {PLATELET_SUPPLY}&rdquo; and its usage, or run{" "}
        <code>corepack pnpm seed:platelets</code> to load the simulated
        hospital&apos;s history.
      </p>,
    );

  const dateParam = one(params.date);
  const date = isDate(dateParam) && dateParam <= latest ? dateParam : latest;
  const level =
    COVERAGE_LEVELS.find((c) => c.key === one(params.coverage)) ??
    COVERAGE_LEVELS.find((c) => c.key === DEFAULT_COVERAGE)!;
  const z = level.z;
  const coverage = level.label.replace(" (recommended)", "");
  const onHandParam = one(params.on_hand);
  const isLatest = date === latest;
  // The inventory table holds today's shelf; for an earlier evening the count has to be entered.
  const onHand =
    onHandParam && /^\d+$/.test(onHandParam)
      ? Number(onHandParam)
      : isLatest
        ? unitsOnHand(sql, supplyId, date)
        : undefined;

  const days = plateletDays(sql, supplyId);
  const missingDays = missingRecentDays(days, date);
  const tomorrow = addDays(date, 1);
  const covers =
    weekday(tomorrow) === 5 ? [tomorrow, addDays(tomorrow, 1)] : [tomorrow];
  const booked = Object.fromEntries(
    covers.map((d) => {
      const day = days.get(d);
      return [d, (d <= latest ? day?.booked : day?.upcomingBooked) ?? 0];
    }),
  );
  const bookedUnits = covers.reduce((n, d) => n + booked[d], 0);

  let result: ReturnType<typeof recommendFromHistory> | undefined;
  let problem: string | undefined;
  try {
    result = recommendFromHistory(
      dailyHistory(days, date),
      date,
      onHand ?? 0,
      booked,
      z,
    );
  } catch (error) {
    problem = (error as Error).message;
  }
  const rec = result?.recommendation;
  // Whole units: tonight's shelf plus the order (the order is already rounded), or the rounded target
  // when the shelf count is unknown.

  const model = result?.model;
  const noDelivery = weekday(tomorrow) === NO_DELIVERY_WEEKDAY;
  const actual = covers.every((d) => d <= latest && days.has(d))
    ? covers.reduce((n, d) => n + (days.get(d)?.total ?? 0), 0)
    : undefined;

  return frame(
    <>
      <form action="/platelet-order" className="report-filter">
        <label>
          Order evening
          <input
            type="date"
            name="date"
            max={latest}
            required
            defaultValue={date}
          />
        </label>
        <label>
          Units on the shelf
          <input
            type="number"
            name="on_hand"
            min={0}
            step={1}
            placeholder={isLatest ? undefined : "count"}
            defaultValue={onHandParam ?? (isLatest ? onHand : undefined)}
          />
        </label>
        <label>
          Coverage level
          <select name="coverage" defaultValue={level.key}>
            {COVERAGE_LEVELS.map((c) => (
              <option key={c.key} value={c.key}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
        <Button type="submit">Recommend</Button>
      </form>

      {missingDays.length > 0 && (
        <p className="report-message" role="status">
          No platelet records for {missingDays.length} of the {LEVEL_DAYS} days
          ending {date}. Missing dates within the forecast history count as zero
          use.
        </p>
      )}

      {problem ? (
        <p className="report-message" role="alert">
          {problem}
        </p>
      ) : noDelivery || !rec || !model ? (
        <p className="report-message" role="status">
          No order on Saturday evening: there is no Sunday delivery, and
          Friday&apos;s order already covered Saturday and Sunday.
        </p>
      ) : (
        <>
          <section className="metrics" aria-label="Recommendation">
            <div className="metric">
              <span className="metric-label">Order tonight</span>
              <strong>
                {onHand === undefined ? "—" : `${rec.order} units`}
              </strong>
            </div>
            <div className="metric">
              <span className="metric-label">
                Expected use, {covers.length === 2 ? "Sat + Sun" : "tomorrow"}
              </span>
              <strong>{fmt(rec.expected_use)} units</strong>
            </div>
            <div className="metric">
              <span className="metric-label">Target Stock</span>
              <strong>{rec.target_stock} units</strong>
            </div>
          </section>

          <section className="grid-panel platelet-panel">
            <div className="grid-toolbar">
              <h2>Why: order for {covers.map(longDate).join(" and ")}</h2>
            </div>
            <table className="platelet-table">
              <tbody>
                <tr>
                  <th scope="row">Units booked on the calendar</th>
                  <td>{bookedUnits}</td>
                  <td>{covers.map((d) => `${d}: ${booked[d]}`).join(", ")}</td>
                </tr>
                <tr className="platelet-input-row">
                  <th scope="row">Booked units expected to be used</th>
                  <td>{fmt(rec.expected_booked)}</td>
                  <td>
                    {Math.round(model.useRate * 100)}% of booked units were
                    transfused in this hospital&apos;s history
                  </td>
                </tr>
                <tr className="platelet-input-row">
                  <th scope="row">Expected emergency use</th>
                  <td>{fmt(rec.expected_emergency)}</td>
                  <td>
                    Average of the 28 days ending 2 days before, adjusted for
                    the day of the week
                  </td>
                </tr>
                <tr className="platelet-input-row">
                  <th scope="row">Safety stock</th>
                  <td>{fmt(rec.safety_stock)}</td>
                  <td>
                    Safety stock at the selected {coverage} coverage level
                  </td>
                </tr>
                <tr className="platelet-subtotal">
                  <th scope="row">Target Stock</th>
                  <td>{rec.target_stock}</td>
                  <td>
                    Minimum whole units needed to cover expected use and safety
                    stock
                  </td>
                </tr>
                <tr>
                  <th scope="row">Units on the shelf tonight</th>
                  <td>
                    {onHand === undefined
                      ? "—"
                      : onHand < 0
                        ? `+ ${-onHand}`
                        : `− ${onHand}`}
                  </td>
                  <td>
                    {onHandParam
                      ? "Entered"
                      : isLatest
                        ? "Unexpired platelet lots in inventory"
                        : "Enter the count for this evening"}
                  </td>
                </tr>
              </tbody>
              <tfoot>
                <tr className="platelet-total">
                  <th scope="row">Units to Order</th>
                  <td>{onHand === undefined ? "—" : rec.order}</td>
                  <td>
                    {onHand === undefined
                      ? "Enter the shelf count to calculate the order"
                      : "Any shortfall rounds up to a whole unit using the full forecast precision"}
                  </td>
                </tr>
              </tfoot>
            </table>
            {actual !== undefined && (
              <p className="platelet-sentence">
                Actually used (recorded) — {actual} units
              </p>
            )}
          </section>
        </>
      )}
    </>,
  );
}
