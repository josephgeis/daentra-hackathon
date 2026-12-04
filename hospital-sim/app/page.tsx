import Workspace from "@/components/workspace";
import { workspaceData } from "@/lib/workspace-data";
import { tables, type Table } from "@/lib/schema";
export const dynamic = "force-dynamic";
export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ view?: string }>;
}) {
  const { view } = await searchParams;
  const initialTable =
    view && Object.hasOwn(tables, view) ? (view as Table) : "appointments";
  return <Workspace initial={workspaceData()} initialTable={initialTable} />;
}
