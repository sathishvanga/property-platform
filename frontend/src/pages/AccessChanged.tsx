import { useEffect, useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Card, EmptyState, ListRow, useToast } from "@/ui";

export function AccessChanged() {
  const { me, refresh } = useAuth();
  const toast = useToast();
  const switchTo = useMutation({
    mutationFn: async (membershipId: string) =>
      unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } })),
    onSuccess: () => refresh(),
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });
  const navigate = useNavigate();
  const openApplications = useMutation({
    mutationFn: async (membershipId: string) =>
      unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } })),
    onSuccess: async () => {
      navigate("/my-applications");
      await refresh();
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not open your applications", "error"),
  });
  const applicant = (me?.memberships ?? []).find((m) => m.role === "applicant");
  const logout = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/logout")),
    onSuccess: (data) => externalRedirect.go(data.logout_url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const memberships = me?.memberships ?? [];
  const logoutButton = (
    <Button variant="secondary" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
      Log out
    </Button>
  );
  return (
    <div className="mx-auto max-w-md space-y-4 p-6">
      <h1 ref={heading} tabIndex={-1} className="text-2xl font-bold text-navy outline-none">Your access has changed</h1>
      {memberships.length > 0 ? (
        <>
          <p className="text-sm text-body">The role you were using is no longer available. Choose where to continue.</p>
          {applicant && (
            <Button className="w-full" loading={openApplications.isPending} onClick={() => openApplications.mutate(applicant.id)}>
              My applications
            </Button>
          )}
          <Card title="Choose a role">
            {memberships.map((m) => (
              <ListRow
                key={m.id}
                title={`${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`}
                onClick={() => switchTo.mutate(m.id)}
              />
            ))}
          </Card>
          {logoutButton}
        </>
      ) : (
        <EmptyState
          title="No access to any agency"
          text="You don't have access to any agency yet. If an agency sent you a link to apply for a property, open that link again to continue. If you think this is a mistake, contact your agency."
          action={logoutButton}
        />
      )}
    </div>
  );
}
