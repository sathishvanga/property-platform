import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Dialog, FormError, useFocusFirstError, useToast } from "@/ui";
import { focusPageHeading } from "./focus";
import { EMPTY_INVITE, EMPTY_LANDLORD, LandlordPicker, landlordBody, validateLandlord, type LandlordChoice } from "./LandlordPicker";

type PropertyOut = components["schemas"]["PropertyOut"];

export function AddLandlordDialog({ open, property, onClose }: { open: boolean; property: PropertyOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // Clarification 1: in the owner's own workspace a co-owner is invited by email as a landlord of this property.
  const selfManaged = useSelfManaged();
  const empty = selfManaged ? EMPTY_INVITE : EMPTY_LANDLORD;
  const [choice, setChoice] = useState<LandlordChoice>(empty);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const formRef = useRef<HTMLFormElement>(null);
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const add = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/properties/{property_id}/landlords", {
          params: { path: { property_id: property.id } },
          body: landlordBody(choice),
        }),
      ),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["property", property.id] });
      toast.show(selfManaged ? "Co-owner invited" : "Landlord added");
      close();
      focusPageHeading();
    },
  });

  // Bump after the server error has rendered, so the invalid field exists when focus moves.
  useEffect(() => {
    if (add.error) setAttempt((a) => a + 1);
  }, [add.error]);

  function close() {
    setChoice(empty);
    setClientErrors({});
    add.reset();
    onClose();
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateLandlord(choice, "");
    setClientErrors(found);
    if (Object.keys(found).length === 0) add.mutate();
    else setAttempt((a) => a + 1);
  };

  return (
    <Dialog open={open} panel title={selfManaged ? "Invite a co-owner" : "Add a landlord"} onClose={close}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <LandlordPicker
          value={choice}
          onChange={setChoice}
          errors={{ ...fieldErrors(add.error), ...clientErrors }}
          prefix=""
          excludeUserIds={property.landlords.map((l) => l.user_id)}
          inviteOnly={selfManaged}
        />
        <FormError error={add.error} fallback="Could not add the landlord" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={add.isPending}>{selfManaged ? "Send invitation" : "Add landlord"}</Button>
        </div>
      </form>
    </Dialog>
  );
}
