"use client";
import { AgGridReact } from "ag-grid-react";
import { modules, theme } from "./grid-theme";
import type { SupplyTotal } from "@/lib/daily-supplies";
export function DailySupplyGrid({ rows }: { rows: SupplyTotal[] }) {
  return (
    <div className="grid-wrap">
      <AgGridReact<SupplyTotal>
        modules={modules}
        theme={theme}
        rowData={rows}
        defaultColDef={{ sortable: true, resizable: true }}
        columnDefs={[
          {
            field: "description",
            headerName: "Supply",
            flex: 2,
            minWidth: 150,
          },
          {
            field: "appointments",
            headerName: "Appointments",
            flex: 1,
            minWidth: 120,
          },
          {
            field: "units",
            headerName: "Required units",
            flex: 1,
            minWidth: 125,
          },
        ]}
      />
    </div>
  );
}
