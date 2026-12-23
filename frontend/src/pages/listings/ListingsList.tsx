import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatRent } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Button, Card, EmptyState, LinkRow, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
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
      {list.isLoading ? (
        <Spinner />
      ) : list.error && list.items.length === 0 ? (
        <LoadError error={list.error} thing="list of listings" onRetry={list.refetch} />
      ) : list.items.length === 0 ? (
        <EmptyState title="No listings yet" text="Open a vacant property and choose Create listing to advertise it." />
      ) : (
        <Card className="p-2 md:p-3">
          <ul className="divide-y divide-surface">
            {list.items.map((l) => (
              <li key={l.id}>
                <LinkRow
                  to={`/properties/${l.property_id}/listing`}
                  icon="photo"
                  title={l.headline}
                  lines={[l.property_address, formatRent(l.rent_pence, l.rent_frequency)]}
                  badge={<StatusBadge status={l.status} />}
                />
              </li>
            ))}
          </ul>
          {list.error != null && (
            <p role="alert" className="mt-3 text-sm font-semibold text-red-700">
              Couldn't load more listings. {errorText(list.error, "Please try again.")}
            </p>
          )}
          {list.hasMore && (
            <Button variant="secondary" className="mt-3 w-full" loading={list.isLoadingMore} onClick={list.loadMore}>
              Load more
            </Button>
          )}
        </Card>
      )}
    </div>
  );
}
