import type { components } from "@/api/schema";
import { Badge, Card } from "@/ui";

type PropertyOut = components["schemas"]["PropertyOut"];

export function LandlordsCard({ property }: { property: PropertyOut }) {
  return (
    <Card title="Landlords">
      <ul className="divide-y divide-surface">
        {property.landlords.map((l) => (
          <li key={l.user_id} className="flex flex-wrap items-center gap-2 py-2.5">
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold text-navy">{l.full_name}</p>
              {l.email && <p className="truncate text-xs text-body">{l.email}</p>}
            </div>
            {l.is_primary && <Badge tone="blue">Primary</Badge>}
            {l.membership_status === "pending" && <Badge tone="amber">Invited</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
