import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { MAX_RENT_PENCE, penceToPounds, poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, CheckboxField, DateField, FormError, LeaveGuard, SelectField, TextArea, TextField, useFocusFirstError, useToast } from "@/ui";

type ListingOut = components["schemas"]["ListingOut"];
type ListingIn = components["schemas"]["ListingIn"];

type Values = {
  headline: string;
  description: string;
  area_label: string;
  rent: string;
  rent_frequency: string;
  deposit: string;
  available_from: string;
  accepting_applications: boolean;
};

export function validateListing(v: Values): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.headline.trim()) errors.headline = "Enter a headline";
  if (!v.description.trim()) errors.description = "Enter a description";
  if (!v.area_label.trim()) errors.area_label = "Enter the area, for example Canary Wharf";
  const pence = poundsToPence(v.rent);
  if (pence === null || pence <= 0 || pence > MAX_RENT_PENCE) errors.rent_pence = "Enter the rent in pounds, like 1450";
  if (v.deposit.trim()) {
    const deposit = poundsToPence(v.deposit);
    if (deposit === null || deposit > MAX_RENT_PENCE) errors.deposit_pence = "Enter the deposit in pounds, like 1500, or leave it empty";
  }
  if (!v.available_from) errors.available_from = "Choose the date the property is available from";
  return errors;
}

function initial(listing: ListingOut | null): Values {
  return listing
    ? {
        headline: listing.headline,
        description: listing.description,
        area_label: listing.area_label,
        rent: penceToPounds(listing.rent_pence),
        rent_frequency: listing.rent_frequency,
        deposit: listing.deposit_pence == null ? "" : penceToPounds(listing.deposit_pence),
        available_from: listing.available_from,
        accepting_applications: listing.accepting_applications,
      }
    : { headline: "", description: "", area_label: "", rent: "", rent_frequency: "monthly", deposit: "", available_from: "", accepting_applications: true };
}

export function ListingForm({ propertyId, listing }: { propertyId: string; listing: ListingOut | null }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState<Values>(() => initial(listing));
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const set = <K extends keyof Values>(key: K) => (v: Values[K]) => setValues((prev) => ({ ...prev, [key]: v }));

  const save = useMutation({
    mutationFn: async () => {
      const body: ListingIn = {
        headline: values.headline.trim(),
        description: values.description.trim(),
        area_label: values.area_label.trim(),
        rent_pence: poundsToPence(values.rent) ?? 0,
        rent_frequency: values.rent_frequency as ListingIn["rent_frequency"],
        deposit_pence: values.deposit.trim() ? poundsToPence(values.deposit) : null,
        available_from: values.available_from,
        accepting_applications: values.accepting_applications,
      };
      if (listing) {
        return unwrap(await api.PATCH("/api/v1/listings/{listing_id}", { params: { path: { listing_id: listing.id } }, body }));
      }
      return unwrap(await api.POST("/api/v1/properties/{property_id}/listing", { params: { path: { property_id: propertyId } }, body }));
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["listings"] });
      toast.show(listing ? "Listing saved" : "Draft listing created");
    },
    onError: () => {
      setAttempt((a) => a + 1);
      if (listing) void queryClient.invalidateQueries({ queryKey: ["listings"] });
    },
  });

  const errors: FieldErrors = { ...fieldErrors(save.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateListing(values);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };

  return (
    <LeaveGuard status={save.status}>
    <form ref={formRef} noValidate onSubmit={submit}>
      <Card title="Listing details">
        <div className="grid gap-3 md:grid-cols-2">
          <div className="md:col-span-2">
            <TextField label="Headline" name="headline" value={values.headline} onChange={set("headline")} error={errors.headline} maxLength={120} required />
          </div>
          <div className="md:col-span-2">
            <TextArea label="Description" name="description" value={values.description} onChange={set("description")} error={errors.description} maxLength={5000} rows={6} required />
          </div>
          <TextField label="Area shown to applicants" name="area_label" value={values.area_label} onChange={set("area_label")} error={errors.area_label} maxLength={80} hint="The street address is never shown publicly." required />
          <DateField label="Available from" name="available_from" value={values.available_from} onChange={set("available_from")} error={errors.available_from} required />
          <TextField label="Rent (£)" name="rent" value={values.rent} onChange={set("rent")} error={errors.rent_pence} inputMode="decimal" maxLength={13} required />
          <SelectField label="Rent is paid" name="rent_frequency" value={values.rent_frequency} onChange={set("rent_frequency")} options={toOptions(RENT_FREQUENCY_LABELS)} error={errors.rent_frequency} />
          <TextField
            label="Deposit (£, optional)"
            name="deposit"
            value={values.deposit}
            onChange={set("deposit")}
            error={errors.deposit_pence}
            inputMode="decimal"
            maxLength={13}
            hint="In England a deposit can be at most 5 weeks' rent (6 weeks when the rent is £50,000 a year or more)."
          />
          <div className="md:col-span-2">
            <CheckboxField
              label="Accepting applications"
              name="accepting_applications"
              checked={values.accepting_applications}
              onChange={set("accepting_applications")}
              hint="Turn off to keep the listing visible but stop new applications."
            />
          </div>
        </div>
        <div className="mt-4 space-y-3">
          <FormError error={save.error} fallback="Could not save the listing. Please try again." />
          <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>{listing ? "Save listing" : "Create draft listing"}</Button>
        </div>
      </Card>
    </form>
    </LeaveGuard>
  );
}
