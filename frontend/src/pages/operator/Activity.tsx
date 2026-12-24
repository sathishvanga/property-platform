import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "@/auth/AuthProvider";
import { formatDateTime } from "@/lib/format";
import { label, REPORT_REASON_LABELS } from "@/lib/labels";
import { pageFrom, useLastPage } from "@/lib/useLastPage";
import { Card, EmptyState, LoadError, PageHeader, Pager, SelectField, Spinner, TAP_TARGET } from "@/ui";
import { NotFound } from "../NotFound";
import { ACTION_LABELS } from "./labels";
import { useActivity, useOperators, type ActivityFilters, type ActivityItem } from "./queries";

const ACTION_FILTER = [{ value: "", label: "All actions" }, ...Object.entries(ACTION_LABELS).map(([value, label]) => ({ value, label }))];
const TARGET_LINK = `${TAP_TARGET} font-semibold text-primary underline decoration-primary/40 underline-offset-2 hover:decoration-primary`;
/** Read by a screen reader and found in the row's text, not drawn: the columns say it to the eye. */
const Dash = () => <span className="sr-only"> - </span>;

/** One action as one line: "{date and time} - {operator} - {action} - {target} - {reason}",
 * a part left out when there is none (spec 9.10). On a wide screen the first two are columns. */
function ActivityRow({ item, target }: { item: ActivityItem; target: ReactNode }) {
  return (
    <li className="grid gap-x-4 gap-y-0.5 px-1 py-3 text-sm md:grid-cols-[9.5rem_10rem_1fr]">
      <span className="text-xs text-body md:pt-0.5">{formatDateTime(item.at)}</span>
      <span className="text-body">
        <Dash />
        {item.operator_name ?? "Command line"}
      </span>
      <span className="min-w-0 [overflow-wrap:anywhere]">
        <Dash />
        <span className="font-semibold text-navy">{ACTION_LABELS[item.action] ?? item.action}</span>
        {target && (
          <>
            {" - "}
            {target}
          </>
        )}
        {item.reason && (
          <>
            <Dash />
            {/* A take-down keeps its reason as one of the report reasons: its words, not its code. */}
            <span className="block text-body">{item.target_type === "listing" ? label(REPORT_REASON_LABELS, item.reason) : item.reason}</span>
          </>
        )}
      </span>
    </li>
  );
}

/** What operators did, newest first (spec 9.10, D37): the console's own record. */
export function Activity() {
  const { canOperate } = useAuth();
  const allowed = canOperate("platform.activity.view");
  const listsOperators = canOperate("platform.operators.manage");
  const [params, setParams] = useSearchParams();
  // Only an action this page knows is sent: an unknown one from an old or mistyped address would
  // be refused by the API with an error that Retry could never clear.
  const asked = params.get("action") ?? "";
  const action = ACTION_FILTER.some((o) => o.value === asked) ? asked : "";
  const operator = listsOperators ? (params.get("operator") ?? "") : "";
  const page = pageFrom(params);
  const filters: ActivityFilters = { ...(action ? { action } : {}), ...(operator ? { operator } : {}), page };
  const activity = useActivity(filters, allowed);
  const operators = useOperators(allowed && listsOperators);
  // Changing a filter starts again at the first page.
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace: true });
  };
  // A page past the end (an old address) goes to the last page, not to "No actions match".
  const goTo = (to: number) => set({ page: to > 1 ? String(to) : "" });
  const pastTheEnd = useLastPage(activity.data, !activity.isPlaceholderData, goTo);
  if (!allowed) return <NotFound />;

  const operatorOptions = [{ value: "", label: "All operators" }, ...(operators.data ?? []).map((o) => ({ value: o.user_id, label: o.full_name }))];
  // An operator who has since been removed can still be filtered by from a kept address.
  if (operator && operators.data && !operators.data.some((o) => o.user_id === operator)) operatorOptions.push({ value: operator, label: "No longer an operator" });

  const target = (item: ActivityItem): ReactNode => {
    if (!item.target_label) return null;
    if (item.target_type === "workspace" && item.target_id && canOperate("platform.workspaces.view")) {
      return <Link to={`/operator/workspaces/${item.target_id}`} className={TARGET_LINK}>{item.target_label}</Link>;
    }
    if (item.target_type === "listing" && item.target_id && canOperate("marketplace.listings.view")) {
      return <Link to={`/operator/listings/${item.target_id}`} className={TARGET_LINK}>{item.target_label}</Link>;
    }
    return <span>{item.target_label}</span>;
  };

  const data = activity.data;
  return (
    <div className="space-y-4">
      <PageHeader title="Operator activity" subtitle="What operators did, newest first" />
      <div className="grid gap-3 md:grid-cols-2 lg:max-w-2xl">
        <SelectField label="Action" name="action" value={action} onChange={(v) => set({ action: v, page: "" })} options={ACTION_FILTER} />
        {listsOperators && <SelectField label="Operator" name="operator" value={operator} onChange={(v) => set({ operator: v, page: "" })} options={operatorOptions} />}
      </div>
      {activity.isPending || pastTheEnd ? (
        <Spinner />
      ) : activity.error ? (
        <LoadError error={activity.error} thing="list" onRetry={() => void activity.refetch()} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState title="No actions match" text={action || operator ? "Try other filters." : undefined} />
      ) : (
        <>
          <p role="status" className="text-xs text-body">{data.total === 1 ? "1 action" : `${data.total} actions`}</p>
          <Card className="p-2 md:p-3">
            <ul aria-busy={activity.isPlaceholderData || undefined} className={`divide-y divide-surface ${activity.isPlaceholderData ? "opacity-60" : ""}`}>
              {data.items.map((item) => (
                <ActivityRow key={item.id} item={item} target={target(item)} />
              ))}
            </ul>
          </Card>
          <Pager page={data.page} totalPages={data.total_pages} onPage={goTo} />
        </>
      )}
    </div>
  );
}
