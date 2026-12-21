import { formatDateTime } from "@/lib/format";
import { REPLIES, visitText } from "./labels";
import type { InspectionUpdate } from "./queries";

/** The headline of one entry: "Emma Carter proposed a visit for 20 Jan 2027, 10:00 to 12:00". */
export function updateHeadline(u: InspectionUpdate): string {
  const who = u.author.is_me ? "You" : u.author.name;
  const version = u.report_version ?? "";
  switch (u.kind) {
    case "requested":
      return `${who} requested this inspection`;
    case "scheduled":
      return `${who} proposed a visit for ${visitText(u)}`;
    case "rescheduled":
      return `${who} changed the proposed visit to ${visitText(u)}`;
    case "response":
      return `${who} replied: ${REPLIES[u.response ?? "none"]}`;
    case "declined":
      return `${who} declined the request`;
    case "cancelled":
      return `${who} cancelled the inspection`;
    case "missed":
      return `${who} recorded that the visit did not go ahead`;
    case "published":
      return `${who} published report version ${version}`;
    case "shared":
      return `${who} shared report version ${version} with the tenants`;
    case "comments_setting":
      return `${who} turned tenant comments ${u.comments_enabled ? "on" : "off"}`;
    case "follow_up_done":
      return `${who} marked a follow-up as done`;
    case "issue_created":
      return `${who} created issue ${u.issue_reference ?? ""}`;
    default:
      return u.report_version ? `${who} commented on version ${version}` : who;
  }
}

/** Oldest to newest; entries for landlords only are marked for the people who see them. */
export function InspectionTimeline({ updates }: { updates: InspectionUpdate[] }) {
  if (updates.length === 0) return null;
  return (
    <ol aria-label="Timeline" className="space-y-3">
      {updates.map((u) => (
        <li key={u.id} aria-label={updateHeadline(u)} className="space-y-2 rounded-card border border-line bg-white p-3">
          <p className="text-xs text-body">
            <span className="font-semibold text-navy">{updateHeadline(u)}</span> · {u.author.role_label} · {formatDateTime(u.created_at)}
            {u.visibility === "landlords" && <span className="ml-2 font-semibold text-warning">Not visible to tenants</span>}
          </p>
          {u.blanked ? (
            <p className="text-sm italic text-body">This entry was removed under the retention policy.</p>
          ) : (
            u.body && <p className="whitespace-pre-wrap break-words text-sm text-navy">{u.body}</p>
          )}
        </li>
      ))}
    </ol>
  );
}
