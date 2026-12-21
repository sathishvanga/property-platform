import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { useWorkspaceWords } from "@/auth/workspace";
import { formatDate } from "@/lib/format";
import { END_REASON_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextField, useFocusFirstError, useToast } from "@/ui";
import { RENT_KEY } from "../rent/queries";
import { useRefresh } from "./queries";
import { validateNotice } from "./TermsFields";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenancyEndIn = components["schemas"]["TenancyEndIn"];

export function ActiveManagement({ tenancy }: { tenancy: TenancyOut }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <NoticeCard tenancy={tenancy} />
      {tenancy.tenants.length > 1 && <LeadCard tenancy={tenancy} />}
      <EndCard tenancy={tenancy} />
    </div>
  );
}

function NoticeCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const [value, setValue] = useState(String(tenancy.notice_period_days));
  const [error, setError] = useState<string | undefined>();
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PATCH("/api/v1/tenancies/{tenancy_id}", {
          params: { path: { tenancy_id: tenancy.id } },
          body: { notice_period_days: Number(value) },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Notice period updated");
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found = validateNotice(value);
    setError(found.notice_period_days);
    if (!found.notice_period_days) save.mutate();
  };
  return (
    <Card title="Notice period">
      <form noValidate onSubmit={submit} className="space-y-3">
        <p className="text-sm text-body">Rent and dates are locked while the tenancy is active. To correct them, end this tenancy and create a new one.</p>
        <TextField
          label="Notice period (days)"
          name="notice_period_days"
          value={value}
          onChange={setValue}
          error={error ?? fieldErrors(save.error).notice_period_days}
          inputMode="numeric"
          maxLength={3}
          required
        />
        <FormError error={save.error} fallback="Could not save the notice period" />
        <Button type="submit" className="w-full md:w-auto" loading={save.isPending}>Save notice period</Button>
      </form>
    </Card>
  );
}

function LeadCard({ tenancy }: { tenancy: TenancyOut }) {
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const groupName = useId();
  const currentLead = tenancy.tenants.find((t) => t.is_lead)?.id ?? "";
  const [lead, setLead] = useState(currentLead);
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT("/api/v1/tenancies/{tenancy_id}/tenants", {
          params: { path: { tenancy_id: tenancy.id } },
          body: {
            tenants: tenancy.tenants.map((t) =>
              t.user_id
                ? { user_id: t.user_id, full_name: null, email: null, is_lead: t.id === lead }
                : { user_id: null, full_name: t.full_name, email: t.email, is_lead: t.id === lead },
            ),
          },
        }),
      ),
    onSuccess: async () => {
      await refresh();
      toast.show("Lead tenant changed");
    },
  });
  return (
    <Card title="Lead tenant">
      <fieldset className="space-y-1">
        <legend className="mb-1 text-sm text-body">Lead tenant</legend>
        {tenancy.tenants.map((t) => (
          <label key={t.id} className="flex min-h-11 items-center gap-2 text-sm font-semibold text-navy">
            <input type="radio" name={groupName} checked={lead === t.id} onChange={() => setLead(t.id)} className="h-5 w-5" />
            {t.full_name}
          </label>
        ))}
      </fieldset>
      <FormError error={save.error} fallback="Could not change the lead tenant" />
      <Button className="mt-3 w-full md:w-auto" disabled={lead === "" || lead === currentLead} loading={save.isPending} onClick={() => save.mutate()}>
        Change lead tenant
      </Button>
    </Card>
  );
}

function EndCard({ tenancy }: { tenancy: TenancyOut }) {
  const words = useWorkspaceWords();
  const toast = useToast();
  const refresh = useRefresh(tenancy);
  const queryClient = useQueryClient();
  const formRef = useRef<HTMLFormElement>(null);
  const [open, setOpen] = useState(false);
  const [endedOn, setEndedOn] = useState("");
  const [reason, setReason] = useState("");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const end = useMutation({
    mutationFn: async () => {
      const body: TenancyEndIn = { ended_on: endedOn, end_reason: reason as TenancyEndIn["end_reason"] };
      return unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/end", { params: { path: { tenancy_id: tenancy.id } }, body }));
    },
    onSuccess: async () => {
      setOpen(false);
      // Ending stops the rent charges: the /rent list and the Home figures change too.
      await Promise.all([refresh(), queryClient.invalidateQueries({ queryKey: RENT_KEY })]);
      toast.show("Tenancy ended");
    },
    onError: () => setAttempt((a) => a + 1),
  });
  const close = () => {
    end.reset();
    setClientErrors({});
    setOpen(false);
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const found: FieldErrors = {};
    if (!reason) found.end_reason = "Choose why the tenancy is ending";
    if (!endedOn) found.ended_on = "Choose the last day of the tenancy";
    else if (endedOn < tenancy.start_date) found.ended_on = `The end date can't be before the start date (${formatDate(tenancy.start_date)})`;
    setClientErrors(found);
    if (Object.keys(found).length > 0) {
      setAttempt((a) => a + 1);
      return;
    }
    end.mutate();
  };
  const errors = { ...fieldErrors(end.error), ...clientErrors };
  return (
    <Card title="End the tenancy">
      <p className="text-sm text-body">Tenants lose access when they have no other active tenancy {words.withUs}.</p>
      <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setOpen(true)}>End tenancy</Button>
      <Dialog open={open} title="End this tenancy?" onClose={close}>
        <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
          <p className="font-semibold text-navy">
            This can't be undone. Tenants who have no other active tenancy {words.withUs} lose access straight away.
          </p>
          <DateField label="Last day of the tenancy" name="ended_on" value={endedOn} onChange={setEndedOn} min={tenancy.start_date} error={errors.ended_on} required />
          <SelectField label="Reason" name="end_reason" value={reason} onChange={setReason} options={[{ value: "", label: "Choose a reason" }, ...toOptions(END_REASON_LABELS)]} error={errors.end_reason} required />
          <FormError error={end.error} fallback="Could not end the tenancy" />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" onClick={close}>Cancel</Button>
            <Button type="submit" variant="destructive" loading={end.isPending}>End tenancy</Button>
          </div>
        </form>
      </Dialog>
    </Card>
  );
}
