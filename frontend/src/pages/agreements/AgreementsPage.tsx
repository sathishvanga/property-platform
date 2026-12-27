import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatDate } from "@/lib/format";
import { useCursorList } from "@/lib/useCursorList";
import { Badge, Card, EmptyState, FilterBar, PageHeader, RecordList, SelectField, Spinner } from "@/ui";
import { Forbidden } from "../Forbidden";
import { MessagesCard } from "../messages/MessagesCard";
import { agreementStatus } from "./labels";
import { YourAgreement } from "./YourAgreement";

type AgreementListItem = components["schemas"]["AgreementListItem"];
type Summary = components["schemas"]["AgreementSummaryOut"];

const SUMMARY: [keyof Summary, string][] = [
  ["awaiting_upload", "Awaiting upload"],
  ["awaiting_approval", "Awaiting landlord approval"],
  ["ready_to_release", "Ready to send"],
  ["awaiting_signature", "Awaiting tenant signature"],
  ["ready_for_review", "Signed copies to review"],
  ["under_review", "Under review"],
  ["awaiting_other_signature", "Awaiting other signatures"],
];

export function useAgreementSummary(enabled: boolean) {
  return useQuery({
    queryKey: ["agreements", "summary"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/agreements/summary")),
  });
}

/** Agency dashboard counts (spec section 10). */
export function AgreementSummaryCard() {
  const summary = useAgreementSummary(true);
  if (summary.isPending || summary.isError) return null;
  // Only what is in progress: a wall of zeros says nothing.
  const rows = SUMMARY.filter(([key]) => summary.data[key] > 0);
  if (rows.length === 0) return null;
  return (
    <Card title="Agreements">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {rows.map(([key, text]) => (
          <div key={key} className="rounded-xl bg-surface px-3 py-2">
            <dt className="text-xs text-body">{text}</dt>
            <dd className="text-lg font-bold text-navy">{summary.data[key]}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function rowLines(a: AgreementListItem): string[] {
  return [a.title ?? "No agreement uploaded yet", a.signing_deadline ? `Sign by ${formatDate(a.signing_deadline)}` : ""].filter(Boolean);
}

function StaffList() {
  const { can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useCursorList<AgreementListItem>(["agreements", { status }], async (cursor) =>
    unwrap(
      await api.GET("/api/v1/agreements", {
        params: { query: { cursor: cursor ?? undefined, limit: 25, status: (status || undefined) as AgreementListItem["status"] | undefined, include_closed: status === "completed" || status === "cancelled" } },
      }),
    ),
  );
  const options = [{ value: "", label: "All in progress" }, ...SUMMARY_STATUSES.map(([value, text]) => ({ value, label: text }))];
  return (
    <div className="space-y-4">
      <PageHeader title="Agreements">
        <FilterBar active={status ? 1 : 0}>
          <SelectField label="Show" name="status" value={status} onChange={setStatus} options={options} />
        </FilterBar>
      </PageHeader>
      {can("agreements.manage") && <AgreementSummaryCard />}
      <RecordList
        list={list}
        things="the agreements"
        head={["Home", "Agreement", "Status"]}
        row={(a) => {
          const [text, tone] = agreementStatus(a.status, "staff", a.waiting_for_landlord, a.file_rejected, a.ready_to_release);
          return {
            to: `/tenancies/${a.tenancy_id}?section=documents`,
            title: a.property_address,
            cells: [rowLines(a).join(" · ")],
            badge: (
              <span className="flex flex-wrap gap-1">
                <Badge tone={tone}>{text}</Badge>
                {a.action_needed && <Badge tone="red">Action needed</Badge>}
              </span>
            ),
          };
        }}
        empty={<EmptyState title="No agreements here" text="Each draft tenancy gets an agreement. Open a draft tenancy to upload one." />}
      />
    </div>
  );
}

const SUMMARY_STATUSES: [string, string][] = [
  ["awaiting_agency_upload", "Awaiting agency upload"],
  ["agency_draft_uploaded", "Agency draft uploaded"],
  ["awaiting_tenant_signature", "Awaiting tenant signature"],
  ["signed_document_received", "Signed document received"],
  ["under_agency_review", "Under agency review"],
  ["correction_requested", "Correction requested"],
  ["awaiting_other_signature", "Awaiting other signature"],
  ["completed", "Completed"],
  ["cancelled", "Cancelled"],
];

/** Tenants and applicants: one "Your agreement" section per agreement they sign. Applicants on a draft
 * tenancy have no My tenancy page, so its conversations are listed here, with no start button
 * (spec 7a section 8, owner decision 2). */
function TenantAgreements({ applicant }: { applicant: boolean }) {
  const { can } = useAuth();
  const list = useQuery({
    queryKey: ["agreements", { mine: true }],
    queryFn: async () => unwrap(await api.GET("/api/v1/agreements", { params: { query: { include_closed: true, limit: 25 } } })).items,
  });
  return (
    <div className="space-y-4">
      <PageHeader title="Your agreement" />
      {list.isPending ? (
        <Spinner />
      ) : list.isError ? (
        <EmptyState title="Couldn't load your agreement" text={errorText(list.error, "Please try again.")} />
      ) : list.data.length === 0 ? (
        <EmptyState title="No agreement yet" text="When the agent or landlord sends you a tenancy agreement to sign, it appears here." />
      ) : (
        list.data.map((a) => (
          <div key={a.id} className="space-y-4">
            <YourAgreement tenancyId={a.tenancy_id} title={a.property_address} />
            {applicant && can("messages.use") && <MessagesCard scope={{ tenancyId: a.tenancy_id }} />}
          </div>
        ))
      )}
    </div>
  );
}

export function AgreementsPage() {
  const { can, role } = useAuth();
  if (!can("agreements.view")) return <Forbidden />;
  const group = roleGroup(role);
  return group === "tenant" || group === "applicant" ? <TenantAgreements applicant={group === "applicant"} /> : <StaffList />;
}
