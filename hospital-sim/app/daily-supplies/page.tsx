import { Sidebar } from "@/components/sidebar";
import { Button } from "@/components/ui/button";
import { DailySupplyGrid } from "@/components/daily-supply-grid";
import { dailySupplies } from "@/lib/daily-supplies";
import { db } from "@/lib/db";
export default async function DailySuppliesPage({
  searchParams,
}: {
  searchParams: Promise<{ date?: string | string[] }>;
}) {
  const { date: input } = await searchParams;
  const today = new Date();
  const localDate = [
    today.getFullYear(),
    String(today.getMonth() + 1).padStart(2, "0"),
    String(today.getDate()).padStart(2, "0"),
  ].join("-");
  const date = input ?? localDate;
  const parsed =
    typeof date === "string" ? new Date(date + "T12:00:00Z") : new Date(NaN);
  const valid =
    typeof date === "string" &&
    /^\d{4}-\d{2}-\d{2}$/.test(date) &&
    Number.isFinite(+parsed) &&
    parsed.toISOString().slice(0, 10) === date;
  const rows = valid ? dailySupplies(db(), date) : [];
  return (
    <div className="workspace">
      <Sidebar active="daily" />
      <main className="main">
        <header className="topbar">Workspace / Supplies</header>
        <div className="content">
          <h1>Daily supply needs</h1>
          <form action="/daily-supplies" className="report-filter">
            <label>
              Appointment date
              <input
                type="date"
                name="date"
                required
                defaultValue={valid ? date : ""}
              />
            </label>
            <Button type="submit">View totals</Button>
          </form>
          {valid ? (
            <section className="grid-panel">
              <div className="grid-toolbar">
                <h2>
                  Supply totals for{" "}
                  {parsed.toLocaleDateString("en-US", {
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                    timeZone: "UTC",
                  })}
                </h2>
              </div>
              {rows.length ? (
                <DailySupplyGrid rows={rows} />
              ) : (
                <p className="report-message">
                  No supply requirements for this date.
                </p>
              )}
            </section>
          ) : (
            <p role="alert">Enter a valid appointment date.</p>
          )}
        </div>
      </main>
    </div>
  );
}
