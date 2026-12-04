"use client";
import Link from "next/link";
import {
  Activity,
  Boxes,
  CalendarDays,
  ClipboardList,
  Package,
  Users,
  ListChecks,
  Droplet,
} from "lucide-react";
import { titles, type Table } from "@/lib/schema";
export const sections = [
  { label: "Scheduling", items: ["appointments", "patients"] },
  {
    label: "Supplies",
    items: ["appointment_supplies", "inventory", "supplies"],
  },
] as const;
export const icons = {
  appointments: CalendarDays,
  patients: Users,
  appointment_supplies: ClipboardList,
  inventory: Boxes,
  supplies: Package,
};
export function Sidebar({
  active,
  navigate,
}: {
  active: Table | "daily" | "platelets";
  navigate?: (table: Table) => void;
}) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">
          <Activity />
        </span>
        Hospital Sim
      </div>
      <nav aria-label="Workspace navigation">
        {sections.map((s) => (
          <div key={s.label} className="nav-group">
            <div className="nav-label">{s.label}</div>
            {s.items.map((t) => {
              const ItemIcon = icons[t];
              return (
                <button
                  key={t}
                  type="button"
                  className="nav-item"
                  aria-current={active === t ? "page" : undefined}
                  onClick={() =>
                    navigate
                      ? navigate(t)
                      : window.location.assign(
                          t === "appointments" ? "/" : "/?view=" + t,
                        )
                  }
                >
                  <ItemIcon size={18} />
                  {titles[t]}
                </button>
              );
            })}
            {s.label === "Supplies" && (
              <Link
                className="nav-item"
                aria-current={active === "daily" ? "page" : undefined}
                href="/daily-supplies"
              >
                <ListChecks size={18} />
                Daily supply needs
              </Link>
            )}
            {s.label === "Supplies" && (
              <Link
                className="nav-item"
                aria-current={active === "platelets" ? "page" : undefined}
                href="/platelet-order"
              >
                <Droplet size={18} />
                Platelet order
              </Link>
            )}
          </div>
        ))}
      </nav>
    </aside>
  );
}
