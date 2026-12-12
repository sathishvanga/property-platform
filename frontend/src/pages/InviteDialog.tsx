import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { ApiError, unwrap } from "@/api/errors";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Dialog, useToast } from "@/ui";

const ROLES = ["agency_staff", "agency_admin", "landlord", "tenant"] as const;
type Role = (typeof ROLES)[number];
const field = "h-11 w-full rounded-xl border border-line px-3 text-sm";

export function InviteDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("tenant");

  const invite = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/members/invite", { body: { full_name: fullName.trim(), email: email.trim(), role } })),
    onSuccess: async (member) => {
      await queryClient.invalidateQueries({ queryKey: ["members"] });
      toast.show(`Invitation sent to ${member.email}`);
      setFullName("");
      setEmail("");
      invite.reset();
      onClose();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    invite.mutate();
  };

  const close = () => {
    invite.reset();
    onClose();
  };

  return (
    <Dialog open={open} title="Invite someone" onClose={close}>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm font-semibold text-navy">
          Full name
          <input className={`${field} mt-1`} value={fullName} onChange={(e) => setFullName(e.target.value)} required maxLength={200} />
        </label>
        <label className="block text-sm font-semibold text-navy">
          Email
          <input className={`${field} mt-1`} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label className="block text-sm font-semibold text-navy">
          Role
          <select className={`${field} mt-1 bg-white`} value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
          </select>
        </label>
        {invite.error && (
          <p role="alert" className="text-sm text-red-700">
            {invite.error instanceof ApiError ? invite.error.message : "Could not send the invitation"}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={invite.isPending}>Send invitation</Button>
        </div>
      </form>
    </Dialog>
  );
}
