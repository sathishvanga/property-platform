import { useMutation } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { ROLE_LABELS, roleGroup } from "@/layout/nav";
import { RecentActivityCard } from "@/pages/activity/ActivityCards";
import { AdvertisingNotice } from "@/pages/agency/AdvertisingNotice";
import { GetStartedCard } from "@/pages/agency/GetStarted";
import { PendingInvites } from "@/pages/agency/PendingInvites";
import { TermsNotice } from "@/pages/agency/TermsNotice";
import { ActionNeededCard, AgreementSummaryCard } from "@/pages/agreements/AgreementsPage";
import { OpenComplaintsCard, OpenIssuesCard, YourComplaintsCard, YourIssuesCard } from "@/pages/cases/HomeCards";
import { HomeInspectionsCard } from "@/pages/inspections/InspectionCards";
import { HomeRentCard } from "@/pages/rent/RentCards";
import { Button, Card, useToast } from "@/ui";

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
  const selfManaged = useSelfManaged();
  const firstName = me?.user.full_name.split(" ")[0] || "there";
  return (
    <div className="space-y-4">
      <div className="[overflow-wrap:anywhere]">
        <h1 className="text-2xl font-bold text-navy">{greeting()}, {firstName}</h1>
        <p className="text-sm text-body">{activeMembership?.agency_name}</p>
      </div>
      {/* A returning person's invites wait for their own Accept (spec D51, D64), so they are offered here too. */}
      <PendingInvites />
      <NewAccessNotice />
      <TermsNotice />
      <AdvertisingNotice />
      <GetStartedCard />
      <ActionNeededCard />
      {can("agreements.manage") && <AgreementSummaryCard />}
      {(can("issues.manage") || (role === "landlord" && can("issues.view"))) && (
        <div className="grid gap-4 md:grid-cols-2">
          <OpenIssuesCard />
          {can("complaints.view") && <OpenComplaintsCard />}
        </div>
      )}
      {can("issues.report") && (
        <div className="grid gap-4 md:grid-cols-2">
          <YourIssuesCard />
          {can("complaints.raise") && <YourComplaintsCard />}
        </div>
      )}
      {can("rent.manage") && <HomeRentCard />}
      {can("inspections.view") && <HomeInspectionsCard />}
      {["agency", "owner", "landlord"].includes(roleGroup(role)) && <RecentActivityCard />}
      <Card title="What you can do now">
        <p className="text-sm text-body">
          {activeMembership?.role === "tenant"
            ? `See your tenancy and rent, report issues, raise complaints and message your ${selfManaged ? "landlord" : "agent"} from the menu.`
            : selfManaged && activeMembership?.role === "owner_landlord"
            ? "Add your properties, publish listings, choose tenants and run tenancies from the menu."
            : selfManaged
              ? "See the properties you co-own, and manage your profile and sign-in security."
              : "Manage your profile and sign-in security. Agency admins invite the team and landlords under People."}
        </p>
      </Card>
    </div>
  );
}
