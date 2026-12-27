import { formatDate } from "@/lib/format";
import { Badge, StatusBadge } from "@/ui";

/** Occupied or vacant today; a home whose tenancy starts later says from when, never "Vacant". */
export function OccupancyBadge({ occupancy, letFrom, archived = false }: { occupancy: string; letFrom: string | null; archived?: boolean }) {
  if (archived) return <StatusBadge status="archived" />;
  if (letFrom) return <Badge tone="blue">{`Let from ${formatDate(letFrom)}`}</Badge>;
  return <StatusBadge status={occupancy} />;
}
