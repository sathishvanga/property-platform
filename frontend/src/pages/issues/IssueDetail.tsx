import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type RefObject } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import { useAuth } from "@/auth/AuthProvider";
import { formatDate } from "@/lib/format";
import { Badge, Button, Card, LoadError, PageHeader, Spinner, TAP_TARGET } from "@/ui";
import { ChoiceDialog } from "../cases/ChoiceDialog";
import { FileGallery } from "../cases/FileGallery";
import { ISSUE_CATEGORIES, PRIORITIES, options } from "../cases/labels";
import { TextDialog } from "../cases/TextDialog";
import { IssueComposer } from "./IssueComposer";
import { IssueStatusBadge } from "./IssuesList";
import { IssueTimeline } from "./IssueTimeline";
import { issueKey, type Issue, useRefreshIssues } from "./queries";

const UNASSIGNED = "";

function useIssue(id: string) {
  return useQuery({
    queryKey: issueKey(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/issues/{issue_id}", { params: { path: { issue_id: id } } })),
  });
}

function useHandlers(enabled: boolean) {
  return useQuery({
    queryKey: ["handlers", "issues"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/handlers", { params: { query: { for: "issues" } } })),
  });
}

function usePatch(issue: Issue, done: () => void) {
  const refresh = useRefreshIssues();
  return useMutation({
    mutationFn: async (body: { priority?: Issue["priority"]; handler_user_id?: string | null }) =>
      unwrap(await api.PATCH("/api/v1/issues/{issue_id}", { params: { path: { issue_id: issue.id } }, body })),
    onSuccess: async () => {
      done();
      await refresh(issue.id);
    },
  });
}

function Header({ issue, manage, statusRef }: { issue: Issue; manage: boolean; statusRef: RefObject<HTMLDivElement> }) {
  const { can } = useAuth();
  const [editing, setEditing] = useState<"handler" | "priority" | null>(null);
  const handlers = useHandlers(manage && editing === "handler");
  const patch = usePatch(issue, () => setEditing(null));
  // issues.report is held by tenants only (migration 0017), so it identifies the tenant audience by design.
  const tenant = can("issues.report");
  const close = () => {
    setEditing(null);
    patch.reset();
  };
  return (
    <Card>
      <div ref={statusRef} tabIndex={-1} role="status" className="flex flex-wrap items-center gap-2 outline-none">
        <IssueStatusBadge status={issue.status} />
        {!tenant && <Badge tone={issue.priority === "urgent" || issue.priority === "high" ? "red" : "gray"}>{`${PRIORITIES[issue.priority]} priority`}</Badge>}
        <Badge tone="gray">{ISSUE_CATEGORIES[issue.category] ?? issue.category}</Badge>
      </div>
      <dl className="mt-3 space-y-1 text-sm text-body">
        <div>
          <dt className="sr-only">Address</dt>
          <dd className="font-semibold text-navy">{issue.address}</dd>
        </div>
        {issue.tenancy_id && !tenant && (
          <div>
            <dt className="sr-only">Tenancy</dt>
            <dd>
              <Link className={`${TAP_TARGET} font-semibold text-primary`} to={`/tenancies/${issue.tenancy_id}`}>
                View tenancy
              </Link>
            </dd>
          </div>
        )}
        <div>
          <dt className="sr-only">Reported</dt>
          <dd>{`Reported by ${issue.reported_by.is_me ? "you" : issue.reported_by.name} (${issue.reported_by.role_label}) on ${formatDate(issue.reported_at)}`}</dd>
        </div>
        {manage && (
          <div className="flex items-center gap-2">
            <dt className="sr-only">Handler</dt>
            <dd>{issue.handler_name ? `Handler: ${issue.handler_name}` : "Unassigned"}</dd>
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change handler" onClick={() => setEditing("handler")}>
              Change
            </button>
          </div>
        )}
        {issue.can_update && (
          <div className="flex items-center gap-2">
            <dt className="sr-only">Priority</dt>
            <dd>{`Priority: ${PRIORITIES[issue.priority]}`}</dd>
            <button type="button" className="min-h-11 text-sm font-semibold text-primary" aria-label="Change priority" onClick={() => setEditing("priority")}>
              Change
            </button>
          </div>
        )}
      </dl>
      {editing === "handler" &&
        (handlers.isPending ? (
          <Spinner />
        ) : (
          <ChoiceDialog
            title="Change handler"
            label="Handler"
            initial={issue.handler_user_id ?? UNASSIGNED}
            options={[{ value: UNASSIGNED, label: "Unassigned" }, ...(handlers.data ?? []).map((h) => ({ value: h.user_id, label: h.name }))]}
            saving={patch.isPending}
            error={patch.error ?? handlers.error}
            onSave={(v) => patch.mutate({ handler_user_id: v || null })}
            onClose={close}
          />
        ))}
      {editing === "priority" && (
        <ChoiceDialog
          title="Change priority"
          label="Priority"
          initial={issue.priority}
          options={options(PRIORITIES)}
          saving={patch.isPending}
          error={patch.error}
          onSave={(v) => patch.mutate({ priority: v as Issue["priority"] })}
          onClose={close}
        />
      )}
    </Card>
  );
}

function Reopen({ issue, onDone }: { issue: Issue; onDone: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const reopen = useMutation({
    mutationFn: async (reason: string) =>
      unwrap(await api.POST("/api/v1/issues/{issue_id}/reopen", { params: { path: { issue_id: issue.id } }, body: { reason, file_ids: [] } })),
    onSuccess: async () => {
      setOpen(false);
      await onDone();
    },
  });
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>
        Report that this is not fixed
      </Button>
      {open && (
        <TextDialog
          title="Report that this is not fixed"
          label="What is still wrong?"
          submitLabel="Reopen issue"
          field="reason"
          saving={reopen.isPending}
          error={reopen.error}
          onSave={(reason) => reopen.mutate(reason)}
          onClose={() => {
            setOpen(false);
            reopen.reset();
          }}
        />
      )}
    </>
  );
}

/** One issue (spec 8a, section 11): header, description and files, the timeline oldest to newest,
 * and the composer or the reopen action for the people who may use them. */
export function IssueDetail() {
  const { issueId = "" } = useParams();
  const { can } = useAuth();
  const issue = useIssue(issueId);
  const refresh = useRefreshIssues();
  const updates = useInfiniteQuery({
    queryKey: [...issueKey(issueId), "updates"],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET("/api/v1/issues/{issue_id}/updates", {
          params: { path: { issue_id: issueId }, query: { cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  const statusRef = useRef<HTMLDivElement>(null);
  const status = issue.data?.status;
  const previous = useRef(status);
  // A post that resolves the issue unmounts the composer and drops focus: put it at the status.
  // A change that leaves focus where it is (a background refetch, a post that keeps the composer) is left alone.
  useEffect(() => {
    const lost = !document.activeElement || document.activeElement === document.body;
    if (previous.current !== undefined && status !== previous.current && lost) statusRef.current?.focus();
    previous.current = status;
  }, [status]);
  if (issue.isPending) return <Spinner />;
  if (issue.error) return <LoadError error={issue.error} thing="issue" onRetry={() => void issue.refetch()} />;
  const i = issue.data;
  const manage = can("issues.manage");
  // issues.report is held by tenants only (migration 0017), so it identifies the tenant audience by design.
  const tenant = can("issues.report");
  const ended = tenant && i.tenancy_status !== null && i.tenancy_status !== "active";
  const after = async () => {
    await refresh(i.id);
  };
  return (
    <div className="space-y-4">
      <PageHeader title={`${i.reference} · ${i.title}`} back="/issues" />
      <Header issue={i} manage={manage} statusRef={statusRef} />
      <Card title="Description">
        <p className="whitespace-pre-wrap break-words text-sm text-navy">{i.description}</p>
        <div className="mt-3">
          <FileGallery files={i.files} label="Issue files" />
        </div>
      </Card>
      {ended && (
        <div role="note" className="rounded-card border border-line bg-surface p-4 text-sm text-body">
          This tenancy has ended. You can still read this issue.
        </div>
      )}
      {updates.isPending ? (
        <Spinner />
      ) : updates.error ? (
        <LoadError error={updates.error} thing="timeline" onRetry={() => void updates.refetch()} />
      ) : (
        <IssueTimeline updates={(updates.data?.pages ?? []).flatMap((p) => p.items)} />
      )}
      {updates.hasNextPage && (
        <Button variant="secondary" className="w-full" loading={updates.isFetchingNextPage} onClick={() => void updates.fetchNextPage()}>
          Load more
        </Button>
      )}
      {i.can_reopen && <Reopen issue={i} onDone={after} />}
      {i.can_update && !tenant && (
        <p role="note" className="text-sm text-body">
          Arrange any repair yourself outside the app, then record progress here.
        </p>
      )}
      {(i.can_update || i.can_comment) && i.status !== "resolved" && <IssueComposer issue={i} onPosted={after} />}
    </div>
  );
}
