import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { Button, Dialog, FormError, useToast } from "@/ui";
import { EMPTY_LANDLORD, LandlordPicker, landlordBody, validateLandlord, type LandlordChoice } from "./LandlordPicker";

type PropertyOut = components["schemas"]["PropertyOut"];

export function AddLandlordDialog({ open, property, onClose }: { open: boolean; property: PropertyOut; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [choice, setChoice] = useState<LandlordChoice>(EMPTY_LANDLORD);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});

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
      toast.show("Landlord added");
      close();
    },
  });

  function close() {
    setChoice(EMPTY_LANDLORD);
    setClientErrors({});
    add.reset();
    onClose();
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateLandlord(choice, "");
    setClientErrors(found);
    if (Object.keys(found).length === 0) add.mutate();
  };

  return (
    <Dialog open={open} title="Add a landlord" onClose={close}>
      <form noValidate onSubmit={submit} className="space-y-3">
        <LandlordPicker
          value={choice}
          onChange={setChoice}
          errors={{ ...fieldErrors(add.error), ...clientErrors }}
          prefix=""
          excludeUserIds={property.landlords.map((l) => l.user_id)}
        />
        <FormError error={add.error} fallback="Could not add the landlord" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
          <Button type="submit" loading={add.isPending}>Add landlord</Button>
        </div>
      </form>
    </Dialog>
  );
}
