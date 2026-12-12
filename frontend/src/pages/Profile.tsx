import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { externalRedirect } from "@/auth/externalRedirect";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Card, KeyValue, ListRow, useToast } from "@/ui";

export function Profile() {
  const { me, activeMembership, refresh, can } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();

  const switchTo = useMutation({
    mutationFn: async (membershipId: string) =>
      unwrap(await api.POST("/api/v1/auth/switch-membership", { body: { membership_id: membershipId } })),
    onSuccess: async (_d, membershipId) => {
      const role = me?.memberships.find((m) => m.id === membershipId)?.role ?? "";
      await refresh();
      toast.show(`Now viewing as ${ROLE_LABELS[role] ?? role}`);
      navigate("/home");
    },
    onError: (e) => toast.show(e instanceof ApiError ? e.message : "Could not switch role", "error"),
  });

  const logout = useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/logout")),
    onSuccess: (data) => externalRedirect.go(data.logout_url),
    onError: () => toast.show("Could not log out, please try again", "error"),
  });

  if (!me) return null;
  const others = me.memberships.filter((m) => m.id !== me.active_membership_id);

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-navy">Profile</h1>
      <Card>
        <KeyValue
          rows={[
            { label: "Name", value: me.user.full_name || "-" },
            { label: "Email", value: me.user.email },
            { label: "Role", value: ROLE_LABELS[activeMembership?.role ?? ""] ?? "-" },
            { label: "Organisation", value: activeMembership?.agency_name ?? "-" },
          ]}
        />
      </Card>
      {others.length > 0 && (
        <Card title="Switch role">
          {others.map((m) => (
            <ListRow
              key={m.id}
              title={`${ROLE_LABELS[m.role] ?? m.role} · ${m.agency_name}`}
              onClick={() => switchTo.mutate(m.id)}
            />
          ))}
        </Card>
      )}
      <Card title="Settings">
        {can("staff.view") && <ListRow title="Team" subtitle="Invite and manage people" onClick={() => navigate("/team")} />}
        <ListRow title="Two-factor sign-in" subtitle="Use an authenticator app when you sign in" onClick={() => navigate("/mfa-setup")} />
      </Card>
      <Button variant="secondary" className="w-full" loading={logout.isPending} onClick={() => logout.mutate()}>
        Log out
      </Button>
    </div>
  );
}
