import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { ROLE_LABELS } from "@/layout/nav";
import { Button, Dialog, FormError, TextField, useToast } from "@/ui";

const ROLES = ["agency_staff", "agency_admin", "landlord", "tenant"] as const;
type Role = (typeof ROLES)[number];
const field = "h-11 w-full rounded-xl border border-line px-3 text-sm";

export function InviteDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("tenant");
  const [noName, setNoName] = useState(false);

  const invite = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/members/invite", { body: { full_name: fullName.trim(), email: email.trim(), role, send_invite: true } })),
    onSuccess: async (member) => {
      await queryClient.invalidateQueries({ queryKey: ["members"] });
      toast.show(`Invitation sent to ${member.email}`);
      setFullName("");
      setEmail("");
      invite.reset();
      onClose();
    },
  });

  const server = fieldErrors(invite.error);
  // The hint stays only while the name is still empty (O1).
  const nameError = noName && !fullName.trim() ? "Enter their full name" : server.full_name;
  const emailError = server.email?.replace(/^value is not a valid email address: /, "Enter a valid email address. ");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    invite.reset();
    setNoName(!fullName.trim());
    if (fullName.trim()) invite.mutate();
  };

  const close = () => {
    setNoName(false);
    invite.reset();
    onClose();
  };

  return (
    <Dialog open={open} title="Invite someone" onClose={close}>
      <form onSubmit={submit} className="space-y-3">
        <TextField label="Full name" name="full_name" value={fullName} onChange={setFullName} error={nameError} maxLength={200} required />
        <TextField label="Email" name="email" type="email" value={email} onChange={setEmail} error={emailError} required />
        <label className="block text-sm font-semibold text-navy">
          Role
          <select className={`${field} mt-1 bg-white`} value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
          </select>
        </label>
        <FormError error={server.full_name || server.email ? null : invite.error} fallback="Could not send the invitation" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={invite.isPending}>Send invitation</Button>
        </div>
      </form>
    </Dialog>
  );
}
