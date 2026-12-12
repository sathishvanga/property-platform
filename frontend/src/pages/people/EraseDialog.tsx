import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { Button, Dialog, FormError, TextField, useToast } from "@/ui";

type PersonOut = components["schemas"]["PersonOut"];

export function EraseDialog({ person, onClose }: { person: PersonOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const matches = typed.trim() === person.full_name;
  const erase = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/people/{user_id}/erase", {
          params: { path: { user_id: person.user_id } },
          body: { confirm_name: typed.trim() },
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["person", person.user_id] });
      toast.show("Personal data erased");
      onClose();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (matches) erase.mutate();
  };
  return (
    <Dialog open title={`Erase ${person.full_name}'s personal data?`} onClose={onClose}>
      <form noValidate onSubmit={submit} className="space-y-3">
        <TextField
          label={`Type "${person.full_name}" to confirm`}
          name="confirm_name"
          value={typed}
          onChange={setTyped}
          autoComplete="off"
          hint="This can't be undone."
          required
        />
        <ul className="list-disc space-y-1 pl-5">
          <li>Their name, email address and phone number are removed.</li>
          <li>Personal details in their applications are removed.</li>
          <li>Their access to this agency ends and their sign-in account is disabled.</li>
          <li>Records stay, shown as "Erased person".</li>
        </ul>
        <FormError error={erase.error} fallback="Could not erase the personal data" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="destructive" disabled={!matches} loading={erase.isPending}>Erase personal data</Button>
        </div>
      </form>
    </Dialog>
  );
}
