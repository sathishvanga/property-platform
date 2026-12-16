import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { errorText, fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { formatDate, formatRent, penceToPounds, poundsToPence } from "@/lib/format";
import { Button, Card, Dialog, FormError, useFocusFirstError, useToast } from "@/ui";
import { termText, useRefresh } from "./queries";
import { TenantsEditor, rowsFromTenancy, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";
import { TermsFields, validateTerms, type TermsValues } from "./TermsFields";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenancyUpdate = components["schemas"]["TenancyUpdate"];

function termsFrom(tenancy: TenancyOut): TermsValues {
  return {
    start_date: tenancy.start_date,
    end_date: tenancy.end_date ?? "",
    rent: penceToPounds(tenancy.rent_pence),
    rent_frequency: tenancy.rent_frequency,
    notice_period_days: String(tenancy.notice_period_days),
  };
}

const tenantsKey = (rows: TenantRow[]) => JSON.stringify(rows.map(toTenantIn));

export function DraftManagement({ tenancy }: { tenancy: TenancyOut }) {
  const [terms, setTerms] = useState<TermsValues>(() => termsFrom(tenancy));
  const [rows, setRows] = useState<TenantRow[]>(() => rowsFromTenancy(tenancy));
  const dirty = JSON.stringify(terms) !== JSON.stringify(termsFrom(tenancy)) || tenantsKey(rows) !== tenantsKey(rowsFromTenancy(tenancy));
  const discard = () => {
    setTerms(termsFrom(tenancy));
    setRows(rowsFromTenancy(tenancy));
  };
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <TermsCard tenancy={tenancy} terms={terms} setTerms={setTerms} />
      <TenantsEditCard tenancy={tenancy} rows={rows} setRows={setRows} />
      <ActivateCard tenancy={tenancy} dirty={dirty} onDiscard={discard} />
      <DeleteCard tenancy={tenancy} />
    </div>
  );
}

function TermsCard({ tenancy, terms, setTerms }: { tenancy: TenancyOut; terms: TermsValues; setTerms: (v: TermsValues) => void }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const save = useMutation({
    mutationFn: async () => {
      const body: TenancyUpdate = {
        start_date: terms.start_date,
        end_date: terms.end_date || null,
        rent_pence: poundsToPence(terms.rent) ?? 0,
        rent_frequency: terms.rent_frequency as TenancyUpdate["rent_frequency"],
        notice_period_days: Number(terms.notice_period_days),
      };
      return unwrap(await api.PATCH("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancy.id } }, body }));
    },
    onSuccess: async () => {
      await refresh();
      toast.show("Tenancy updated");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateTerms(terms);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };
  return (
    <Card title="Edit draft">
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <TermsFields values={terms} onChange={setTerms} errors={{ ...fieldErrors(save.error), ...clientErrors }} />
        <FormError error={save.error} fallback="Could not save the terms" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save terms</Button>
      </form>
    </Card>
  );
}

function TenantsEditCard({ tenancy, rows, setRows }: { tenancy: TenancyOut; rows: TenantRow[]; setRows: (v: TenantRow[]) => void }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/tenants", {
          params: { path: { tenancy_id: tenancy.id } },
          body: { tenants: rows.map(toTenantIn) },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Tenants saved");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateTenants(rows);
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    save.mutate();
  };
  return (
    <Card title="Edit tenants">
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <TenantsEditor rows={rows} onChange={setRows} errors={{ ...fieldErrors(save.error), ...clientErrors }} />
        <FormError error={save.error} fallback="Could not save the tenants" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save tenants</Button>
      </form>
    </Card>
  );
}

export const AGREEMENT_FIRST = "The tenancy agreement must be completed before the tenancy can start.";

function ActivateCard({ tenancy, dirty, onDiscard }: { tenancy: TenancyOut; dirty: boolean; onDiscard: () => void }) {
  const toast = useToast();
  const agreementDone = tenancy.agreement_status === "completed";
  const refresh = useRefresh(tenancy);
  const [confirming, setConfirming] = useState(false);
  const activate = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/activate", { params: { path: { tenancy_id: tenancy.id } } })),
    onSuccess: async () => {
      setConfirming(false);
      await refresh();
      toast.show("Tenancy activated");
    },
  });
  const close = () => {
    activate.reset();
    setConfirming(false);
  };
  return (
    <Card title="Start the tenancy">
      <p className="text-sm text-body">Activate when the tenancy is agreed. Activating uses the saved terms and tenants.</p>
      {!agreementDone && <p className="mt-2 text-sm font-semibold text-navy">{AGREEMENT_FIRST}</p>}
      {dirty && (
        <p className="mt-2 text-sm font-semibold text-red-700">
          Save or discard your changes first.{" "}
          <button type="button" className="underline" onClick={onDiscard}>Discard changes</button>
        </p>
      )}
      <Button className="mt-3 w-full md:w-auto" disabled={dirty || !agreementDone} onClick={() => setConfirming(true)}>Activate tenancy</Button>
      <Dialog
        open={confirming}
        title="Activate this tenancy?"
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button loading={activate.isPending} onClick={() => activate.mutate()}>Activate</Button>
          </>
        }
      >
        <dl className="mb-3 space-y-1 rounded-xl bg-surface px-3 py-2 text-navy">
          <div className="flex justify-between gap-3"><dt>Rent</dt><dd className="font-semibold">{formatRent(tenancy.rent_pence, tenancy.rent_frequency)}</dd></div>
          <div className="flex justify-between gap-3"><dt>Term</dt><dd className="text-right font-semibold">{termText(tenancy, formatDate)}</dd></div>
          <div className="flex justify-between gap-3"><dt>Lead tenant</dt><dd className="text-right font-semibold">{tenancy.tenants.find((t) => t.is_lead)?.full_name ?? "-"}</dd></div>
        </dl>
        <p>The rent and dates are locked once the tenancy is active. Tenants with an account get access straight away; anyone else is invited to create one.</p>
        <p className="mt-2">Any open listing for this property is closed.</p>
        {activate.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(activate.error, "Could not activate the tenancy")}
          </p>
        )}
      </Dialog>
    </Card>
  );
}

function DeleteCard({ tenancy }: { tenancy: TenancyOut }) {
  // The server says whether deleting cancels the draft instead (any agreement with files or
  // history, cancelled ones included, or a completed agreement): kept for the record.
  const keeps = tenancy.delete_cancels;
  const completed = tenancy.agreement_status === "completed";
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const remove = useMutation({
    mutationFn: async () =>
      unwrap(await api.DELETE("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancy.id } } })),
    onSuccess: async () => {
      toast.show(keeps ? "Draft tenancy cancelled" : "Draft tenancy deleted");
      navigate(`/properties/${tenancy.property_id}`);
      queryClient.removeQueries({ queryKey: ["tenancy", tenancy.id] });
      void queryClient.invalidateQueries({ queryKey: ["tenancies"] });
      void queryClient.invalidateQueries({ queryKey: ["property", tenancy.property_id] });
    },
  });
  const close = () => {
    remove.reset();
    setConfirming(false);
  };
  return (
    <Card title={keeps ? "Cancel the draft" : "Delete the draft"}>
      <p className="text-sm text-body">
        {keeps
          ? "Not going ahead? The agreement has files or history, so the draft is cancelled and kept for the record. This can't be undone."
          : "Not going ahead? Deleting a draft removes it completely. This can't be undone."}
      </p>
      <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setConfirming(true)}>{keeps ? "Cancel draft" : "Delete draft"}</Button>
      <Dialog
        open={confirming}
        title={keeps ? "Cancel this draft tenancy?" : "Delete this draft tenancy?"}
        onClose={close}
        actions={
          <>
            <Button variant="secondary" onClick={close}>Cancel</Button>
            <Button variant="destructive" loading={remove.isPending} onClick={() => remove.mutate()}>{keeps ? "Cancel draft" : "Delete draft"}</Button>
          </>
        }
      >
        <p>
          {!keeps
            ? "The draft and its tenant list are removed. Nothing has been shared with the tenants."
            : completed
              ? "The draft is cancelled. The completed agreement is kept, with every file, for the record."
              : "The draft and its agreement are cancelled. Every file stays in the history."}
        </p>
        {remove.error != null && (
          <p role="alert" className="mt-3 rounded-xl bg-red-50 px-3 py-2 font-medium text-red-700">
            {errorText(remove.error, keeps ? "Could not cancel the draft tenancy" : "Could not delete the draft tenancy")}
          </p>
        )}
      </Dialog>
    </Card>
  );
}
