import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { publicPage } from "@/auth/workspace";
import { useAuth } from "@/auth/AuthProvider";
import { roleGroup } from "@/layout/nav";
import { formatMoney } from "@/lib/format";
import { EMPLOYMENT_STATUS_LABELS, PERSON_KIND_LABELS, label } from "@/lib/labels";
import { Button, Card, KeyValue, LoadError, PageHeader, Spinner, StatusBadge, Steps } from "@/ui";
import { ApplicationSummary } from "./applications/ApplicationDetail";
import { applicantSteps } from "./applications/steps";
import { Forbidden } from "./Forbidden";
import { WithdrawDialog } from "./WithdrawDialog";

/** The applicant's own application: where it is, what they sent, and the way back to the home. */
export function MyApplication() {
  const { applicationId = "" } = useParams();
  const { can, role } = useAuth();
  if (roleGroup(role) !== "applicant") return <Navigate to={roleGroup(role) === "tenant" ? "/home" : `/applications/${applicationId}`} replace />;
  if (!can("applications.view")) return <Forbidden />;
  return <Body applicationId={applicationId} />;
}

function Body({ applicationId }: { applicationId: string }) {
  const { me, activeMembership } = useAuth();
  const [withdrawing, setWithdrawing] = useState(false);
  const query = useQuery({
    queryKey: ["application", applicationId],
    queryFn: async () => unwrap(await api.GET("/api/v1/applications/{application_id}", { params: { path: { application_id: applicationId } } })),
  });
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="application" onRetry={() => void query.refetch()} />;
  const a = query.data;
  return (
    <div className="space-y-4">
      <PageHeader
        back="/my-applications"
        title={a.headline}
        subtitle={a.property_address}
        badge={<StatusBadge status={a.status} audience="applicant" />}
        actions={a.can_withdraw ? <Button variant="destructive" onClick={() => setWithdrawing(true)}>Withdraw</Button> : undefined}
      />
      <Card><Steps label="Progress" steps={applicantSteps(a, activeMembership?.agency_name ?? "The agent")} /></Card>
      {a.status === "approved" && (
        <Link to="/agreements" className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark">See your agreement</Link>
      )}
      <div className="grid items-start gap-4 md:grid-cols-2">
        <ApplicationSummary application={a} />
        <Card title="People">
          {a.people.map((p) => (
            <div key={p.id} className="border-t border-surface py-2 first:border-0 first:pt-0">
              <h3 className="text-sm font-semibold text-navy">{p.full_name}</h3>
              <KeyValue
                rows={[
                  { label: "Applying as", value: label(PERSON_KIND_LABELS, p.kind) },
                  ...(p.employment_status ? [{ label: "Employment", value: label(EMPLOYMENT_STATUS_LABELS, p.employment_status) }] : []),
                  ...(p.annual_income_pence != null ? [{ label: "Annual income", value: `${formatMoney(p.annual_income_pence)} a year` }] : []),
                ]}
              />
            </div>
          ))}
        </Card>
      </div>
      {a.listing_slug && (
        <a className="inline-flex min-h-11 items-center text-sm font-semibold text-primary" href={publicPage(me, `/property/${a.listing_slug}`)}>See the home again</a>
      )}
      {withdrawing && <WithdrawDialog applicationId={a.id} onClose={() => setWithdrawing(false)} />}
    </div>
  );
}
