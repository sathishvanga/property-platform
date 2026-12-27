import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Card, DateField, EmptyState, FormError, LeaveGuard, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { MAX_TEXT, MAX_TITLE, complaintCategories, options, textProblem } from "../cases/labels";
import { type Complaint, useRefreshComplaints } from "./queries";

/** Make a complaint (tenants) or record one received another way (managing side), spec 8a, section 11. */
export function ComplaintNew() {
  const { can } = useAuth();
  if (!can("complaints.raise") && !can("complaints.manage")) return <Forbidden />;
  return <ComplaintNewBody manage={can("complaints.manage")} />;
}

/** Tenants raise complaints on an active tenancy; the managing side may record on an active or ended one. */
function useTenancies(manage: boolean) {
  return useQuery({
    queryKey: ["tenancies", { complaints: true, manage }],
    queryFn: async () => {
      const get = async (status: "active" | "ended") =>
        unwrap(await api.GET("/api/v1/tenancies", { params: { query: { status, limit: 100 } } })).items.map((t) => ({ ...t, ended: status === "ended" }));
      const [active, ended] = await Promise.all([get("active"), manage ? get("ended") : Promise.resolve([])]);
      const seen = new Set<string>();
      return [...active, ...ended].filter((t) => !seen.has(t.id) && !!seen.add(t.id)).sort((a, b) => a.start_date.localeCompare(b.start_date));
    },
  });
}

function useTenants(tenancyId: string, enabled: boolean) {
  return useQuery({
    queryKey: ["tenancy", tenancyId, "tenants"],
    enabled: enabled && tenancyId !== "",
    queryFn: async () => {
      const t = unwrap(await api.GET("/api/v1/tenancies/{tenancy_id}", { params: { path: { tenancy_id: tenancyId } } }));
      return t.tenants.flatMap((p) => (p.user_id && !p.pending_invite ? [{ value: p.user_id, label: p.full_name }] : []));
    },
  });
}

function ComplaintNewBody({ manage }: { manage: boolean }) {
  const selfManaged = useSelfManaged();
  const categories = complaintCategories(selfManaged);
  const navigate = useNavigate();
  const refresh = useRefreshComplaints();
  const [params] = useSearchParams();
  const [tenancyId, setTenancyId] = useState(params.get("tenancy") ?? "");
  const [complainant, setComplainant] = useState("");
  const [receivedOn, setReceivedOn] = useState("");
  const [category, setCategory] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const [attempt, setAttempt] = useState(0);
  const [created, setCreated] = useState<Complaint | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);
  const tenancies = useTenancies(manage);
  const chosen = tenancyId || (manage ? "" : tenancies.data?.[0]?.id ?? "");
  const tenants = useTenants(chosen, manage);

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/complaints", {
          body: {
            tenancy_id: chosen,
            category,
            title,
            description,
            file_ids: readyIds(uploads),
            ...(manage ? { complainant_user_id: complainant || null, received_on: receivedOn || null } : {}),
          },
        }),
      ),
    onSuccess: async (complaint) => {
      await refresh();
      if (manage) navigate(`/complaints/${complaint.id}`);
      else setCreated(complaint);
    },
    onError: () => setAttempt((n) => n + 1),
  });

  if (created) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Complaint ${created.reference} received`} />
        <Card>
          <p className="text-sm text-body">You will see updates here.</p>
          <Link to={`/complaints/${created.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
            View complaint
          </Link>
        </Card>
      </div>
    );
  }
  if (tenancies.isPending) return <Spinner />;
  if (!manage && (tenancies.data ?? []).length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="Make a complaint" back="/complaints" />
        <EmptyState title="You don't have an active tenancy" text="You can make a complaint while your tenancy is active." />
      </div>
    );
  }
  const server = fieldErrors(submit.error);
  const errors = { ...server, ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Record<string, string | undefined>;
  const check = () => {
    const found = {
      tenancy_id: chosen ? undefined : "Choose a tenancy",
      complainant_user_id: manage && !complainant ? "Choose a tenant of this tenancy" : undefined,
      category: category ? undefined : "Choose a category",
      title: textProblem(title, MAX_TITLE, "Enter a short summary of up to 120 characters"),
      description: textProblem(description, MAX_TEXT, "Describe the problem in up to 5,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };
  const tenancyOptions = (tenancies.data ?? []).map((t) => ({ value: t.id, label: t.ended ? `${t.property_address} (ended)` : t.property_address }));
  return (
    <div className="space-y-4">
      <PageHeader title="Make a complaint" back="/complaints" />
      <p className="text-sm text-body">
        Use this form for a formal complaint about how your tenancy is managed. To report something that needs repairing,{" "}
        <Link to="/issues/new" className="font-semibold text-primary">report an issue</Link> instead.
      </p>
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
        {(manage || tenancyOptions.length > 1) && (
          <SelectField
            label="Tenancy"
            name="tenancy_id"
            value={chosen}
            onChange={(v) => {
              setTenancyId(v);
              setComplainant("");
            }}
            options={manage ? [{ value: "", label: "Select a tenancy" }, ...tenancyOptions] : tenancyOptions}
            error={errors.tenancy_id}
            required
          />
        )}
        {!manage && tenancyOptions.length === 1 && errors.tenancy_id && <p role="alert" className="text-sm text-red-700">{errors.tenancy_id}</p>}
        {manage && (
          <>
            <SelectField
              label="Tenant"
              name="complainant_user_id"
              value={complainant}
              onChange={setComplainant}
              options={[{ value: "", label: "Select a tenant" }, ...(tenants.data ?? [])]}
              error={errors.complainant_user_id}
              required
            />
            <DateField label="Date received" name="received_on" value={receivedOn} onChange={setReceivedOn} hint="Leave empty for today." error={errors.received_on} />
          </>
        )}
        <SelectField
          label="Category"
          name="category"
          value={category}
          onChange={setCategory}
          options={[{ value: "", label: "Select a category" }, ...options(categories)]}
          error={errors.category}
          required
        />
        <TextField label="Short summary" name="title" value={title} onChange={setTitle} maxLength={MAX_TITLE} error={errors.title} required />
        <TextArea label="Your complaint" name="description" value={description} onChange={setDescription} maxLength={MAX_TEXT} rows={6} error={errors.description} required />
        <div>
          <p className="text-sm font-semibold text-navy">Supporting files</p>
          <EvidenceUploader
            label="Add supporting files"
            uploads={uploads}
            onChange={setUploads}
            disabled={!chosen}
            presign={async (file) =>
              unwrap(await api.POST("/api/v1/complaints/files/presign", { body: { tenancy_id: chosen, filename: file.name, size_bytes: file.size } }))
            }
          />
          {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
        </div>
        <FormError error={submit.error} fallback="Could not submit the complaint" />
        {blocking(uploads) && (
          <p id="complaint-files-hint" className="text-sm text-body">
            Wait for your files to finish uploading, or remove any that failed, before you submit.
          </p>
        )}
        <Button type="submit" loading={submit.isPending} disabled={blocking(uploads)} aria-describedby={blocking(uploads) ? "complaint-files-hint" : undefined}>
          Submit complaint
        </Button>
      </form>
      </LeaveGuard>
    </div>
  );
}
