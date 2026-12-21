import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/api/client";
import { unwrap } from "@/api/errors";
import type { components } from "@/api/schema";
import { formatDate } from "@/lib/format";
import { Badge, Button } from "@/ui";
import { SEVERITIES } from "./labels";
import { NoteDialog } from "./NoteDialog";

export type FollowUp = components["schemas"]["FollowUpOut"];

function FollowUpRow({ item, manage, showInspection, onDone }: { item: FollowUp; manage: boolean; showInspection: boolean; onDone: () => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const done = useMutation({
    mutationFn: async (note: string) =>
      unwrap(await api.POST("/api/v1/inspection-follow-ups/{follow_up_id}/done", { params: { path: { follow_up_id: item.id } }, body: { note } })),
    onSuccess: async () => {
      setOpen(false);
      await onDone();
    },
  });
  const [severity, tone] = SEVERITIES[item.severity ?? ""] ?? ["", "gray"];
  return (
    <li className="space-y-1 py-3 text-sm">
      <p className="font-semibold text-navy">{`${item.room_name}: ${item.observation_text}`}</p>
      {showInspection && <p className="text-xs text-body">{`${item.inspection_reference} · ${item.address}`}</p>}
      <p className="flex flex-wrap items-center gap-2 text-xs text-body">
        {severity && <Badge tone={tone}>{severity}</Badge>}
        <span>{`Raised in version ${item.raised_in_version}`}</span>
        {!item.in_latest_version && <span>Not in the latest version</span>}
        <Badge tone={item.status === "done" ? "green" : "amber"}>{item.status === "done" ? "Done" : "Open"}</Badge>
      </p>
      {item.status === "done" && (
        <p className="text-xs text-body">
          {`Done${item.done_by_name ? ` by ${item.done_by_name}` : ""}${item.done_at ? ` on ${formatDate(item.done_at)}` : ""}`}
          {item.done_note ? `: ${item.done_note}` : ""}
        </p>
      )}
      {item.issue && <p className="text-xs text-body">{`Issue ${item.issue.reference}: ${item.issue.status}`}</p>}
      {manage && item.status === "open" && (
        <Button variant="secondary" onClick={() => setOpen(true)} aria-label={`Mark as done: ${item.room_name}`}>
          Mark as done
        </Button>
      )}
      {open && (
        <NoteDialog
          title="Mark as done"
          label="What was done? (optional)"
          submitLabel="Mark as done"
          field="note"
          required={false}
          saving={done.isPending}
          error={done.error}
          onSave={(note) => done.mutate(note)}
          onClose={() => {
            setOpen(false);
            done.reset();
          }}
        />
      )}
    </li>
  );
}

/** Follow-up actions from flagged observations (spec 7.5): read only for landlords. */
export function FollowUpList({ items, manage, showInspection = false, onDone }: { items: FollowUp[]; manage: boolean; showInspection?: boolean; onDone: () => Promise<void> }) {
  if (items.length === 0) return <p className="text-sm text-body">No follow-ups</p>;
  return (
    <ul aria-label="Follow-ups" className="divide-y divide-surface">
      {items.map((f) => (
        <FollowUpRow key={f.id} item={f} manage={manage} showInspection={showInspection} onDone={onDone} />
      ))}
    </ul>
  );
}
