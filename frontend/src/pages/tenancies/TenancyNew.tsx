import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { poundsToPence } from "@/lib/format";
import { Button, Card, FormError, LeaveGuard, LoadError, PageHeader, SelectField, Spinner, useFocusFirstError, useToast } from "@/ui";
import { Forbidden } from "../Forbidden";
import { usePropertyOptions, usePropertyQuery } from "../properties/queries";
import { TenantsEditor, newTenantRow, useCanPickExisting, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";
import { EMPTY_TERMS, TermsFields, validateTerms, type TermsValues } from "./TermsFields";

type TenancyIn = components["schemas"]["TenancyIn"];

type PropertyOut = components["schemas"]["PropertyOut"];

export function TenancyNew() {
  const { can } = useAuth();
  const [params] = useSearchParams();
  const fixed = params.get("property") ?? "";
  if (!can("tenancies.manage")) return <Forbidden />;
  return fixed ? <FixedPropertyGate propertyId={fixed} /> : <TenancyNewForm />;
}

function FixedPropertyGate({ propertyId }: { propertyId: string }) {
  const property = usePropertyQuery(propertyId);
  if (property.isError) return <LoadError error={property.error} thing="property" />;
  if (!property.data) return <Spinner />;
  if (property.data.archived_at) {
    return (
      <div className="space-y-4">
        <PageHeader back={`/properties/${propertyId}`} title="New tenancy" />
        <p role="alert" className="text-sm font-semibold text-red-700">This property is archived, so it can't have a new tenancy</p>
      </div>
    );
  }
  return <TenancyNewForm fixed={property.data} />;
}

function FixedProperty({ property: p }: { property: PropertyOut }) {
  return (
    <div>
      <p className="text-sm text-body">Property</p>
      <p className="text-sm font-semibold text-navy">{`${p.address_line1}, ${p.town} ${p.postcode}`}</p>
    </div>
  );
}

function TenancyNewForm({ fixed }: { fixed?: PropertyOut }) {
  const fixedProperty = fixed?.id ?? "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const options = usePropertyOptions();
  const formRef = useRef<HTMLFormElement>(null);
  const [propertyId, setPropertyId] = useState(fixedProperty);
  const [terms, setTerms] = useState<TermsValues>(EMPTY_TERMS);
  const canPick = useCanPickExisting();
  const [rows, setRows] = useState<TenantRow[]>(() => [newTenantRow(true, canPick ? "existing" : "new")]);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);

  const create = useMutation({
    mutationFn: async () => {
      const body: TenancyIn = {
        property_id: propertyId,
        start_date: terms.start_date,
        end_date: terms.end_date || null,
        rent_pence: poundsToPence(terms.rent) ?? 0,
        rent_frequency: terms.rent_frequency as TenancyIn["rent_frequency"],
        notice_period_days: Number(terms.notice_period_days),
        tenants: rows.map(toTenantIn),
      };
      return unwrap(await api.POST("/api/v1/tenancies", { body }));
    },
    onSuccess: async (t) => {
      await queryClient.invalidateQueries({ queryKey: ["tenancies"] });
      await queryClient.invalidateQueries({ queryKey: ["property", propertyId] });
      toast.show("Draft tenancy created");
      navigate(`/tenancies/${t.id}`);
    },
    onError: () => setAttempt((a) => a + 1),
  });

  const errors: FieldErrors = { ...fieldErrors(create.error), ...clientErrors };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {
      ...(propertyId ? {} : { property_id: "Choose a property" }),
      ...validateTerms(terms),
      ...validateTenants(rows),
    };
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    create.mutate();
  };

  return (
    <div className="space-y-4">
      <PageHeader back={fixedProperty ? `/properties/${fixedProperty}` : "/properties"} title="New tenancy" subtitle="Creates a draft. Nothing is shared with tenants until you activate it." />
      <LeaveGuard status={create.status}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-4">
        <Card title="Terms">
          <div className="space-y-3">
            {fixed ? (
              <FixedProperty property={fixed} />
            ) : (
              <SelectField
                label="Property"
                name="property_id"
                value={propertyId}
                onChange={setPropertyId}
                options={[{ value: "", label: options.isPending ? "Loading properties" : "Choose a property" }, ...(options.data ?? [])]}
                error={errors.property_id}
                required
              />
            )}
            <TermsFields values={terms} onChange={setTerms} errors={errors} />
          </div>
        </Card>
        <Card title="Tenants">
          <TenantsEditor rows={rows} onChange={setRows} errors={errors} />
        </Card>
        <FormError error={create.error} fallback="Could not create the tenancy. Please try again." />
        <div className="flex flex-col-reverse gap-2 md:flex-row md:justify-end">
          <Link
            to={fixedProperty ? `/properties/${fixedProperty}` : "/properties"}
            className="inline-flex h-11 items-center justify-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface"
          >
            Cancel
          </Link>
          <Button type="submit" loading={create.isPending}>Create draft tenancy</Button>
        </div>
      </form>
      </LeaveGuard>
    </div>
  );
}
