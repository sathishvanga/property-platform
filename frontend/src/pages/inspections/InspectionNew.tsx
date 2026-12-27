import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, CheckboxField, DateField, FormError, LeaveGuard, LoadError, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { options } from "../cases/labels";
import { MAX_LABEL, MAX_MESSAGE, MAX_NOTE, PURPOSES, agentWord, purposeText } from "./labels";
import { inspectionKey, type Inspection, useRefreshInspections } from "./queries";

export const MESSAGE_HINT = "Include any notice or access details you need to give. The app does not add any legal wording.";
export const NOTICE_NOTE =
  "Check the notice and consent needed for this property before you propose a visit. The app does not check notice periods or give anyone a right of entry.";
const WINDOW = "Enter both times, with the end after the start";
export const UNTOLD = "Tenants will not be told about this visit";
const NOBODY = "There is no tenant to tell about this visit";
const MOVES = new Set(["check_in", "check_out"]);

const REQUEST_PURPOSES = Object.fromEntries(Object.entries(PURPOSES).filter(([key]) => !MOVES.has(key)));

type Problems = Record<string, string | undefined>;

/** Both times or neither, the end after the start (spec 7.2). */
export function windowProblem(from: string, to: string): string | undefined {
  if (!from && !to) return undefined;
  return from && to && to > from ? undefined : WINDOW;
}

function tooLong(value: string, max: number, message: string): string | undefined {
  return value.trim().length > max ? message : undefined;
}

/** Schedule an inspection, record a past one, schedule a request (managing side) or request one
 * (landlords), spec 8b, section 11. */
export function InspectionNew() {
  const { can } = useAuth();
  const [params] = useSearchParams();
  const request = params.get("request");
  if (can("inspections.manage")) return request ? <ScheduleRequest id={request} /> : <ScheduleForm />;
  if (can("inspections.request")) return <RequestForm />;
  return <Forbidden />;
}

type PropertyParts = { id: string; address_line1: string; town: string; postcode: string };

function propertyOption(p: PropertyParts) {
  return { value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` };
}

function usePropertySearch(q: string) {
  return useQuery({
    queryKey: ["properties", "inspection-target", q],
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { q: q || undefined, limit: 25 } } }));
      return page.items.map(propertyOption);
    },
  });
}

/** The property select's options. The chosen property is always one of them, even when the
 * results do not hold it; `chosen` is empty until it can be shown, so no unseen id is sent. */
function usePropertyChoice(q: string, propertyId: string) {
  const search = usePropertySearch(q);
  const listed = search.data?.find((o) => o.value === propertyId);
  const [kept, setKept] = useState(listed);
  if (listed && listed.value !== kept?.value) setKept(listed);
  const known = listed ?? (kept?.value === propertyId ? kept : undefined);
  const single = useQuery({
    queryKey: ["properties", "inspection-chosen", propertyId],
    enabled: propertyId !== "" && !search.isPending && !known,
    queryFn: async () =>
      propertyOption(unwrap(await api.GET("/api/v1/properties/{property_id}", { params: { path: { property_id: propertyId } } }))),
  });
  const selected = known ?? single.data;
  return {
    chosen: selected ? propertyId : "",
    options: [
      { value: "", label: search.isPending ? "Loading properties" : "Select a property" },
      ...(selected && !listed ? [selected] : []),
      ...(search.data ?? []),
    ],
  };
}

function usePropertyTenancies(propertyId: string) {
  return useQuery({
    queryKey: ["tenancies", { property_id: propertyId, status: "active" }],
    enabled: propertyId !== "",
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { property_id: propertyId, status: "active", limit: 25 } } }));
      return page.items.map((t) => ({ value: t.id, label: t.lead_tenant_name ? `${t.property_address} (${t.lead_tenant_name})` : t.property_address }));
    },
  });
}

/** The tenancy select of both forms. Until the user chooses (`picked` is null), the property's
 * only active tenancy is chosen for them; "No tenancy" ("") stays a choice. `untold` is true
 * when no tenancy is chosen although one is active, so the tenants will not hear of the visit;
 * `nobody` once the property is known to have no active tenancy to choose. */
function useTenancyChoice(propertyId: string, initial: string | null) {
  const tenancies = usePropertyTenancies(propertyId);
  const [picked, setPicked] = useState<string | null>(initial);
  const active = tenancies.data ?? [];
  const tenancyId = picked ?? (active.length === 1 ? active[0].value : "");
  return {
    tenancyId,
    setTenancyId: setPicked,
    reset: () => setPicked(null),
    untold: tenancyId === "" && active.length > 0,
    nobody: tenancyId === "" && tenancies.data?.length === 0,
    options: [{ value: "", label: "No tenancy" }, ...active],
  };
}

/** The date, the window and the message, shared by the new form, a request and "Change date". */
export function VisitFields({
  date,
  from,
  to,
  message,
  onChange,
  errors,
  past,
  untold = false,
  nobody = false,
}: {
  date: string;
  from: string;
  to: string;
  message: string;
  onChange: (change: Partial<{ date: string; from: string; to: string; message: string }>) => void;
  errors: Problems;
  past: boolean;
  untold?: boolean;
  nobody?: boolean;
}) {
  return (
    <>
      <DateField label="Date" name="planned_on" value={date} onChange={(v) => onChange({ date: v })} error={errors.planned_on} required />
      <div className="grid gap-3 md:grid-cols-2">
        <TextField label="From (optional)" name="time_from" type="time" value={from} onChange={(v) => onChange({ from: v })} error={errors.time_from} />
        <TextField label="To (optional)" name="time_to" type="time" value={to} onChange={(v) => onChange({ to: v })} error={errors.time_to} />
      </div>
      {past ? (
        <p role="note" className="text-sm text-body">Tenants are not notified about a past visit.</p>
      ) : untold || nobody ? (
        <p role="note" className="text-sm text-body">
          {nobody ? NOBODY : UNTOLD}
        </p>
      ) : (
        <TextArea
          label="Message to the tenants"
          name="notice_message"
          value={message}
          onChange={(v) => onChange({ message: v })}
          maxLength={MAX_MESSAGE}
          hint={MESSAGE_HINT}
          rows={4}
          error={errors.notice_message}
        />
      )}
    </>
  );
}

export function visitProblems(v: { date: string; from: string; to: string; message: string }): Problems {
  return {
    planned_on: v.date ? undefined : "Choose a date",
    time_from: windowProblem(v.from, v.to),
    notice_message: tooLong(v.message, MAX_MESSAGE, "Enter up to 2,000 characters"),
  };
}

function ScheduleForm() {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [params] = useSearchParams();
  const [search, setSearch] = useState("");
  const [picked, setPicked] = useState(params.get("property") ?? "");
  const [purpose, setPurpose] = useState("routine");
  const [label, setLabel] = useState("");
  const [visit, setVisit] = useState({ date: "", from: "", to: "", message: "" });
  const [comments, setComments] = useState<boolean | null>(null);
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const { chosen: propertyId, options: propertyOptions } = usePropertyChoice(search.trim(), picked);
  const tenancy = useTenancyChoice(propertyId, params.get("tenancy"));
  const { tenancyId, untold, nobody } = tenancy;
  const last = useQuery({
    queryKey: [...inspectionKey("new"), "last-message"],
    gcTime: 0, // Each visit to the form prefills from the newest message, never a cached one.
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/last-message")),
  });
  const prefilled = useRef(false);
  useEffect(() => {
    if (!prefilled.current && last.data) {
      prefilled.current = true;
      setVisit((v) => (v.message ? v : { ...v, message: last.data.notice_message }));
    }
  }, [last.data]);
  const past = visit.date !== "" && visit.date < todayIso();
  const commentsOn = comments ?? MOVES.has(purpose);
  const message = past || !tenancyId ? "" : visit.message;
  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections", {
          body: {
            property_id: propertyId,
            tenancy_id: tenancyId || null,
            purpose,
            purpose_label: purpose === "other" ? label : "",
            planned_on: visit.date,
            time_from: visit.from || null,
            time_to: visit.to || null,
            notice_message: message,
            tenant_comments_enabled: commentsOn,
            request_note: "",
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh();
      navigate(`/inspections/${out.id}`);
    },
    onError: () => setAttempt((n) => n + 1),
  });
  const errors = { ...fieldErrors(submit.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  const check = () => {
    const found: Problems = {
      property_id: propertyId ? undefined : "Choose a property",
      tenancy_id: MOVES.has(purpose) && !tenancyId ? "Choose an active tenancy for this inspection" : undefined,
      purpose_label:
        purpose === "other" && (label.trim() === "" || label.trim().length > MAX_LABEL) ? "Say what this inspection is for in up to 80 characters" : undefined,
      ...visitProblems({ ...visit, message }),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  const title = past ? "Record an inspection that has already taken place" : "Schedule an inspection";
  return (
    <div className="space-y-4">
      <PageHeader title={title} back="/inspections" />
      <LeaveGuard status={submit.status}>
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <TextField label="Search by address" name="property-search" value={search} onChange={setSearch} />
        <SelectField
          label="Property"
          name="property_id"
          value={propertyId}
          onChange={(v) => {
            setPicked(v);
            tenancy.reset();
          }}
          options={propertyOptions}
          error={errors.property_id}
          required
        />
        <SelectField
          label={MOVES.has(purpose) ? "Tenancy" : "Tenancy (optional)"}
          name="tenancy_id"
          value={tenancyId}
          onChange={tenancy.setTenancyId}
          options={tenancy.options}
          error={errors.tenancy_id}
        />
        <SelectField label="Purpose" name="purpose" value={purpose} onChange={setPurpose} options={options(PURPOSES)} error={errors.purpose} required />
        {purpose === "other" && (
          <TextField label="What is it for?" name="purpose_label" value={label} onChange={setLabel} maxLength={MAX_LABEL} error={errors.purpose_label} required />
        )}
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={past} untold={untold} nobody={nobody} />
        <CheckboxField label="Allow tenants to comment on reports" name="tenant_comments_enabled" checked={commentsOn} onChange={setComments} />
        {!past && (
          <p role="note" className="rounded-xl bg-surface p-3 text-sm text-body">
            {NOTICE_NOTE}
          </p>
        )}
        <FormError error={submit.error} fallback="Could not save the inspection" />
        <Button type="submit" loading={submit.isPending}>
          {past ? "Record inspection" : "Propose visit"}
        </Button>
      </form>
      </LeaveGuard>
    </div>
  );
}

function ScheduleRequest({ id }: { id: string }) {
  const request = useQuery({
    queryKey: inspectionKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/inspections/{inspection_id}", { params: { path: { inspection_id: id } } })),
  });
  // A cached copy may still say "requested": wait for this visit's own read.
  if (request.isPending || !request.isFetchedAfterMount) return <Spinner />;
  if (request.error) return <LoadError error={request.error} thing="inspection" onRetry={() => void request.refetch()} />;
  // Anything else would reschedule a visit with an empty message.
  if (request.data.status !== "requested") return <Navigate to={`/inspections/${id}`} replace />;
  return <ScheduleRequestForm inspection={request.data} />;
}

function ScheduleRequestForm({ inspection }: { inspection: Inspection }) {
  const navigate = useNavigate();
  const refresh = useRefreshInspections();
  const [visit, setVisit] = useState({ date: inspection.request?.preferred_on ?? "", from: "", to: "", message: "" });
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  // The tenants hear of the visit only through a tenancy.
  const untold = !inspection.tenancy_id;
  const message = untold ? "" : visit.message;
  const schedule = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections/{inspection_id}/schedule", {
          params: { path: { inspection_id: inspection.id } },
          body: { planned_on: visit.date, time_from: visit.from || null, time_to: visit.to || null, notice_message: message },
        }),
      ),
    onSuccess: async () => {
      await refresh(inspection.id);
      navigate(`/inspections/${inspection.id}`, { replace: true });
    },
    onError: () => setAttempt((n) => n + 1),
  });
  const errors = { ...fieldErrors(schedule.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  return (
    <div className="space-y-4">
      <PageHeader title="Schedule requested inspection" back={`/inspections/${inspection.id}`} />
      <Card>
        <p className="text-sm font-semibold text-navy">{inspection.address}</p>
        <p className="text-sm text-body">{`${inspection.reference} · ${purposeText(inspection.purpose, inspection.purpose_label)}`}</p>
        {inspection.request && (
          <p className="mt-2 text-sm text-body">
            {`Requested by ${inspection.request.requested_by_name}`}
            {inspection.request.preferred_on ? `, preferred date ${formatDate(inspection.request.preferred_on)}` : ""}
          </p>
        )}
      </Card>
      <LeaveGuard status={schedule.status}>
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          const found = visitProblems({ ...visit, message });
          if (visit.date && visit.date < todayIso()) found.planned_on = "This visit date has passed";
          setProblems(found);
          if (Object.values(found).every((v) => !v)) schedule.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <VisitFields date={visit.date} from={visit.from} to={visit.to} message={visit.message} onChange={(c) => setVisit((v) => ({ ...v, ...c }))} errors={errors} past={false} untold={untold} />
        <p role="note" className="rounded-xl bg-surface p-3 text-sm text-body">
          {NOTICE_NOTE}
        </p>
        <FormError error={schedule.error} fallback="Could not schedule the inspection" />
        <Button type="submit" loading={schedule.isPending}>
          Propose visit
        </Button>
      </form>
      </LeaveGuard>
    </div>
  );
}

function RequestForm() {
  const selfManaged = useSelfManaged();
  const refresh = useRefreshInspections();
  const [params] = useSearchParams();
  const [picked, setPicked] = useState(params.get("property") ?? "");
  const [purpose, setPurpose] = useState("routine");
  const [label, setLabel] = useState("");
  const [preferred, setPreferred] = useState("");
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Problems>({});
  const [attempt, setAttempt] = useState(0);
  const [sent, setSent] = useState<{ inspection: Inspection; told: boolean } | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const { chosen: propertyId, options: propertyOptions } = usePropertyChoice("", picked);
  const tenancy = useTenancyChoice(propertyId, null);
  const { tenancyId } = tenancy;
  // The tenants hear of the visit only through a tenancy.
  const arranges = (told: boolean) => `${agentWord(selfManaged, true)} will arrange the visit${told ? " and contact the tenants" : ""}.`;
  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/inspections", {
          body: {
            property_id: propertyId,
            tenancy_id: tenancyId || null,
            purpose,
            purpose_label: purpose === "other" ? label : "",
            preferred_on: preferred || null,
            request_note: note,
            notice_message: "",
          },
        }),
      ),
    onSuccess: async (out) => {
      await refresh();
      setSent({ inspection: out, told: tenancyId !== "" });
    },
    onError: () => setAttempt((n) => n + 1),
  });
  if (sent) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Request ${sent.inspection.reference} sent`} />
        <Card>
          <p role="status" className="text-sm text-body">
            {arranges(sent.told)}
          </p>
          <Link to={`/inspections/${sent.inspection.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
            View request
          </Link>
        </Card>
      </div>
    );
  }
  const errors = { ...fieldErrors(submit.error), ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Problems;
  const check = () => {
    const found: Problems = {
      property_id: propertyId ? undefined : "Choose a property",
      purpose_label:
        purpose === "other" && (label.trim() === "" || label.trim().length > MAX_LABEL) ? "Say what this inspection is for in up to 80 characters" : undefined,
      preferred_on: preferred && preferred < todayIso() ? "Choose today or a later date" : undefined,
      request_note: tooLong(note, MAX_NOTE, "Enter up to 1,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  return (
    <div className="space-y-4">
      <PageHeader title="Request an inspection" back="/inspections" />
      <LeaveGuard status={submit.status}>
      <form
        ref={form}
        noValidate
        className="space-y-4 rounded-card border border-line bg-white p-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (check()) submit.mutate();
          else setAttempt((n) => n + 1);
        }}
      >
        <SelectField
          label="Property"
          name="property_id"
          value={propertyId}
          onChange={(v) => {
            setPicked(v);
            tenancy.reset();
          }}
          options={propertyOptions}
          error={errors.property_id}
          required
        />
        <SelectField label="Tenancy (optional)" name="tenancy_id" value={tenancyId} onChange={tenancy.setTenancyId} options={tenancy.options} error={errors.tenancy_id} />
        {tenancy.untold && (
          <p role="note" className="text-sm text-body">
            {UNTOLD}
          </p>
        )}
        <SelectField label="Purpose" name="purpose" value={purpose} onChange={setPurpose} options={options(REQUEST_PURPOSES)} error={errors.purpose} required />
        {purpose === "other" && (
          <TextField label="What is it for?" name="purpose_label" value={label} onChange={setLabel} maxLength={MAX_LABEL} error={errors.purpose_label} required />
        )}
        <DateField label="Preferred date (optional)" name="preferred_on" value={preferred} onChange={setPreferred} min={todayIso()} error={errors.preferred_on} />
        <TextArea label={`Note for ${agentWord(selfManaged)} (optional)`} name="request_note" value={note} onChange={setNote} maxLength={MAX_NOTE} rows={3} error={errors.request_note} />
        <p role="note" className="text-sm text-body">
          {arranges(tenancyId !== "")}
        </p>
        <FormError error={submit.error} fallback="Could not send the request" />
        <Button type="submit" loading={submit.isPending}>
          Send request
        </Button>
      </form>
      </LeaveGuard>
    </div>
  );
}
