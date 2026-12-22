import { Link } from "react-router-dom";
import { Card } from "@/ui";
import { ActivityList } from "./ActivityList";

/** Home: the latest five lines, with the way to the full page (spec D12). */
export function RecentActivityCard() {
  return (
    <Card title="Recent activity">
      <ActivityList scope={{ limit: 5 }} paged={false} />
      <Link to="/activity" className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
        See all activity
      </Link>
    </Card>
  );
}

/** The timeline of one property or one tenancy. */
export function TimelineCard({ propertyId, tenancyId }: { propertyId?: string; tenancyId?: string }) {
  return (
    <Card title="Activity">
      <ActivityList scope={{ propertyId, tenancyId, limit: 10 }} showProperty={false} />
    </Card>
  );
}
