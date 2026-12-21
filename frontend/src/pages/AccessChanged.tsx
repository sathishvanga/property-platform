import { useEffect, useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { membershipTitle } from "@/auth/workspace";
import { Button, Card, EmptyState, ListRow, useToast } from "@/ui";

export function AccessChanged() {
  const { me, switchMembership, logout: signOut } = useAuth();
  const toast = useToast();
  const switchTo = useMutation({
    mutationFn: switchMembership,
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });
  const navigate = useNavigate();
  const openApplications = useMutation({
    mutationFn: switchMembership,
    onSuccess: () => navigate("/my-applications"),
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not open your applications", "error"),
  });
  const openViewings = useMutation({
    mutationFn: switchMembership,
    onSuccess: () => navigate("/my-viewings"),
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not open your viewings", "error"),
  });
  const applicant = (me?.memberships ?? []).find((m) => m.role === "applicant");
  const logout = useMutation({
    mutationFn: signOut,
    onSuccess: (logoutUrl) => externalRedirect.go(logoutUrl),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const memberships = me?.memberships ?? [];
  // Someone who has just applied or asked for a viewing has a role but never had one to lose.
  const changed = memberships.length > 0 && me?.role_lost;
  const logoutButton = (
    <Button variant="secondary" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
      Log out
    </Button>
  );
  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      {/* With no memberships this is also where brand-new users land, so it welcomes rather than warns. */}
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">
        {changed ? "Your access has changed" : "Welcome to Property Platform"}
      </h1>
      {memberships.length > 0 ? (
        <>
          <p className="text-sm text-body">{changed ? "The role you were using is no longer available. " : ""}Choose where to continue.</p>
          {applicant && (
            <Button className="w-full" loading={openApplications.isPending} onClick={() => openApplications.mutate(applicant.id)}>
              My applications
            </Button>
          )}
          {applicant && (
            <Button variant="secondary" className="w-full" loading={openViewings.isPending} onClick={() => openViewings.mutate(applicant.id)}>
              My viewings
            </Button>
          )}
          <Card title="Choose a role">
            {memberships.map((m) => (
              <ListRow
                key={m.id}
                title={membershipTitle(m)}
                onClick={() => switchTo.mutate(m.id)}
              />
            ))}
          </Card>
          {logoutButton}
        </>
      ) : (
        <EmptyState
          title="You don't have access to any properties yet"
          text="If you were sent a link to apply for a property, open that link again to continue. If you are a landlord, you can manage your own properties here. If you had access before, it may have been removed."
          action={
            <div className="flex w-full flex-col gap-2">
              <Button className="w-full" onClick={() => navigate("/start-workspace")}>
                Manage my own properties
              </Button>
              {logoutButton}
            </div>
          }
        />
      )}
    </div>
  );
}
