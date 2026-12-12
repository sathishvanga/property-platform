import { Link } from "react-router-dom";
import { formatDate, formatRent } from "@/lib/format";
import { Card, KeyValue, StatusBadge } from "@/ui";
import { usePropertyListing } from "./queries";

export function ListingCard({ propertyId }: { propertyId: string }) {
  const listing = usePropertyListing(propertyId);
  const l = listing.data;
  return (
    <Card title="Listing">
      {listing.isPending ? (
        <p className="text-sm text-body">Loading the listing</p>
      ) : listing.isError ? (
        <p className="text-sm text-body">Could not load the listing.</p>
      ) : l ? (
        <KeyValue
          rows={[
            { label: "Status", value: <StatusBadge status={l.status} /> },
            { label: "Rent", value: formatRent(l.rent_pence, l.rent_frequency) },
            { label: "Available from", value: formatDate(l.available_from) },
            { label: "Photos", value: String(l.photos.filter((x) => x.status !== "rejected").length) },
          ]}
        />
      ) : (
        <p className="text-sm text-body">No open listing.</p>
      )}
      <Link to={`/properties/${propertyId}/listing`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
        {l ? "Manage listing" : "Create listing"}
      </Link>
    </Card>
  );
}
