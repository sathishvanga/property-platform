import { Link } from "react-router-dom";
import { Card } from "@/ui";

export function ApplicationsCard({ propertyId }: { propertyId: string }) {
  return (
    <Card title="Applications">
      <p className="text-sm text-body">Applications received through this property's listings.</p>
      <Link to={`/applications?property_id=${propertyId}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
        View applications
      </Link>
    </Card>
  );
}
