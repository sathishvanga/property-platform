import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState, type FormEvent } from "react";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { fieldErrors, unwrap, type FieldErrors } from "@/api/errors";
import { formatDate } from "@/lib/format";
import { END_FORM_REASONS, toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextField, useFocusFirstError, useToast } from "@/ui";
import { RENT_KEY } from "../rent/queries";
import { useRefresh } from "./queries";
import { validateNotice } from "./TermsFields";

type TenancyOut = components["schemas"]["TenancyOut"];
type TenancyEndIn = components["schemas"]["TenancyEndIn"];

/** What may change while a tenancy runs: its notice period and who the lead tenant is. */
export function ActiveTerms({ tenancy }: { tenancy: TenancyOut }) {
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <NoticeCard tenancy={tenancy} />
      {tenancy.tenants.length > 1 && <LeadCard tenancy={tenancy} />}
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

export function EndCard({ tenancy }: { tenancy: TenancyOut }) {
  const scheduled = tenancy.ended_on;
  const [open, setOpen] = useState<"end" | "cancel" | null>(null);
  const close = () => setOpen(null);
  // Spec 9, D3: a renewal sets the last day. The end form must not move it, and it cannot be cancelled here.
  if (tenancy.end_reason === "renewed" && scheduled) {
    return (
      <Card title="Scheduled end">
        <p className="text-sm text-body">
          <strong className="text-navy">Ends on {formatDate(scheduled)}.</strong> This tenancy was renewed, so its last day is set by the renewal and
          cannot be changed here. Rent is charged up to and including that day.
        </p>
      </Card>
    );
  }
  // An earlier end that an active renewal left alone (D3): the server refuses any change to it.
  if (tenancy.renewal_state === "renewed" && scheduled) {
    return (
      <Card title="Scheduled end">
        <p className="text-sm text-body">
          <strong className="text-navy">Ends on {formatDate(scheduled)}.</strong> Its renewal is active, so this last day cannot be changed or
          cancelled. Rent is charged up to and including that day.
        </p>
      </Card>
    );
  }
  return (
    <Card title={scheduled ? "Scheduled end" : "End the tenancy"}>
      {scheduled ? (
        <>
          <p className="text-sm text-body">
            <strong className="text-navy">Ends on {formatDate(scheduled)}.</strong> Until that day has passed the tenancy stays active:
            tenants keep access and rent is charged up to and including it.
          </p>
          <div className="mt-3 flex flex-col gap-2 md:flex-row">
            <Button variant="secondary" className="w-full md:w-auto" onClick={() => setOpen("end")}>Change the last day</Button>
            <Button variant="secondary" className="w-full md:w-auto" onClick={() => setOpen("cancel")}>Cancel the scheduled end</Button>
          </div>
        </>
      ) : (
        <>
          <p className="text-sm text-body">Tenants keep access to an ended tenancy until it is archived.</p>
          <Button variant="destructive" className="mt-3 w-full md:w-auto" onClick={() => setOpen("end")}>End tenancy</Button>
        </>
      )}
      {open === "end" && <EndDialog tenancy={tenancy} onClose={close} />}
      {open === "cancel" && <CancelEndDialog tenancy={tenancy} onClose={close} />}
    </Card>
  );
}

/** After ending, scheduling or cancelling: the tenancy, and the rent charges with it. */
function useRefreshWithRent(tenancy: TenancyOut) {
  const refresh = useRefresh(tenancy);
  const queryClient = useQueryClient();
  return () => Promise.all([refresh(), queryClient.invalidateQueries({ queryKey: RENT_KEY })]);
}

function EndDialog({ tenancy, onClose }: { tenancy: TenancyOut; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefreshWithRent(tenancy);
  const formRef = useRef<HTMLFormElement>(null);
  const scheduled = tenancy.ended_on;
  const [endedOn, setEndedOn] = useState(scheduled ?? "");
  const [reason, setReason] = useState<string>(tenancy.end_reason ?? "");
  const [clientErrors, setClientErrors] = useState<FieldErrors>({});
  const [attempt, setAttempt] = useState(0);
  useFocusFirstError(formRef, attempt);
  const end = useMutation({
    mutationFn: async () => {
      const body: TenancyEndIn = { ended_on: endedOn, end_reason: reason as TenancyEndIn["end_reason"] };
      return unwrap(await api.POST("/api/v1/tenancies/{tenancy_id}/end", { params: { path: { tenancy_id: tenancy.id } }, body }));
    },
    onSuccess: async (saved) => {
      onClose();
      await refresh();
      toast.show(saved.status === "ended" || !saved.ended_on ? "Tenancy ended" : `Tenancy will end on ${formatDate(saved.ended_on)}`);
    },
    onError: () => setAttempt((a) => a + 1),
  });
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
    <Dialog open panel title={scheduled ? "Change the last day" : "End this tenancy?"} onClose={onClose}>
      <form ref={formRef} noValidate onSubmit={submit} className="space-y-3">
        <p className="font-semibold text-navy">
          A last day after today can be changed or cancelled until it has passed. Today or an earlier day ends the tenancy now: that
          can't be undone. Tenants keep access to the ended tenancy until it is archived.
        </p>
        <DateField label="Last day of the tenancy" name="ended_on" value={endedOn} onChange={setEndedOn} min={tenancy.start_date} error={errors.ended_on} required />
        <SelectField label="Reason" name="end_reason" value={reason} onChange={setReason} options={[{ value: "", label: "Choose a reason" }, ...toOptions(END_FORM_REASONS)]} error={errors.end_reason} required />
        <FormError error={end.error} fallback="Could not end the tenancy" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant={scheduled ? "primary" : "destructive"} loading={end.isPending}>{scheduled ? "Save" : "End tenancy"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function CancelEndDialog({ tenancy, onClose }: { tenancy: TenancyOut; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefreshWithRent(tenancy);
  const cancel = useMutation({
    mutationFn: async () =>
      unwrap(await api.DELETE("/api/v1/tenancies/{tenancy_id}/end", { params: { path: { tenancy_id: tenancy.id } } })),
    onSuccess: async () => {
      onClose();
      await refresh();
      toast.show("Scheduled end cancelled");
    },
  });
  return (
    <Dialog
      open
      title="Cancel the scheduled end?"
      onClose={onClose}
      actions={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Keep it</Button>
          <Button loading={cancel.isPending} onClick={() => cancel.mutate()}>Cancel the end</Button>
        </>
      }
    >
      <div className="space-y-3">
        <p>The tenancy carries on, and the rent charges this end removed come back.</p>
        <FormError error={cancel.error} fallback="Could not cancel the scheduled end" />
      </div>
    </Dialog>
  );
}
