import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { EmptyState, PageHeader, RecordList, StatusBadge } from "@/ui";
import { AdvertisingNotice } from "../agency/AdvertisingNotice";
import { Forbidden } from "../Forbidden";

type ListingOut = components["schemas"]["ListingOut"];

export function ListingsList() {
  const { canAny } = useAuth();
  if (!canAny("listings.manage", "listings.manage_own")) return <Forbidden />;
  return <ListingsListBody />;
}

function ListingsListBody() {
  const list = useCursorList<ListingOut>(["listings", "all"], async (cursor) =>
    unwrap(await api.GET("/api/v1/listings", { params: { query: { cursor: cursor ?? undefined, limit: 25 } } })),
  );
  return (
    <div className="space-y-4">
      <PageHeader title="Listings" subtitle="Create a listing from a vacant property's page." />
      <AdvertisingNotice />
      <RecordList
        list={list}
        things="listings"
        head={["Listing", "Home", "Rent", "Status"]}
        row={(l) => ({
          to: `/properties/${l.property_id}/listing`,
          title: l.headline,
          cells: [l.property_address, formatRent(l.rent_pence, l.rent_frequency)],
          badge: <StatusBadge status={l.status} />,
        })}
        empty={<EmptyState title="No listings yet" text="Open a vacant property and choose Create listing to advertise it." />}
      />
    </div>
  );
}
