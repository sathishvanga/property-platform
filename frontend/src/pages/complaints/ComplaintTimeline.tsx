import { formatDate, formatDateTime } from "@/lib/format";
import { FileGallery } from "../cases/FileGallery";
import { OUTCOMES, complaintStatusLabel } from "../cases/labels";
import type { ComplaintUpdate } from "./queries";

export function complaintHeadline(u: ComplaintUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  switch (u.kind) {
    case "submitted":
      return `${who} made this complaint`;
    case "response":
      return `${who} responded`;
    case "internal_note":
      return `${who} added an internal note`;
    case "status_change":
      return `${who} changed the status to ${complaintStatusLabel(u.to_status ?? "")}`;
    case "handler_change":
      return u.handler_name ? `${who} assigned this to ${u.handler_name}` : `${who} removed the handler`;
    case "deadline_change":
      return u.response_due_on ? `${who} set the response deadline to ${formatDate(u.response_due_on)}` : `${who} removed the response deadline`;
    case "closed":
      return `${who} closed this complaint: ${OUTCOMES[u.outcome ?? ""] ?? u.outcome}`;
    default:
      return who;
  }
}

/** Oldest to newest; internal entries on a tinted background, labelled for the managing side. */
export function ComplaintTimeline({ updates }: { updates: ComplaintUpdate[] }) {
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => {
        const internal = u.visibility === "internal";
        return (
          <li key={u.id} aria-label={complaintHeadline(u)} className={`space-y-2 rounded-card border p-3 ${internal ? "border-amber-200 bg-amber-50" : "border-line bg-white"}`}>
            {internal && <p className="text-xs font-semibold text-warning">Internal note: not visible to the tenant</p>}
            <p className="text-xs text-body">
              <span className="font-semibold text-navy">{complaintHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
            </p>
            {u.blanked ? (
              <p className="text-sm italic text-body">This update was removed under the retention policy.</p>
            ) : (
              u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
            )}
            <FileGallery files={u.files} label="Update files" />
          </li>
        );
      })}
    </ol>
  );
}
