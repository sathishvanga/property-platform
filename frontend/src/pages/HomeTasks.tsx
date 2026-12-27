import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import { errorText, unwrap } from "@/api/errors";
import { formatDate, todayIso } from "@/lib/format";
import { Button, Card, Spinner } from "@/ui";

/** What the person can act on now, soonest first, each with one button to the place to do it. */
export function HomeTasks() {
  const tasks = useQuery({
    queryKey: ["home-tasks"],
    staleTime: 0,
    refetchOnMount: "always",
    queryFn: async () => unwrap(await api.GET("/api/v1/home/tasks")),
  });
  const today = todayIso();
  // The column of days is there only when a task has one.
  const dated = tasks.data?.items.some((t) => t.due_on || t.overdue);
  return (
    <Card title="Needs doing">
      {tasks.isPending ? (
        <Spinner />
      ) : !tasks.data ? (
        <div className="space-y-3">
          <p role="alert" className="text-sm text-body">{errorText(tasks.error, "Couldn't load what needs doing.")}</p>
          <Button variant="secondary" onClick={() => void tasks.refetch()}>Retry</Button>
        </div>
      ) : tasks.data.items.length === 0 ? (
        <p className="text-sm text-body">Nothing needs doing right now.</p>
      ) : (
        <>
          <ul className="divide-y divide-surface">
            {tasks.data.items.map((t) => {
              const titleId = `task-${t.key}`;
              const when = t.overdue ? "Overdue" : t.due_on === today ? "Today" : t.due_on ? formatDate(t.due_on) : null;
              return (
                <li key={t.key} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3 first:pt-0 last:pb-0 md:flex-nowrap">
                  <p className={`w-full text-sm font-semibold md:w-28 md:shrink-0 ${t.overdue ? "text-red-700" : "text-body"} ${when ? "" : dated ? "hidden md:block" : "hidden"}`}>{when}</p>
                  <div className="min-w-0 flex-1">
                    <p id={titleId} className="text-sm font-semibold text-navy">{t.title}</p>
                    {t.detail && <p className="text-sm text-body">{t.detail}</p>}
                  </div>
                  <Link to={t.link} aria-describedby={titleId} className="inline-flex h-11 shrink-0 items-center rounded-xl border border-line bg-white px-4 text-sm font-semibold text-navy hover:bg-surface">
                    {t.action}
                  </Link>
                </li>
              );
            })}
          </ul>
          {tasks.data.more > 0 && <p className="mt-3 text-sm text-body">{`And ${tasks.data.more} more, in the lists in the menu.`}</p>}
        </>
      )}
    </Card>
  );
}
