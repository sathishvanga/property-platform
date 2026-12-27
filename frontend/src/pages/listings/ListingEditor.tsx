import { useParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { REPORT_REASON_LABELS, label } from "@/lib/labels";
import { LoadError, PageHeader, Spinner } from "@/ui";
import { AdvertisingNotice } from "../agency/AdvertisingNotice";
import { Forbidden } from "../Forbidden";
import { usePropertyQuery } from "../properties/queries";
import { ListingForm } from "./ListingForm";
import { PhotoManager } from "./PhotoManager";
import { PublishPanel } from "./PublishPanel";
import { usePropertyListing } from "./queries";

export function ListingEditor() {
  const { propertyId = "" } = useParams();
  const { canAny } = useAuth();
  if (!canAny("listings.manage", "listings.manage_own")) return <Forbidden />;
  return <ListingEditorBody propertyId={propertyId} />;
}

function ListingEditorBody({ propertyId }: { propertyId: string }) {
  const property = usePropertyQuery(propertyId);
  const listing = usePropertyListing(propertyId);
  if (property.isPending || listing.isPending) return <Spinner />;
  if (property.isError) return <LoadError error={property.error} thing="property" />;
  if (listing.isError) return <LoadError error={listing.error} thing="listing" />;
  const p = property.data;
  const l = listing.data;
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${propertyId}?section=letting`} title="Listing" subtitle={`${p.address_line1}, ${p.town} ${p.postcode}`} />
      <AdvertisingNotice />
      {l?.moderation && (
        <p role="alert" className="rounded-card border border-red-200 bg-red-50 p-4 text-sm font-semibold text-red-700">
          {`Removed from the marketplace by the platform: ${label(REPORT_REASON_LABELS, l.moderation.reason)}. Contact support to appeal.`}
        </p>
      )}
      {l ? (
        <>
          <PublishPanel listing={l} />
          <ListingForm key={l.id} propertyId={propertyId} listing={l} />
          <PhotoManager listing={l} />
        </>
      ) : (
        <>
          <p className="text-sm text-body">This property has no open listing. Fill in the details to create a draft, then add photos and publish it.</p>
          <ListingForm key="new" propertyId={propertyId} listing={null} />
        </>
      )}
    </div>
  );
}
