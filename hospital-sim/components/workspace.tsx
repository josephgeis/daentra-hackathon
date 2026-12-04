"use client";
import { Sidebar, sections, icons } from "./sidebar";
import { theme, modules } from "./grid-theme";
import Link from "next/link";
import Select from "react-select";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { type ColDef } from "ag-grid-community";
import { AgGridReact, type CustomCellRendererProps } from "ag-grid-react";
import {
  CalendarDays,
  CalendarCheck2,
  ChevronRight,
  Clock3,
  Hospital,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { Button } from "./ui/button";
import {
  appointmentStatuses,
  inputType,
  usageFields,
  totalUnits,
  labels,
  references,
  singular,
  tables,
  titles,
  type Data,
  type Row,
  type Table,
} from "@/lib/schema";

function remainingUnits(lot: Row) {
  return (
    Number(lot.units) - Number(lot.units_used) - Number(lot.units_disposed)
  );
}

const gridTitles: Record<Table, string> = {
  appointments: "Appointments",
  patients: "Patient directory",
  appointment_supplies: "Required supplies",
  inventory: "Inventory lots",
  supplies: "Supplies",
};
const dateLabel = (v: string) =>
  new Date(v.length === 10 ? v + "T12:00" : v).toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    ...(v.length > 10 ? ({ hour: "numeric", minute: "2-digit" } as const) : {}),
  });

function linkedLabel(table: Table, row: Row, data: Data) {
  if (table === "patients") return String(row.name);
  if (table === "supplies") return String(row.description);
  const name = data.patients.find((p) => p.id === row.patient)?.name;
  return [dateLabel(String(row.date_time)), name, row.memo]
    .filter(Boolean)
    .join(" · ");
}
type Action = { kind: "add" | "edit" | "delete"; row?: Row };
function RecordDialog({
  table,
  action,
  data,
  close,
  saved,
  navigate,
  appointmentId,
}: {
  table: Table;
  action: Action;
  data: Data;
  close: () => void;
  saved: (row: Row) => void;
  navigate: (t: Table) => void;
  appointmentId?: number;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [supplyId, setSupplyId] = useState(Number(action.row?.supply_id ?? 0));
  const [lotQuantities, setLotQuantities] = useState<
    Record<string, number | string>
  >(() => JSON.parse(String(action.row?.lot_ids ?? "{}")));
  const lotIds = Object.keys(lotQuantities).map(Number);
  const lotOptions = data.inventory
    .filter((lot) => lot.supply_id === supplyId)
    .map((lot) => ({
      value: lot.id,
      label: `Lot #${lot.id} · ${remainingUnits(lot)} remaining · expires ${lot.expiration}`,
    }));
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  const missing = tables[table]
    .map((f) => references[f])
    .filter((t) => t && data[t].length === 0);
  const deleting = action.kind === "delete";
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const form = new FormData(e.currentTarget);
    const payload = Object.fromEntries(
      tables[table].map((field) => {
        const val =
          field === "appointment_id" && appointmentId
            ? appointmentId
            : form.get(field);
        if (field === "lot_ids")
          return [
            field,
            Object.fromEntries(
              Object.entries(lotQuantities).map(([id, qty]) => [
                id,
                Number(qty),
              ]),
            ),
          ];
        return [
          field,
          inputType(field) === "number" ||
          references[field] ||
          field === "confirmed" ||
          field === "emergency"
            ? Number(val)
            : val,
        ];
      }),
    );
    setBusy(true);
    setError("");
    try {
      const res = await fetch(
        "/api/" + table + (action.row ? "/" + action.row.id : ""),
        {
          method: deleting ? "DELETE" : action.row ? "PUT" : "POST",
          headers: { "Content-Type": "application/json" },
          body: deleting ? undefined : JSON.stringify(payload),
        },
      );
      if (!res.ok) {
        const body = await res.json();
        throw Error(body.error || "Could not save the change.");
      }
      if (deleting) saved(action.row!);
      else {
        const row = await res.json();
        if (row.lot_ids !== undefined)
          row.lot_ids = JSON.stringify(row.lot_ids);
        saved(row);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not reach the server.",
      );
      setBusy(false);
    }
  }
  return (
    <dialog
      className="editor"
      ref={ref}
      aria-labelledby="dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <form onSubmit={submit}>
        <div className="dialog-heading">
          <h2 id="dialog-title">
            {deleting ? "Delete" : action.row ? "Edit" : "New"}{" "}
            {singular[table]}
          </h2>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            disabled={busy}
            aria-label="Close dialog"
            onClick={close}
          >
            <X size={17} />
          </Button>
        </div>
        {deleting ? (
          <p>
            Delete {singular[table]} #{action.row!.id}?{" "}
            {table === "appointments"
              ? "Its supply requirements will also be deleted."
              : ""}
          </p>
        ) : missing.length ? (
          <div className="prerequisites">
            <p>
              Add{" "}
              {missing
                .map((t) =>
                  t === "appointments" ? "an appointment" : "a " + singular[t],
                )
                .join(" and ")}{" "}
              first.
            </p>
            {missing.map((t) => (
              <Button
                key={t}
                type="button"
                variant="outline"
                onClick={() => navigate(t)}
              >
                Open {titles[t].toLowerCase()}
              </Button>
            ))}
          </div>
        ) : (
          <div className="fields">
            {tables[table]
              .filter((field) => !(appointmentId && field === "appointment_id"))
              .map((field) =>
                field === "lot_ids" ? (
                  <div className="lot-field" key={field}>
                    <label htmlFor="used-lots">{labels[field]}</label>
                    <Select
                      isMulti
                      inputId="used-lots"
                      instanceId="used-lots"
                      options={lotOptions}
                      value={lotIds.map(
                        (value) =>
                          lotOptions.find(
                            (option) => option.value === value,
                          ) ?? { value, label: `Lot #${value} · unavailable` },
                      )}
                      onChange={(options) =>
                        setLotQuantities((old) =>
                          Object.fromEntries(
                            options.map(({ value }) => [
                              value,
                              old[value] ?? "",
                            ]),
                          ),
                        )
                      }
                      isDisabled={!supplyId}
                      closeMenuOnSelect={false}
                      tabSelectsValue={false}
                      menuPlacement="auto"
                      placeholder={
                        supplyId
                          ? "Search inventory lots…"
                          : "Select a supply first"
                      }
                      noOptionsMessage={({ inputValue }) =>
                        inputValue
                          ? "No matching lots"
                          : "No more lots for this supply"
                      }
                    />
                    {lotIds.map((id) => (
                      <label key={id}>
                        Units from lot #{id}
                        <input
                          type="number"
                          min={0}
                          step={1}
                          required
                          value={lotQuantities[id]}
                          onChange={(event) =>
                            setLotQuantities({
                              ...lotQuantities,
                              [id]: event.target.value,
                            })
                          }
                        />
                      </label>
                    ))}
                  </div>
                ) : (
                  <label key={field}>
                    {labels[field]}
                    {references[field] ? (
                      <select
                        name={field}
                        required
                        defaultValue={action.row?.[field] ?? ""}
                        onChange={
                          field === "supply_id"
                            ? (event) => {
                                setSupplyId(Number(event.target.value));
                                setLotQuantities({});
                              }
                            : undefined
                        }
                      >
                        <option value="" disabled>
                          Select {singular[references[field]]}
                        </option>
                        {data[references[field]].map((r) => (
                          <option key={r.id} value={r.id}>
                            {linkedLabel(references[field], r, data)} (#{r.id})
                          </option>
                        ))}
                      </select>
                    ) : field === "status" ? (
                      <select
                        name={field}
                        defaultValue={action.row?.status ?? "booked"}
                      >
                        {Object.entries(appointmentStatuses).map(
                          ([value, label]) => (
                            <option key={value} value={value}>
                              {label}
                            </option>
                          ),
                        )}
                      </select>
                    ) : field === "confirmed" || field === "emergency" ? (
                      <select
                        name={field}
                        defaultValue={action.row?.[field] ?? 0}
                      >
                        <option value={0}>
                          {field === "emergency" ? "No" : "Pending"}
                        </option>
                        <option value={1}>
                          {field === "emergency" ? "Yes" : "Confirmed"}
                        </option>
                      </select>
                    ) : field === "actual_units_used" ||
                      field === "units_used" ? (
                      <input
                        type="text"
                        name={field}
                        title="Calculated from lot allocations"
                        readOnly
                        value={
                          field === "units_used"
                            ? (action.row?.units_used ?? 0)
                            : totalUnits(lotQuantities)
                        }
                      />
                    ) : field === "memo" ? (
                      <textarea
                        name={field}
                        rows={3}
                        defaultValue={action.row?.[field]}
                      />
                    ) : (
                      <input
                        name={field}
                        required
                        type={inputType(field)}
                        step={
                          ["weight", "height"].includes(field)
                            ? "any"
                            : undefined
                        }
                        min={
                          field === "units"
                            ? table === "inventory"
                              ? 0
                              : 1
                            : usageFields.includes(field)
                              ? 0
                              : undefined
                        }
                        defaultValue={
                          action.row?.[field] ??
                          (usageFields.includes(field) ? 0 : undefined)
                        }
                      />
                    )}
                  </label>
                ),
              )}
          </div>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <Button
            type="button"
            variant="outline"
            onClick={close}
            disabled={busy}
          >
            Cancel
          </Button>
          {(deleting || !missing.length) && (
            <Button
              type="submit"
              disabled={busy}
              variant={deleting ? "destructive" : "default"}
            >
              {busy
                ? "Saving…"
                : deleting
                  ? "Delete"
                  : action.row
                    ? "Save changes"
                    : "Create " + singular[table]}
            </Button>
          )}
        </div>
      </form>
    </dialog>
  );
}
export default function Workspace({
  initial,
  initialTable = "appointments",
  appointment,
}: {
  initial: Data;
  initialTable?: Table;
  appointment?: Row;
}) {
  const [data, setData] = useState(initial),
    [table, setTable] = useState<Table>(initialTable),
    [query, setQuery] = useState(""),
    [action, setAction] = useState<Action | null>(null);
  const today = new Date().toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
  function navigate(next: Table) {
    if (appointment || next === "inventory") {
      window.location.assign(next === "appointments" ? "/" : "/?view=" + next);
      return;
    }
    setTable(next);
    setQuery("");
    setAction(null);
  }
  function saved(row: Row) {
    setData((prev) => {
      let rows =
        action?.kind === "add"
          ? [...prev[table], row]
          : prev[table].flatMap((r) =>
              r.id !== row.id ? [r] : action?.kind === "delete" ? [] : [row],
            );
      if (table === "appointments")
        rows = rows.sort(
          (a, b) =>
            String(a.date_time).localeCompare(String(b.date_time)) ||
            a.id - b.id,
        );
      const next = { ...prev, [table]: rows };
      if (table === "appointments" && action?.kind === "delete")
        next.appointment_supplies = prev.appointment_supplies.filter(
          (r) => r.appointment_id !== row.id,
        );
      return next;
    });
    setAction(null);
    if (
      table === "appointment_supplies" ||
      (table === "appointments" && action?.kind === "delete")
    ) {
      void fetch("/api/inventory", { cache: "no-store" })
        .then(async (response) => {
          if (response.ok) {
            const inventory: Row[] = await response.json();
            setData((prev) => ({ ...prev, inventory }));
          }
        })
        .catch(console.error);
    }
  }
  const columns = useMemo<ColDef<Row>[]>(
    () => [
      {
        field: "id",
        headerName: "ID",
        width: 78,
        flex: 0,
        valueFormatter: (p) => "#" + p.value,
      },
      ...tables[table]
        .filter((field) => !(appointment && field === "appointment_id"))
        .map((field): ColDef<Row> => ({
          field,
          headerName: labels[field],
          minWidth:
            field === "date_time" || field === "appointment_id" ? 215 : 125,
          valueGetter: ({ data: row }) => {
            if (!row) return "";
            if (references[field]) {
              const rel = data[references[field]].find(
                (r) => r.id === row[field],
              );
              return rel
                ? linkedLabel(references[field], rel, data)
                : "#" + row[field];
            }
            if (field === "emergency") return row[field] ? "Yes" : "No";
            if (field === "status") return appointmentStatuses[row[field]];
            if (field === "lot_ids")
              return (
                Object.entries(JSON.parse(String(row[field])))
                  .map(([id, qty]) => "#" + id + " × " + qty)
                  .join(", ") || "—"
              );
            if (field === "confirmed")
              return row[field] ? "Confirmed" : "Pending";
            return row[field];
          },
          ...(["date", "datetime-local"].includes(inputType(field))
            ? {
                valueFormatter: (p: { value: unknown }) =>
                  dateLabel(String(p.value)),
              }
            : {}),
          ...(field === "memo" && table === "appointments"
            ? {
                cellRenderer: ({ data: row }: CustomCellRendererProps<Row>) =>
                  row ? (
                    <Link
                      className="appointment-link"
                      href={"/appointments/" + row.id}
                    >
                      {row.memo || "Appointment #" + row.id}
                    </Link>
                  ) : null,
              }
            : {}),
          ...(field === "confirmed" || field === "status"
            ? {
                cellRenderer: (p: CustomCellRendererProps<Row>) => (
                  <span className={"status " + String(p.value).toLowerCase()}>
                    {p.value}
                  </span>
                ),
              }
            : {}),
        })),
      ...(table === "inventory"
        ? [
            {
              colId: "available",
              headerName: "Available units",
              minWidth: 140,
              valueGetter: ({ data: lot }: { data?: Row }) =>
                lot ? remainingUnits(lot) : null,
            },
          ]
        : []),
      {
        colId: "actions",
        headerName: "Actions",
        width: 108,
        flex: 0,
        sortable: false,
        pinned: "right",
        cellRenderer: ({ data: r }: CustomCellRendererProps<Row>) =>
          r ? (
            <div className="row-actions">
              <Button
                size="icon"
                variant="ghost"
                aria-label={"Edit " + singular[table] + " " + r.id}
                onClick={() => setAction({ kind: "edit", row: r })}
              >
                <Pencil size={15} />
              </Button>
              <Button
                size="icon"
                variant="ghost"
                aria-label={"Delete " + singular[table] + " " + r.id}
                onClick={() => setAction({ kind: "delete", row: r })}
              >
                <Trash2 size={15} />
              </Button>
            </div>
          ) : null,
      },
    ],
    [table, data, appointment],
  );
  const booked = data.appointments.filter((row) => row.status === "booked");
  const total = booked.length,
    confirmed = booked.filter((row) => row.confirmed).length;
  const metrics = [
    { label: "Scheduled appointments", value: total, Icon: CalendarDays },
    { label: "Confirmed", value: confirmed, Icon: CalendarCheck2 },
    { label: "Awaiting confirmation", value: total - confirmed, Icon: Clock3 },
  ];
  const rows = data[table];
  const section = sections.find((s) =>
    s.items.some((t) => t === (appointment ? "appointments" : table)),
  )!;
  const Icon = icons[table];
  return (
    <div className="workspace">
      <Sidebar
        active={appointment ? "appointments" : table}
        navigate={navigate}
      />
      <main className="main">
        <header className="topbar">
          <div>
            <Hospital size={17} /> Workspace <ChevronRight size={14} />{" "}
            <b>{section.label}</b>
          </div>
          <time suppressHydrationWarning>{today}</time>
        </header>
        <div className="content">
          {appointment && (
            <section className="appointment-overview">
              <Link className="appointment-link" href="/">
                Back to procedure schedule
              </Link>
              <p className="appointment-id">Appointment #{appointment.id}</p>
              <h1>{appointment.memo || "Appointment details"}</h1>
              <dl>
                <div>
                  <dt>Patient</dt>
                  <dd>
                    {
                      data.patients.find(
                        (row) => row.id === appointment.patient,
                      )?.name
                    }
                  </dd>
                </div>
                <div>
                  <dt>Scheduled for</dt>
                  <dd>{dateLabel(String(appointment.date_time))}</dd>
                </div>
                <div>
                  <dt>Confirmation</dt>
                  <dd>
                    <span
                      className={
                        "status " +
                        (appointment.confirmed ? "confirmed" : "pending")
                      }
                    >
                      {appointment.confirmed ? "Confirmed" : "Pending"}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>Status</dt>
                  <dd>{appointmentStatuses[appointment.status]}</dd>
                </div>
                <div>
                  <dt>Emergency</dt>
                  <dd>{appointment.emergency ? "Yes" : "No"}</dd>
                </div>
              </dl>
            </section>
          )}
          <div className="page-heading">
            {appointment ? <h2>Supply needs</h2> : <h1>{titles[table]}</h1>}
            <Button onClick={() => setAction({ kind: "add" })}>
              <Plus size={17} />
              New {singular[table]}
            </Button>
          </div>
          {table === "appointments" && (
            <div className="metrics">
              {metrics.map(({ label, value, Icon }) => (
                <div key={label} className="metric">
                  <span className="metric-icon">
                    <Icon size={19} />
                  </span>
                  <span className="metric-label">{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </div>
          )}
          <section className="grid-panel" aria-label={gridTitles[table]}>
            <div className="grid-toolbar">
              <h2>{gridTitles[table]}</h2>
              <label className="search">
                <Search size={16} />
                <input
                  aria-label={"Search " + gridTitles[table]}
                  placeholder={"Search " + gridTitles[table].toLowerCase()}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
            </div>
            <div className="grid-wrap">
              <AgGridReact<Row>
                key={table}
                modules={modules}
                theme={theme}
                rowData={rows}
                columnDefs={columns}
                defaultColDef={{
                  flex: 1,
                  minWidth: 64,
                  sortable: true,
                  resizable: true,
                }}
                getRowId={(p) => String(p.data.id)}
                quickFilterText={query}
                noRowsOverlayComponent={() => (
                  <div className="empty">
                    <Icon size={25} />
                    <strong>No {gridTitles[table].toLowerCase()} yet</strong>
                    <span>
                      Create your first {singular[table]} to get started.
                    </span>
                  </div>
                )}
              />
            </div>
            <div className="grid-footer">
              {rows.length} {rows.length === 1 ? "record" : "records"}
            </div>
          </section>
        </div>
      </main>
      {action && (
        <RecordDialog
          table={table}
          action={action}
          data={data}
          close={() => setAction(null)}
          saved={saved}
          navigate={navigate}
          appointmentId={appointment?.id}
        />
      )}
    </div>
  );
}
