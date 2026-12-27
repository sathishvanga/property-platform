import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { ROLE_LABELS, roleGroup } from "@/layout/nav";
import { RecentActivityCard } from "@/pages/activity/ActivityCards";
import { AdvertisingNotice } from "@/pages/agency/AdvertisingNotice";
import { GetStartedCard } from "@/pages/agency/GetStarted";
import { PendingInvites } from "@/pages/agency/PendingInvites";
import { TermsNotice } from "@/pages/agency/TermsNotice";
import { AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
import { OpenComplaintsCard, OpenIssuesCard, YourComplaintsCard, YourIssuesCard } from "@/pages/cases/HomeCards";
import { HomeInspectionsCard } from "@/pages/inspections/InspectionCards";
import { AskForName } from "@/pages/NameForm";
import { HomeTasks } from "@/pages/HomeTasks";
import { HomeRentCard } from "@/pages/rent/RentCards";
import { Button, PageHeader, useToast } from "@/ui";

function greeting(date = new Date()): string {
  const h = date.getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

function NewAccessNotice() {
  const { me, refresh } = useAuth();
  const toast = useToast();
  const dismiss = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/me/notices/dismiss")),
    onSuccess: () => refresh(),
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not dismiss the notice", "error"),
  });
  const added = me?.new_memberships ?? [];
  if (added.length === 0) return null;
  return (
    <section aria-label="New access" className="rounded-card border border-primary/30 bg-primary-soft p-4 [overflow-wrap:anywhere]">
      <h2 className="text-base font-semibold text-navy">{added.length > 1 ? "You've been added to new roles" : "You have a new role"}</h2>
      <ul className="mt-1 space-y-0.5 text-sm text-body">
        {added.map((m) => (
          <li key={m.id}>You've been added as {ROLE_LABELS[m.role] ?? m.role} at {m.agency_name}</li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Link to="/profile" className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-semibold text-white hover:bg-primary-dark">
          Your workspaces
        </Link>
        <Button variant="ghost" loading={dismiss.isPending} onClick={() => dismiss.mutate()}>
          Dismiss
        </Button>
      </div>
    </section>
  );
}

export function Home() {
  const { me, activeMembership, can, role } = useAuth();
  const firstName = me?.user.full_name.trim().split(" ")[0];
  return (
    <div className="space-y-4">
      <PageHeader title={firstName ? `${greeting()}, ${firstName}` : greeting()} subtitle={activeMembership?.agency_name} />
      {/* A returning person's invites wait for their own Accept (spec D51, D64), so they are offered here too. */}
      <AskForName />
      <PendingInvites />
      <NewAccessNotice />
      <TermsNotice />
      <AdvertisingNotice />
      <HomeTasks />
      <GetStartedCard />
      {can("agreements.manage") && <AgreementSummaryCard />}
      {/* Each card is there only when it has something to say: no rows of zeros. */}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        {can("rent.manage") && <HomeRentCard hideEmpty />}
        {(can("issues.manage") || (role === "landlord" && can("issues.view"))) && (
          <>
            <OpenIssuesCard />
            {can("complaints.view") && <OpenComplaintsCard />}
          </>
        )}
        {can("issues.report") && (
          <>
            <YourIssuesCard />
            {can("complaints.raise") && <YourComplaintsCard />}
          </>
        )}
        {can("inspections.view") && <HomeInspectionsCard />}
      </div>
      {["agency", "owner", "landlord"].includes(roleGroup(role)) && <RecentActivityCard />}
    </div>
  );
}
