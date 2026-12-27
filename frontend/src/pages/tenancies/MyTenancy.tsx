import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, formatMoney } from "@/lib/format";
import { JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, label } from "@/lib/labels";
import { Badge, Button, Card, EmptyState, KeyValue, LoadError, PageHeader, SelectField, Spinner, useSections } from "@/ui";
import { YourAgreement } from "../agreements/YourAgreement";
import { Forbidden } from "../Forbidden";
import { MyTenancyInspectionsCard } from "../inspections/InspectionCards";
import { IssuesCard } from "../issues/IssuesCard";
import { MessagesCard } from "../messages/MessagesCard";
import { TenancyDepositCard } from "../rent/DepositCard";
import { TenancyRentCard } from "../rent/RentCards";
import { MoveOutCard } from "../move-out/MoveOutCard";
import { TimelineCard } from "../activity/ActivityCards";
import { endRows, termText, useMyTenancies, useTenancyQuery } from "./queries";

export function MyTenancy() {
  const { can, role } = useAuth();
  if (role !== "tenant" || !can("tenancies.view")) return <Forbidden />;
  return <MyTenancyBody />;
}

function MyTenancyBody() {
  const { can } = useAuth();
  const selfManaged = useSelfManaged();
  const [selected, setSelected] = useState("");
  const list = useMyTenancies();
  const items = list.data ?? [];
  const [params] = useSearchParams();
  // An activity link names the tenancy (`?tenancy=`); one the tenant is not on is ignored.
  const asked = params.get("tenancy");
  const fromLink = items.find((i) => i.id === asked)?.id;
  const tenancyId = selected || fromLink || items[0]?.id || "";
  const detail = useTenancyQuery(tenancyId, items.length > 0);
  const { section, tabs } = useSections("Tenancy sections", [
    { key: "overview", label: "Overview" },
    ...(can("rent.view") ? [{ key: "money", label: "Rent and deposit" }] : []),
    ...(can("issues.view") || can("inspections.view") ? [{ key: "repairs", label: "Repairs and visits" }] : []),
    ...(can("move_out.view") ? [{ key: "move-out", label: "Moving out" }] : []),
    { key: "activity", label: "Messages and activity" },
  ]);

  if (list.isPending) return <Spinner />;
  if (list.isError) return <EmptyState title="Couldn't load your tenancy" text={errorText(list.error, "Please try again.")} action={<Button onClick={() => void list.refetch()}>Retry</Button>} />;
  if (items.length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="My tenancy" />
        <EmptyState title="You don't have a current tenancy" text="When your landlord or agency starts your tenancy, its details appear here." />
      </div>
    );
  }
  const t = detail.data;
  return (
    <div className="space-y-4">
      <PageHeader title="My tenancy" subtitle={t ? termText(t, formatDate) : undefined}>
        {t && tabs}
      </PageHeader>
      {items.length > 1 && (
        <SelectField
          label="Tenancy"
          name="tenancy"
          value={tenancyId}
          onChange={setSelected}
          options={items.map((i) => ({ value: i.id, label: i.status === "ended" ? `${i.property_address} (ended)` : i.property_address }))}
        />
      )}
      {detail.isPending ? (
        <Spinner />
      ) : detail.isError ? (
        <LoadError error={detail.error} thing="tenancy" onRetry={() => void detail.refetch()} />
      ) : t ? (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {section === "overview" && (
          <>
          <Card title="Tenancy details">
            <KeyValue
              rows={[
                { label: "Start", value: formatDate(t.start_date) },
                ...endRows(t, formatDate),
                ...(t.ended_on ? [{ label: t.status === "ended" ? "Ended on" : "Ends on", value: formatDate(t.ended_on) }] : []),
                { label: t.rent_frequency === "weekly" ? "Weekly rent" : "Monthly rent", value: formatMoney(t.rent_pence) },
                { label: "Jurisdiction", value: label(JURISDICTION_LABELS, t.jurisdiction) },
                { label: "Notice period", value: `${t.notice_period_days} days` },
              ]}
            />
          </Card>
          {t.agreement_status ? (
            <YourAgreement tenancyId={t.id} />
          ) : (
            <Card title="Your agreement">
              <p className="text-sm text-body">This tenancy started before agreements were kept here. Ask your landlord or agency for a copy.</p>
            </Card>
          )}
          <Card title="Property information">
            <KeyValue
              rows={[
                { label: "Address", value: t.property_address },
                { label: "Type", value: label(PROPERTY_TYPE_LABELS, t.property_type) },
              ]}
            />
          </Card>
          <Card title="Landlord details">
            <KeyValue
              rows={[
                { label: "Landlord", value: t.landlord_names.join(", ") || "-" },
                { label: "Contact", value: "Through your landlord or agency" },
              ]}
            />
          </Card>
          <Card title="Managed by">
            <KeyValue rows={[{ label: "Name", value: t.agency_name }]} />
          </Card>
          {t.tenants.length > 1 && (
            <Card title="Tenants">
              <ul className="divide-y divide-surface">
                {t.tenants.map((x) => (
                  <li key={x.id} className="flex items-center gap-2 py-2.5 text-sm font-semibold text-navy">
                    <span className="flex-1">{x.full_name}</span>
                    {x.is_lead && <Badge tone="blue">Lead</Badge>}
                  </li>
                ))}
              </ul>
            </Card>
          )}
          </>
          )}
          {section === "money" && (
            <>
              <TenancyRentCard tenancyId={t.id} />
              <TenancyDepositCard tenancyId={t.id} />
            </>
          )}
          {section === "repairs" && (
            <>
          {can("issues.view") && (
            <IssuesCard
              scope={{ tenancyId: t.id }}
              showPriority={false}
              action={can("issues.report") && t.status === "active" ? { label: "Report an issue", to: `/issues/new?tenancy=${t.id}` } : undefined}
            />
          )}
          {can("inspections.view") && <MyTenancyInspectionsCard tenancyId={t.id} />}
            </>
          )}
          {section === "move-out" && <MoveOutCard tenancy={t} empty />}
          {section === "activity" && (
            <>
          {can("messages.use") && (
            <MessagesCard
              scope={{ tenancyId: t.id }}
              start={t.status === "active" ? { kind: "tenancy", tenancyId: t.id } : undefined}
              startLabel={selfManaged ? "Message the owner" : "Message the agent"}
            />
          )}
          <TimelineCard tenancyId={t.id} />
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}
