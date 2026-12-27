import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import { fieldErrors, unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { useSelfManaged } from "@/auth/workspace";
import { Button, Card, EmptyState, FormError, LeaveGuard, PageHeader, SelectField, Spinner, TextArea, TextField, useFocusFirstError } from "@/ui";
import { Forbidden } from "../Forbidden";
import { EvidenceUploader, blocking, readyIds, type Upload } from "../cases/EvidenceUploader";
import { ISSUE_CATEGORIES, MAX_TEXT, MAX_TITLE, options, textProblem } from "../cases/labels";
import { type Issue, useRefreshIssues } from "./queries";

const DESCRIPTION_HINT = "Say where it is, when it started and what you have noticed.";
const PHOTO_HINT = "Photos are stripped of location and camera details before they are stored.";

/** Report an issue (tenants) or record one (managing side), spec 8a, section 11. */
export function IssueNew() {
  const { can } = useAuth();
  if (!can("issues.report") && !can("issues.manage")) return <Forbidden />;
  return <IssueNewBody manage={can("issues.manage")} />;
}

function useTenantTenancies(enabled: boolean) {
  return useQuery({
    queryKey: ["tenancies", { status: "active", mine: true }],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/tenancies", { params: { query: { status: "active", limit: 25 } } }));
      return [...page.items].sort((a, b) => a.start_date.localeCompare(b.start_date));
    },
  });
}

function usePropertySearch(q: string, enabled: boolean) {
  return useQuery({
    queryKey: ["properties", "issue-target", q],
    enabled,
    queryFn: async () => {
      const page = unwrap(await api.GET("/api/v1/properties", { params: { query: { q: q || undefined, limit: 25 } } }));
      return page.items.map((p) => ({ value: p.id, label: `${p.address_line1}, ${p.town} ${p.postcode}` }));
    },
  });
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

function Confirmation({ issue }: { issue: Issue }) {
  const selfManaged = useSelfManaged();
  return (
    <div className="space-y-4">
      <PageHeader title={`Issue ${issue.reference} received`} />
      <Card>
        <p role="status" className="text-sm text-body">
          {selfManaged ? "We have let the owner know." : "We have let your agent know."} You can follow its progress here.
        </p>
        <Link to={`/issues/${issue.id}`} className="mt-3 inline-flex h-11 items-center text-sm font-semibold text-primary">
          View issue
        </Link>
      </Card>
    </div>
  );
}

function IssueNewBody({ manage }: { manage: boolean }) {
  const selfManaged = useSelfManaged();
  const navigate = useNavigate();
  const refresh = useRefreshIssues();
  const [params] = useSearchParams();
  const [tenancyId, setTenancyId] = useState(params.get("tenancy") ?? "");
  const [propertyId, setPropertyId] = useState(params.get("property") ?? "");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [problems, setProblems] = useState<Record<string, string | undefined>>({});
  const [attempt, setAttempt] = useState(0);
  const [created, setCreated] = useState<Issue | null>(null);
  const form = useRef<HTMLFormElement>(null);
  useFocusFirstError(form, attempt);

  const tenancies = useTenantTenancies(!manage);
  const properties = usePropertySearch(search.trim(), manage);
  const propertyTenancies = usePropertyTenancies(manage ? propertyId : "");
  const ownTenancy = tenancyId || tenancies.data?.[0]?.id || "";
  const target = manage ? { property_id: propertyId || undefined, tenancy_id: tenancyId || undefined } : { tenancy_id: ownTenancy || undefined };
  const hasTarget = manage ? propertyId !== "" : ownTenancy !== "";

  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST("/api/v1/issues", {
          body: { ...target, category, title, description, file_ids: readyIds(uploads) },
        }),
      ),
    onSuccess: async (issue) => {
      await refresh();
      if (manage) navigate(`/issues/${issue.id}`);
      else setCreated(issue);
    },
    onError: () => setAttempt((n) => n + 1),
  });

  if (created) return <Confirmation issue={created} />;
  if (!manage && tenancies.isPending) return <Spinner />;
  if (!manage && (tenancies.data ?? []).length === 0) {
    return (
      <div className="space-y-4">
        <PageHeader title="Report an issue" back="/issues" />
        <EmptyState title="You don't have an active tenancy" text="You can report an issue while your tenancy is active." />
      </div>
    );
  }

  const server = fieldErrors(submit.error);
  const errors = { ...server, ...Object.fromEntries(Object.entries(problems).filter(([, v]) => v)) } as Record<string, string | undefined>;
  const check = () => {
    const found = {
      property_id: manage && !propertyId ? "Choose a property" : undefined,
      category: category ? undefined : "Choose a category",
      title: textProblem(title, MAX_TITLE, "Enter a short summary of up to 120 characters"),
      description: textProblem(description, MAX_TEXT, "Describe the problem in up to 5,000 characters"),
    };
    setProblems(found);
    return Object.values(found).every((v) => !v);
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Report an issue" back="/issues" />
      {!manage && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          {selfManaged ? "Your owner arranges any repair." : "Your agent arranges any repair."} This app records your report and their updates.
        </div>
      )}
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
        {!manage && (tenancies.data ?? []).length > 1 && (
          <SelectField
            label="Tenancy"
            name="tenancy_id"
            value={ownTenancy}
            onChange={setTenancyId}
            options={(tenancies.data ?? []).map((t) => ({ value: t.id, label: t.property_address }))}
            error={errors.tenancy_id}
          />
        )}
        {!manage && (tenancies.data ?? []).length === 1 && errors.tenancy_id && (
          <p role="alert" className="text-sm text-red-700">{errors.tenancy_id}</p>
        )}
        {manage && (
          <>
            <TextField label="Search by address" name="property-search" value={search} onChange={setSearch} />
            <SelectField
              label="Property"
              name="property_id"
              value={propertyId}
              onChange={(v) => {
                setPropertyId(v);
                setTenancyId("");
              }}
              options={[{ value: "", label: properties.isPending ? "Loading properties" : "Select a property" }, ...(properties.data ?? [])]}
              error={errors.property_id}
              required
            />
            <SelectField
              label="Tenancy (optional)"
              name="tenancy_id"
              value={tenancyId}
              onChange={setTenancyId}
              options={[{ value: "", label: "No tenancy" }, ...(propertyTenancies.data ?? [])]}
              error={errors.tenancy_id}
            />
          </>
        )}
        <SelectField
          label="Category"
          name="category"
          value={category}
          onChange={setCategory}
          options={[{ value: "", label: "Select a category" }, ...options(ISSUE_CATEGORIES)]}
          error={errors.category}
          required
        />
        <TextField label="Short summary" name="title" value={title} onChange={setTitle} maxLength={MAX_TITLE} error={errors.title} required />
        <TextArea
          label="What is the problem?"
          name="description"
          value={description}
          onChange={setDescription}
          maxLength={MAX_TEXT}
          hint={DESCRIPTION_HINT}
          rows={5}
          error={errors.description}
          required
        />
        <div>
          <p className="text-sm font-semibold text-navy">Photos or files</p>
          <EvidenceUploader
            label="Add photos or files"
            hint={hasTarget ? PHOTO_HINT : `${PHOTO_HINT} Choose a property first.`}
            uploads={uploads}
            onChange={setUploads}
            disabled={!hasTarget}
            presign={async (file) =>
              unwrap(await api.POST("/api/v1/issues/files/presign", { body: { ...target, filename: file.name, size_bytes: file.size } }))
            }
          />
          {errors.file_ids && <p role="alert" className="text-sm text-red-700">{errors.file_ids}</p>}
        </div>
        <FormError error={submit.error} fallback="Could not submit the issue" />
        {blocking(uploads) && (
          <p id="issue-files-hint" className="text-sm text-body">
            Wait for your files to finish uploading, or remove any that failed, before you submit.
          </p>
        )}
        <Button type="submit" loading={submit.isPending} disabled={blocking(uploads)} aria-describedby={blocking(uploads) ? "issue-files-hint" : undefined}>
          Submit issue
        </Button>
      </form>
      </LeaveGuard>
    </div>
  );
}
