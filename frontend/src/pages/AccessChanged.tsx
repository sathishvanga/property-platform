import { useEffect, useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { membershipTitle } from "@/auth/workspace";
import { PendingInvites } from "@/pages/agency/PendingInvites";
import { Button, Card, EmptyState, ListRow, Spinner, useToast } from "@/ui";

export function AccessChanged() {
  const { me, switchMembership, logout: signOut } = useAuth();
  const toast = useToast();
  const switchTo = useMutation({
    mutationFn: switchMembership,
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const openAs = useMutation({
    mutationFn: switchMembership,
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not open that page", "error"),
  });
  // The path changes before the switch: at "/" the new role would otherwise redirect to its home.
  const open = (id: string, path: string) => {
    navigate(path);
    openAs.mutate(id);
  };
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
  // Nothing to choose: one role, or an address that belongs to the applicant's own pages.
  const own = /^\/my-(applications|viewings)/.test(pathname) ? applicant : undefined;
  const only = changed || (me?.pending_invites?.length ?? 0) > 0 ? undefined : (own ?? (memberships.length === 1 ? memberships[0] : undefined));
  const onlyId = only?.id;
  const tried = useRef(false);
  const { mutate: openOnly } = switchTo;
  useEffect(() => {
    if (!onlyId || tried.current) return;
    tried.current = true;
    openOnly(onlyId);
  }, [onlyId, openOnly]);
  if (onlyId && !switchTo.isError) return <Spinner />;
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
      <PendingInvites />
      {memberships.length > 0 ? (
        <>
          <p className="text-sm text-body">{changed ? "The role you were using is no longer available. " : ""}Choose where to continue.</p>
          {applicant && (
            <Button className="w-full" loading={openAs.isPending} onClick={() => open(applicant.id, "/my-applications")}>
              My applications
            </Button>
          )}
          {applicant && (
            <Button variant="secondary" className="w-full" loading={openAs.isPending} onClick={() => open(applicant.id, "/my-viewings")}>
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
        <>
          <EmptyState
            title="You don't have access to any properties yet"
            text="If a letting agent or landlord invited you, use the email address they invited. You can also start your own workspace."
            action={
              <div className="mt-2 flex w-full flex-col gap-2">
                <Button className="w-full" onClick={() => navigate("/start-agency")}>
                  Set up a letting agency
                </Button>
                <Button variant="secondary" className="w-full" onClick={() => navigate("/start-workspace")}>
                  Manage my own properties
                </Button>
              </div>
            }
          />
          <p className="text-center text-xs text-body [overflow-wrap:anywhere]">Signed in as {me?.user.email}</p>
          {logoutButton}
        </>
      )}
    </div>
  );
}
