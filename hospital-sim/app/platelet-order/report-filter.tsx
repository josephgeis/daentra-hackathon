"use client";

import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { COVERAGE_LEVELS } from "@/lib/platelet-model";

export function ReportFilter({
  latest,
  date,
  onHand,
  isLatest,
  coverage,
}: {
  latest: string;
  date: string;
  onHand?: string | number;
  isLatest: boolean;
  coverage: string;
}) {
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  return (
    <form action="/platelet-order" className="report-filter">
      <label>
        Order evening
        <input
          type="date"
          name="date"
          max={latest}
          required
          defaultValue={date}
          onChange={(event) => {
            const form = event.currentTarget.form;
            clearTimeout(timer.current);
            timer.current = setTimeout(() => form?.requestSubmit(), 300);
          }}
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
          defaultValue={onHand}
          onChange={(event) => {
            const form = event.currentTarget.form;
            clearTimeout(timer.current);
            timer.current = setTimeout(() => form?.requestSubmit(), 500);
          }}
        />
      </label>
      <label>
        Coverage level
        <select
          name="coverage"
          defaultValue={coverage}
          onChange={(event) => event.currentTarget.form?.requestSubmit()}
        >
          {COVERAGE_LEVELS.map((c) => (
            <option key={c.key} value={c.key}>
              {c.label}
            </option>
          ))}
        </select>
      </label>
      <Button type="submit">Recommend</Button>
    </form>
  );
}
