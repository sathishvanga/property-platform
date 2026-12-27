import { Link, useParams } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { roleGroup } from "@/layout/nav";
import { formatDate, formatRent } from "@/lib/format";
import { APPROVAL_AUTHORITY_LABELS, FURNISHING_LABELS, JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge, useSections } from "@/ui";
import { Forbidden } from "../Forbidden";
import { ApplicationsCard } from "../applications/ApplicationsCard";
import { ListingCard } from "../listings/ListingCard";
import { ApprovalToggle } from "./ApprovalToggle";
import { OccupancyBadge } from "./OccupancyBadge";
import { PropertyActions } from "./PropertyActions";
import { TenanciesCard } from "../tenancies/TenanciesCard";
import { termText } from "../tenancies/queries";
import { PropertyInspectionsCard } from "../inspections/InspectionCards";
import { IssuesCard } from "../issues/IssuesCard";
import { MessagesCard } from "../messages/MessagesCard";
import { ViewingsCard } from "../viewings/ViewingsCard";
import { LandlordsCard } from "./LandlordsCard";
import { PropertyAccessCard } from "./PropertyAccessCard";
import { TimelineCard } from "../activity/ActivityCards";
import { usePropertyQuery } from "./queries";

type PropertyOut = components["schemas"]["PropertyOut"];

export function PropertyDetail() {
  const { propertyId = "" } = useParams();
  const { can } = useAuth();
  if (!can("properties.view")) return <Forbidden />;
  return <PropertyDetailBody propertyId={propertyId} />;
}

function fullAddress(p: PropertyOut): string {
  return [p.address_line1, p.address_line2, p.town, p.postcode].filter(Boolean).join(", ");
}

function CurrentTenancyCard({ property, canOpen }: { property: PropertyOut; canOpen: boolean }) {
  const t = property.current_tenancy;
  return (
    <Card title="Current tenancy">
      {t ? (
        <>
          <KeyValue
            rows={[
              { label: "Rent", value: formatRent(t.rent_pence, t.rent_frequency) },
              { label: "Term", value: termText(t, formatDate) },
              ...(t.ended_on ? [{ label: "Ends on", value: formatDate(t.ended_on) }] : []),
              { label: "Lead tenant", value: t.lead_tenant_name ?? "-" },
              { label: "Status", value: <StatusBadge status={t.status} /> },
            ]}
          />
          {canOpen && (
            <Link to={`/tenancies/${t.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
              View tenancy
            </Link>
          )}
        </>
      ) : (
        <p className="text-sm text-body">No current tenancy.</p>
      )}
    </Card>
  );
}

function PropertyDetailBody({ propertyId }: { propertyId: string }) {
  const { canAny, role } = useAuth();
  // A landlord with the `_own` permissions only ever sees properties they are a landlord of.
  const canEdit = canAny("properties.manage", "properties.manage_own");
  // Spec 4.3: only landlords under an agency see who at the agency can open the property.
  const selfManaged = useSelfManaged();
  const showAccess = roleGroup(role) === "landlord" && !selfManaged;
  const query = usePropertyQuery(propertyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="property" />;
  return <PropertyPage property={query.data} canEdit={canEdit} showAccess={showAccess} />;
}

function PropertyPage({ property: p, canEdit, showAccess }: { property: PropertyOut; canEdit: boolean; showAccess: boolean }) {
  const { can, canAny, role } = useAuth();
  const listings = canAny("listings.manage", "listings.manage_own") && !p.archived_at;
  const messages = can("messages.use") && (can("messages.manage") || roleGroup(role) === "landlord");
  const { section, tabs } = useSections("Property sections", [
    { key: "overview", label: "Overview" },
    ...(listings || can("applications.view") || can("viewings.view") ? [{ key: "letting", label: "Letting" }] : []),
    ...(can("tenancies.view") ? [{ key: "tenancies", label: "Tenancies" }] : []),
    ...(can("issues.view") || can("inspections.view") ? [{ key: "repairs", label: "Repairs and visits" }] : []),
    { key: "activity", label: messages ? "Messages and activity" : "Activity" },
  ]);
  return (
    <div className="space-y-4">
      <PageHeader
        back="/properties"
        title={p.address_line1}
        subtitle={`${p.town} ${p.postcode}`}
        actions={canEdit ? <PropertyActions property={p} canArchive={p.can_manage} /> : undefined}
        badge={<OccupancyBadge occupancy={p.occupancy} letFrom={p.let_from} archived={p.archived_at !== null} />}
      >
        {tabs}
      </PageHeader>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {section === "overview" && (
          <>
        <Card title="Property details">
          <KeyValue
            rows={[
              { label: "Reference", value: p.reference || "-" },
              { label: "Address", value: fullAddress(p) },
              { label: "Type", value: label(PROPERTY_TYPE_LABELS, p.property_type) },
              { label: "Bedrooms", value: String(p.bedrooms) },
              { label: "Bathrooms", value: String(p.bathrooms) },
              { label: "Furnishing", value: label(FURNISHING_LABELS, p.furnishing) },
              { label: "Jurisdiction", value: label(JURISDICTION_LABELS, p.jurisdiction) },
              { label: "Applications", value: label(APPROVAL_AUTHORITY_LABELS, p.approval_authority) },
            ]}
          />
        </Card>
            <CurrentTenancyCard property={p} canOpen={can("tenancies.manage")} />
            <LandlordsCard property={p} />
            {p.can_set_approval && <ApprovalToggle property={p} />}
            {showAccess && <PropertyAccessCard propertyId={p.id} />}
          </>
        )}
        {section === "letting" && (
          <>
            {listings && <ListingCard propertyId={p.id} />}
            {can("applications.view") && <ApplicationsCard propertyId={p.id} />}
            {can("viewings.view") && <ViewingsCard propertyId={p.id} />}
          </>
        )}
        {section === "tenancies" && <TenanciesCard property={p} />}
        {section === "repairs" && (
          <>
            {can("issues.view") && (
              <IssuesCard
                scope={{ propertyId: p.id }}
                action={can("issues.manage") && !p.archived_at ? { label: "Record an issue", to: `/issues/new?property=${p.id}` } : undefined}
              />
            )}
            {can("inspections.view") && <PropertyInspectionsCard propertyId={p.id} archived={p.archived_at !== null} />}
          </>
        )}
        {section === "activity" && (
          <>
            {messages && <MessagesCard scope={{ propertyId: p.id }} start={p.archived_at ? undefined : { kind: "property", propertyId: p.id }} />}
            <TimelineCard propertyId={p.id} />
          </>
        )}
      </div>
    </div>
  );
}
