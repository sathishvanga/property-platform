import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthProvider";
import { MAX_RENT_PENCE, formatDate, penceToPounds, poundsToPence } from "@/lib/format";
import { RENT_FREQUENCY_LABELS, toOptions } from "@/lib/labels";
import { Button, Card, DateField, Dialog, FormError, SelectField, TextField, useToast } from "@/ui";
import { renewalStateText } from "./labels";
import { useRefreshTenancy, useSendOnce } from "./queries";

type Tenancy = components["schemas"]["TenancyOut"];
type Problems = Record<string, string | undefined>;

/** Spec 9, D25: a renewal starts at least this many days after the current tenancy started. */
const MIN_DAYS_AFTER_START = 7;

function addDaysIso(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function nextDay(iso: string): string {
  return addDaysIso(iso, 1);
}

/** The day before the same date next year: a one-year term. */
function oneYearOn(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCFullYear(d.getUTCFullYear() + 1);
  d.setUTCDate(d.getUTCDate() - 1);
  return d.toISOString().slice(0, 10);
}

/** Spec 9, D2: start prefilled to the day after the scheduled last day or the fixed end. */
function RenewalDialog({ tenancy, onClose }: { tenancy: Tenancy; onClose: () => void }) {
  const from = tenancy.ended_on ?? tenancy.end_date;
  const firstDay = from ? nextDay(from) : "";
  const [start, setStart] = useState(firstDay);
  const [end, setEnd] = useState(firstDay ? oneYearOn(firstDay) : "");
  const [rent, setRent] = useState(penceToPounds(tenancy.rent_pence));
  const [frequency, setFrequency] = useState<string>(tenancy.rent_frequency);
  const [problems, setProblems] = useState<Problems>({});
  const refresh = useRefreshTenancy(tenancy.id);
  const sendOnce = useSendOnce();
  const navigate = useNavigate();
  const toast = useToast();
  const create = useMutation({
    networkMode: "always",
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/tenancies/{tenancy_id}/renewal", {
          params: { path: { tenancy_id: tenancy.id } },
          body: {
            start_date: start,
            end_date: end || null,
            rent_pence: poundsToPence(rent) ?? 0,
            rent_frequency: frequency as Tenancy["rent_frequency"],
          },
        }),
      ),
    onSuccess: async (draft) => {
      await refresh();
      onClose();
      toast.show("Renewal draft created");
      navigate(`/tenancies/${draft.id}`);
    },
  });
  const server = fieldErrors(create.error);
  const shown = (field: string) => problems[field] ?? server[field];
  return (
    <Dialog open panel title="Start a renewal" onClose={create.isPending ? () => {} : onClose}>
      <form
        noValidate
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          const pence = poundsToPence(rent);
          const next: Problems = {
            start_date: !start
              ? "Choose a start date"
              : start < addDaysIso(tenancy.start_date, MIN_DAYS_AFTER_START)
                ? "The renewal must start at least 7 days after the current tenancy started"
                : undefined,
            end_date: end && start && end <= start ? "The end date must be after the start date" : undefined,
            rent_pence: pence === null || pence <= 0 || pence > MAX_RENT_PENCE ? "Enter the rent in pounds, like 1850" : undefined,
          };
          setProblems(next);
          if (Object.values(next).every((v) => v === undefined)) sendOnce(create);
        }}
      >
        <p className="text-sm text-body">
          The renewal is a new tenancy. Upload the agreement you will use for it; the tenant signs and uploads it back, as for any tenancy.
        </p>
        <p className="text-sm text-body">It starts as a draft with the same tenants. When it is activated, this tenancy ends the day before it starts.</p>
        <DateField label="Start date" name="start_date" value={start} onChange={setStart} required error={shown("start_date")} />
        <DateField
          label="End date (optional)"
          name="end_date"
          value={end}
          onChange={setEnd}
          min={start || undefined}
          hint="Leave blank for a periodic tenancy."
          error={shown("end_date")}
        />
        <TextField label="Rent (£)" name="rent_pence" value={rent} onChange={setRent} inputMode="decimal" maxLength={13} required error={shown("rent_pence")} />
        <SelectField label="Rent is paid" name="rent_frequency" value={frequency} onChange={setFrequency} options={toOptions(RENT_FREQUENCY_LABELS)} />
        <FormError error={Object.keys(server).length ? null : create.error} fallback="Could not create the renewal" />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="secondary" disabled={create.isPending} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={create.isPending}>
            Create the renewal draft
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

/** Spec 9, D22: the end of the term at a glance, for the managing side and landlords. */
export function RenewalCard({ tenancy }: { tenancy: Tenancy }) {
  const { can } = useAuth();
  const [open, setOpen] = useState(false);
  const renewsAnother = tenancy.renews_tenancy_id !== null;
  return (
    <Card title="Renewal">
      <div className="space-y-2">
        {tenancy.end_date && tenancy.status === "active" && <p className="text-sm font-semibold text-navy">Fixed term ends {formatDate(tenancy.end_date)}</p>}
        {(tenancy.status === "active" || tenancy.end_reason === "renewed") && <p className="text-sm text-body">{renewalStateText(tenancy)}</p>}
        {tenancy.renewal_tenancy_id && (
          <p className="text-sm">
            <Link className="font-semibold text-primary underline" to={`/tenancies/${tenancy.renewal_tenancy_id}`}>
              Open the renewal
            </Link>
          </p>
        )}
        {renewsAnother && (
          <p className="text-sm text-body">
            <span>Renews an earlier tenancy.</span>{" "}
            <Link className="font-semibold text-primary underline" to={`/tenancies/${tenancy.renews_tenancy_id}`}>
              Open the tenancy it renews
            </Link>
          </p>
        )}
        {tenancy.can_renew && !tenancy.archived_at && can("tenancies.manage") && (
          <Button className="w-full md:w-auto" onClick={() => setOpen(true)}>
            Start a renewal
          </Button>
        )}
        {open && <RenewalDialog tenancy={tenancy} onClose={() => setOpen(false)} />}
      </div>
    </Card>
  );
}

/** Active tenancies with a fixed end date, tenancies ended by a renewal and renewals themselves. */
export function showsRenewalCard(t: Tenancy): boolean {
  return (t.status === "active" && t.end_date !== null) || t.end_reason === "renewed" || (t.renews_tenancy_id !== null && t.status !== "cancelled");
}
