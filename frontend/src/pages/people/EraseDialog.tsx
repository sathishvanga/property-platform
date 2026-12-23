import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { unwrap } from "@/api/errors";
import { useWorkspaceWords } from "@/auth/workspace";
import { focusPageHeading } from "@/pages/properties/focus";
import { Button, Dialog, FormError, TextField, useToast } from "@/ui";
import { useReloadPeople } from "./queries";

type PersonOut = components["schemas"]["PersonOut"];

export function EraseDialog({ person, onClose }: { person: PersonOut; onClose: () => void }) {
  const words = useWorkspaceWords();
  const reload = useReloadPeople();
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const inFlight = useRef(false);
  const byEmail = person.erase_confirm_with === "email";
  const expected = byEmail ? (person.email ?? "") : person.full_name;
  const matches = expected !== "" && (byEmail ? typed.trim().toLowerCase() === expected.trim().toLowerCase() : typed.trim() === expected);
  const erase = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/people/{user_id}/erase", {
          params: { path: { user_id: person.user_id } },
          body: { confirm_name: typed.trim() },
        }),
      ),
    onSuccess: async () => {
      // The person's page, and the People lists, which would go on showing the erased name.
      await reload();
      toast.show("Personal data erased");
      onClose();
      focusPageHeading();
    },
    onSettled: () => {
      inFlight.current = false;
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!matches || erase.isPending || inFlight.current) return;
    inFlight.current = true;
    erase.mutate();
  };
  return (
    <Dialog open form title={`Erase ${expected}'s personal data?`} onClose={onClose}>
      <form noValidate onSubmit={submit} className="space-y-3">
        <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-red-700">
          <p className="font-bold">This can't be undone.</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            <li>Their name, email address and phone number are removed.</li>
            <li>Personal details in their applications are removed.</li>
            <li>Their access to {words.here} ends and their sign-in account is disabled.</li>
            <li>Records stay, shown as "Erased person".</li>
          </ul>
        </div>
        <TextField
          label={byEmail ? `Type the email address "${expected}" to confirm` : `Type "${expected}" to confirm`}
          name="confirm_name"
          hint={byEmail ? "This person has no name on record, so confirm with their email address. Capital letters don't matter." : undefined}
          value={typed}
          onChange={setTyped}
          autoComplete="off"
          required
        />
        <FormError error={erase.error} fallback="Could not erase the personal data" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="destructive" disabled={!matches} loading={erase.isPending}>Erase personal data</Button>
        </div>
      </form>
    </Dialog>
  );
}
