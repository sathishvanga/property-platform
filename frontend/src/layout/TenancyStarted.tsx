import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { errorText } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { Button, Notice, useToast } from "@/ui";

/** Someone who applied and is now a tenant of the same agency stays in the applicant view until
 * they change it. This says so on every page of that view, with one button to the tenancy. */
export function TenancyStarted() {
  const { me, role, activeMembership, switchMembership } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const tenancy =
    role === "applicant"
      ? me?.memberships.find((m) => m.role === "tenant" && m.agency_id === activeMembership?.agency_id)
      : undefined;
  const open = useMutation({
    mutationFn: async (id: string) => switchMembership(id),
    onSuccess: () => navigate("/home"),
    onError: (e) => toast.show(errorText(e, "Could not open your tenancy. Please try again."), "error"),
  });
  if (!tenancy) return null;
  return (
    <div className="mb-4">
      <Notice tone="info" icon="home" label="Your tenancy">
        <p className="font-semibold text-navy">Your tenancy is ready</p>
        <p>See your rent, report repairs and send messages in your tenant pages.</p>
        <Button className="mt-2" loading={open.isPending} onClick={() => open.mutate(tenancy.id)}>Open my tenancy</Button>
      </Notice>
    </div>
  );
}
