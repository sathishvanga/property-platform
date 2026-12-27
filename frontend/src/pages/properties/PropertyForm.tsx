import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import {
  APPROVAL_AUTHORITY_LABELS, FURNISHING_LABELS, JURISDICTION_LABELS, PROPERTY_TYPE_LABELS, toOptions,
} from "@/lib/labels";
import { isUkPostcode, normalisePostcode } from "@/lib/validation";
import { Button, Card, EmptyState, FormError, LeaveGuard, LoadError, PageHeader, SelectField, Spinner, TextField, useFocusFirstError, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EMPTY_LANDLORD, LandlordPicker, landlordBody, validateLandlord, type LandlordChoice } from "./LandlordPicker";
import { usePropertyQuery } from "./queries";

type PropertyIn = components["schemas"]["PropertyIn"];
type PropertyOut = components["schemas"]["PropertyOut"];
type PropertyUpdate = components["schemas"]["PropertyUpdate"];

export type PropertyValues = {
  reference: string;
  address_line1: string;
  address_line2: string;
  town: string;
  postcode: string;
  jurisdiction: string;
  property_type: string;
  bedrooms: string;
  bathrooms: string;
  furnishing: string;
  approval_authority: string;
};

const EMPTY: PropertyValues = {
  reference: "", address_line1: "", address_line2: "", town: "", postcode: "", jurisdiction: "england",
  property_type: "flat", bedrooms: "1", bathrooms: "1", furnishing: "furnished", approval_authority: "landlord",
};

const ROOMS = /^\d{1,2}$/;

export function validateProperty(v: PropertyValues): FieldErrors {
  const errors: FieldErrors = {};
  if (!v.address_line1.trim()) errors.address_line1 = "Enter the first line of the address";
  if (!v.town.trim()) errors.town = "Enter the town or city";
  if (!isUkPostcode(v.postcode)) errors.postcode = "Enter a full UK postcode, like E14 5AB";
  for (const key of ["bedrooms", "bathrooms"] as const) {
    if (!ROOMS.test(v[key]) || Number(v[key]) > 20) errors[key] = "Enter a number from 0 to 20";
  }
  return errors;
}

function fromProperty(p: PropertyOut): PropertyValues {
  return {
    reference: p.reference ?? "",
    address_line1: p.address_line1,
    address_line2: p.address_line2 ?? "",
    town: p.town,
    postcode: p.postcode,
    jurisdiction: p.jurisdiction,
    property_type: p.property_type,
    bedrooms: String(p.bedrooms),
    bathrooms: String(p.bathrooms),
    furnishing: p.furnishing,
    approval_authority: p.approval_authority,
  };
}

function baseBody(v: PropertyValues) {
  return {
    reference: v.reference.trim() || null,
    address_line1: v.address_line1.trim(),
    address_line2: v.address_line2.trim() || null,
    town: v.town.trim(),
    postcode: normalisePostcode(v.postcode),
    jurisdiction: v.jurisdiction as PropertyIn["jurisdiction"],
    property_type: v.property_type as PropertyIn["property_type"],
    bedrooms: Number(v.bedrooms),
    bathrooms: Number(v.bathrooms),
    furnishing: v.furnishing as PropertyIn["furnishing"],
  };
}

export function PropertyNew() {
  const { canAny } = useAuth();
  if (!canAny("properties.manage", "properties.manage_own")) return <Forbidden />;
  return (
    <div className="space-y-4">
      <PageHeader back="/properties" title="Add property" />
      <PropertyForm mode="create" initial={EMPTY} />
    </div>
  );
}

export function PropertyEdit() {
  const { propertyId = "" } = useParams();
  const { canAny } = useAuth();
  if (!canAny("properties.manage", "properties.manage_own")) return <Forbidden />;
  return <PropertyEditBody propertyId={propertyId} />;
}

function PropertyEditBody({ propertyId }: { propertyId: string }) {
  const query = usePropertyQuery(propertyId);
  if (query.isPending) return <Spinner />;
  if (query.isError) return <LoadError error={query.error} thing="property" />;
  if (query.data.archived_at) {
    return (
      <div className="space-y-4">
        <PageHeader back={`/properties/${propertyId}`} title="Edit property" subtitle={query.data.address_line1} />
        <EmptyState title="This property is archived" text="An archived property can't be edited." />
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <PageHeader back={`/properties/${propertyId}`} title="Edit property" subtitle={query.data.address_line1} />
      <PropertyForm mode="edit" propertyId={propertyId} initial={fromProperty(query.data)} />
    </div>
  );
}

function PropertyForm({ mode, initial, propertyId = "" }: { mode: "create" | "edit"; initial: PropertyValues; propertyId?: string }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  // Clarification 4: in the owner's own workspace the owner is the landlord and always decides.
  const selfManaged = useSelfManaged();
  const { can } = useAuth();
  // A landlord in an agency (properties.manage_own) adds a property as its landlord and decides.
  const landlordAdds = !can("properties.manage");
  const chooseLandlord = mode === "create" && !selfManaged && !landlordAdds;
  const formRef = useRef<HTMLFormElement>(null);
  const [values, setValues] = useState(initial);
  const [landlord, setLandlord] = useState<LandlordChoice>(EMPTY_LANDLORD);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const set = (key: keyof PropertyValues) => (v: string) => setValues((prev) => ({ ...prev, [key]: v }));

  const save = useMutation({
    mutationFn: async (): Promise<PropertyOut> => {
      if (mode === "create") {
        // Self-managed (clarification 4): no landlord means "the owner as primary landlord", and the
        // owner always decides. Explicit values keep the body valid whichever way the regenerated type
        // marks these fields.
        const body: PropertyIn = selfManaged || landlordAdds
          ? { ...baseBody(values), approval_authority: "landlord", landlord: null }
          : {
              ...baseBody(values),
              approval_authority: values.approval_authority as PropertyIn["approval_authority"],
              landlord: landlordBody(landlord),
            };
        return unwrap(await api.POST("/api/v1/properties", { body }));
      }
      const body: PropertyUpdate = baseBody(values);
      return unwrap(await api.PATCH("/api/v1/properties/{property_id}", { params: { path: { property_id: propertyId } }, body }));
    },
    onSuccess: async (p) => {
      await queryClient.invalidateQueries({ queryKey: ["properties"] });
      await queryClient.invalidateQueries({ queryKey: ["property", p.id] });
      toast.show(mode === "create" ? "Property added" : "Property updated");
      navigate(`/properties/${p.id}`);
    },
  });

  // Bump after the server error has rendered, so the invalid field exists when focus moves.
  useEffect(() => {
    if (save.error) setAttempt((a) => a + 1);
  }, [save.error]);

  const errors: FieldErrors = { ...fieldErrors(save.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = { ...validateProperty(values), ...(chooseLandlord ? validateLandlord(landlord, "landlord") : {}) };
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };

  return (
    <LeaveGuard status={save.status}>
    <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
      <Card title="Address">
        <div className="grid gap-3 md:grid-cols-2">
          <TextField label="Address line 1" name="address_line1" value={values.address_line1} onChange={set("address_line1")} error={errors.address_line1} maxLength={200} autoComplete="address-line1" required />
          <TextField label="Address line 2 (optional)" name="address_line2" value={values.address_line2} onChange={set("address_line2")} error={errors.address_line2} maxLength={200} autoComplete="address-line2" />
          <TextField label="Town or city" name="town" value={values.town} onChange={set("town")} error={errors.town} maxLength={100} autoComplete="address-level2" required />
          <TextField label="Postcode" name="postcode" value={values.postcode} onChange={set("postcode")} error={errors.postcode} maxLength={10} autoComplete="postal-code" required />
          <SelectField label="Jurisdiction" name="jurisdiction" value={values.jurisdiction} onChange={set("jurisdiction")} options={toOptions(JURISDICTION_LABELS)} error={errors.jurisdiction} hint="Decides which legal checks apply, for example Right to Rent in England." />
          <TextField label="Your reference (optional)" name="reference" value={values.reference} onChange={set("reference")} error={errors.reference} maxLength={40} hint={selfManaged ? "Your own reference for this property." : "Your agency's own reference for this property."} />
        </div>
      </Card>
      <Card title="About the property">
        <div className="grid gap-3 md:grid-cols-2">
          <SelectField label="Property type" name="property_type" value={values.property_type} onChange={set("property_type")} options={toOptions(PROPERTY_TYPE_LABELS)} error={errors.property_type} />
          <SelectField label="Furnishing" name="furnishing" value={values.furnishing} onChange={set("furnishing")} options={toOptions(FURNISHING_LABELS)} error={errors.furnishing} />
          <TextField label="Bedrooms" name="bedrooms" value={values.bedrooms} onChange={set("bedrooms")} error={errors.bedrooms} inputMode="numeric" maxLength={2} required />
          <TextField label="Bathrooms" name="bathrooms" value={values.bathrooms} onChange={set("bathrooms")} error={errors.bathrooms} inputMode="numeric" maxLength={2} required />
        </div>
      </Card>
      {mode === "create" && landlordAdds && !selfManaged && (
        <p className="text-sm text-body">You will be this property's landlord and decide its applications.</p>
      )}
      {chooseLandlord && (
        <Card title="Landlord and applications">
          <div className="space-y-4">
            <LandlordPicker value={landlord} onChange={setLandlord} errors={errors} prefix="landlord" />
            <SelectField
              label="Who decides applications"
              name="approval_authority"
              value={values.approval_authority}
              onChange={set("approval_authority")}
              options={toOptions(APPROVAL_AUTHORITY_LABELS)}
              error={errors.approval_authority}
              hint="Choose the agency only if the landlord has agreed to delegate decisions. Afterwards only the landlord can change this."
            />
          </div>
        </Card>
      )}
      <FormError error={save.error} fallback="Could not save the property. Please try again." />
      <div className="flex flex-col-reverse gap-2 md:flex-row md:justify-end">
        <Link
          to={mode === "create" ? "/properties" : `/properties/${propertyId}`}
          className="inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface"
        >
          Cancel
        </Link>
        <Button type="submit" loading={save.isPending}>{mode === "create" ? "Add property" : "Save changes"}</Button>
      </div>
    </form>
    </LeaveGuard>
  );
}
