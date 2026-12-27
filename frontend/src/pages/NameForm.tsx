import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSendOnce } from "@/lib/useSendOnce";
import { Button, Card, Dialog, FormError, TextField, useToast } from "@/ui";

const EMPTY = "Enter your full name";

function useSaveName(onDone?: () => void) {
  const { me, refresh } = useAuth();
  const toast = useToast();
  const sendOnce = useSendOnce();
  const [name, setName] = useState(me?.user.full_name ?? "");
  const [problem, setProblem] = useState<string | undefined>();
  const save = useMutation({
    mutationFn: async () => unwrap(await api.PATCH("/api/v1/auth/me", { body: { full_name: name.trim() } })),
    onSuccess: async () => {
      await refresh();
      toast.show("Name saved");
      onDone?.();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setProblem(name.trim() ? undefined : EMPTY);
    if (name.trim()) sendOnce(save);
  };
  const field = (
    <>
      <TextField label="Full name" name="full_name" value={name} onChange={setName} maxLength={120} error={problem ?? fieldErrors(save.error).full_name} required />
      <FormError error={save.error} fallback="Could not save your name" />
    </>
  );
  return { save, submit, field };
}

/** Someone who signed up by themselves was never asked for a name. Asked once, on every page
 * until it is given, because it is printed on reports and shown to the people they deal with. */
export function AskForName() {
  const { me } = useAuth();
  const { save, submit, field } = useSaveName();
  if (!me || me.user.full_name.trim()) return null;
  return (
    <Card title="What is your name?" className="mb-4">
      <form noValidate onSubmit={submit} className="max-w-md space-y-3">
        <p className="text-sm text-body">It is shown to the people you work with and on the reports you publish.</p>
        {field}
        <Button type="submit" loading={save.isPending}>Save name</Button>
      </form>
    </Card>
  );
}

export function NameDialog({ onClose }: { onClose: () => void }) {
  const { save, submit, field } = useSaveName(onClose);
  return (
    <Dialog open form title="Change your name" onClose={save.isPending ? () => {} : onClose}>
      <form noValidate onSubmit={submit} className="space-y-3">
        {field}
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={save.isPending} onClick={onClose}>Cancel</Button>
          <Button type="submit" loading={save.isPending}>Save name</Button>
        </div>
      </form>
    </Dialog>
  );
}
