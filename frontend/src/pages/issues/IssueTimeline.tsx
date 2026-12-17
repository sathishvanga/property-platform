import { formatDateTime } from "@/lib/format";
import { FileGallery } from "../cases/FileGallery";
import { PRIORITIES, issueStatusLabel } from "../cases/labels";
import type { IssueUpdate } from "./queries";

/** The headline of one timeline entry: "Sam Patel changed the status to In progress". */
export function updateHeadline(u: IssueUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  switch (u.kind) {
    case "reported":
      return `${who} reported this issue`;
    case "status_change":
      return `${who} changed the status to ${issueStatusLabel(u.to_status ?? "")}`;
    case "priority_change":
      return `${who} changed the priority to ${PRIORITIES[u.priority ?? ""] ?? u.priority}`;
    case "handler_change":
      return u.handler_name ? `${who} assigned this to ${u.handler_name}` : `${who} removed the handler`;
    default:
      return who;
  }
}

/** Oldest to newest: comments, status, priority and handler changes, each with its files. */
export function IssueTimeline({ updates }: { updates: IssueUpdate[] }) {
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => (
        <li key={u.id} aria-label={updateHeadline(u)} className="space-y-2 rounded-card border border-line bg-white p-3">
          <p className="text-xs text-body">
            <span className="font-semibold text-navy">{updateHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
          </p>
          {u.blanked ? (
            <p className="text-sm italic text-body">This update was removed under the retention policy.</p>
          ) : (
            u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
          )}
          <FileGallery files={u.files} label="Update files" />
        </li>
      ))}
    </ol>
  );
}
