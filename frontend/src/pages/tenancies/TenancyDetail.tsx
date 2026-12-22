import { Link, Navigate, useParams } from "react-router-dom";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate, formatRent } from "@/lib/format";
import { roleGroup } from "@/layout/nav";
import { END_REASON_LABELS, JURISDICTION_LABELS, label } from "@/lib/labels";
import { Badge, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge } from "@/ui";
import { AgreementCard } from "../agreements/AgreementCard";
import { Forbidden } from "../Forbidden";
import { TenancyInspectionsCard } from "../inspections/InspectionCards";
import { IssuesCard } from "../issues/IssuesCard";
import { MessagesCard } from "../messages/MessagesCard";
import { TenancyDepositCard } from "../rent/DepositCard";
import { TenancyRentCard } from "../rent/RentCards";
import { ActiveManagement } from "./ActiveManagement";
import { DraftManagement } from "./DraftManagement";
import { readOnlyText } from "../move-out/labels";
import { MoveOutCard } from "../move-out/MoveOutCard";
import { ArchiveCard } from "../move-out/MoveOutDialogs";
import { RenewalCard, showsRenewalCard } from "../move-out/RenewalCard";
import { TimelineCard } from "../activity/ActivityCards";
import { termText, useTenancyQuery } from "./queries";

type TenancyOut = components["schemas"]["TenancyOut"];

export function TenancyDetail() {
  const { tenancyId = "" } = useParams();
  const { can, role } = useAuth();
  if (roleGroup(role) === "tenant") return <Navigate to="/tenancy" replace />;
  if (!can("tenancies.view")) return <Forbidden />;
  return <TenancyDetailBody tenancyId={tenancyId} />;
}

function TenantsCard({ tenancy }: { tenancy: TenancyOut }) {
  const { can } = useAuth();
  return (
    <Card title="Tenants">
      <ul className="divide-y divide-surface">
        {tenancy.tenants.map((t) => (
          <li key={t.id} className="flex flex-wrap items-center gap-2 py-2.5">
            <div className="min-w-0 flex-1">
              {t.user_id && can("people.view") ? (
                <Link to={`/people/${t.user_id}`} className="block truncate text-sm font-semibold text-primary">{t.full_name}</Link>
              ) : (
                <p className="truncate text-sm font-semibold text-navy">{t.full_name}</p>
              )}
              {t.email && <p className="truncate text-xs text-body">{t.email}</p>}
            </div>
            {t.is_lead && <Badge tone="blue">Lead</Badge>}
            {t.pending_invite && <Badge tone="amber">Invite pending</Badge>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function TenancyDetailBody({ tenancyId }: { tenancyId: string }) {
  const { can } = useAuth();
  const query = useTenancyQuery(tenancyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="tenancy" />;
  const t = query.data;
  const addressParts = t.property_address.split(", ");
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${t.property_id}`} title={addressParts[0]} subtitle={[addressParts.slice(1).join(", "), termText(t, formatDate)].filter(Boolean).join(" · ")} />
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={t.status} />
        {t.archived_at && <Badge tone="gray">Archived</Badge>}
      </div>
      {t.archived_at && <p className="text-sm font-semibold text-navy">{readOnlyText(t.archived_at)}</p>}
      <div className="grid gap-4 md:grid-cols-2">
        <Card title="Tenancy details">
          <KeyValue
            rows={[
              { label: "Start", value: formatDate(t.start_date) },
              { label: "End", value: t.end_date ? formatDate(t.end_date) : "Periodic (no fixed end)" },
              { label: "Rent", value: formatRent(t.rent_pence, t.rent_frequency) },
              { label: "Notice period", value: `${t.notice_period_days} days` },
              { label: "Jurisdiction", value: label(JURISDICTION_LABELS, t.jurisdiction) },
              { label: "Landlord", value: t.landlord_names.join(", ") || "-" },
              ...(t.ended_on ? [{ label: t.status === "ended" ? "Ended on" : "Ends on", value: formatDate(t.ended_on) }] : []),
              ...(t.end_reason ? [{ label: "End reason", value: label(END_REASON_LABELS, t.end_reason) }] : []),
            ]}
          />
        </Card>
        <TenantsCard tenancy={t} />
        {/* Landlords never see tenancy conversations (spec 7a, D1): the managing side only. */}
        {can("messages.manage") && (
          <MessagesCard
            scope={{ tenancyId: t.id }}
            start={t.status === "draft" || t.status === "active" ? { kind: "tenancy", tenancyId: t.id } : undefined}
          />
        )}
        {can("issues.view") && (
          <IssuesCard
            scope={{ tenancyId: t.id }}
            action={can("issues.manage") && t.status === "active" ? { label: "Record an issue", to: `/issues/new?property=${t.property_id}&tenancy=${t.id}` } : undefined}
          />
        )}
        {can("inspections.view") && <TenancyInspectionsCard tenancyId={t.id} propertyId={t.property_id} active={t.status === "active"} />}
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyRentCard tenancyId={t.id} />}
        {can("rent.view") && (t.status === "active" || t.status === "ended") && <TenancyDepositCard tenancyId={t.id} />}
        {showsRenewalCard(t) && <RenewalCard tenancy={t} />}
        {can("move_out.view") && (t.status === "active" || t.status === "ended") && <MoveOutCard tenancy={t} />}
        {t.can_archive && !t.archived_at && <ArchiveCard tenancyId={t.id} />}
        <TimelineCard tenancyId={t.id} />
      </div>
      {t.agreement_status && can("agreements.view") && <AgreementCard tenancyId={t.id} />}
      {t.can_manage && t.status === "draft" && <DraftManagement key={`${t.id}-draft`} tenancy={t} />}
      {t.can_manage && t.status === "active" && <ActiveManagement key={`${t.id}-active`} tenancy={t} />}
    </div>
  );
}
