import type { components } from "@/api/schema";
import { formatDateTime } from "@/lib/format";
import { Badge, type BadgeTone } from "@/ui";

type Status = components["schemas"]["ViewingOut"]["status"];
export type CancelReason = NonNullable<components["schemas"]["ViewingOut"]["cancel_reason"]>;
export type Audience = "applicant" | "staff";

export const DAY_PART_LABELS: Record<string, string> = { morning: "Morning", afternoon: "Afternoon", evening: "Evening" };

// Spec 2026-12-16 viewings, section 8: what the requester reads.
export const APPLICANT_CANCEL_REASON_LABELS: Record<CancelReason, string> = {
  applicant_cancelled: "You cancelled this viewing",
  no_longer_available: "The property is no longer available",
  no_suitable_time: "No suitable time could be found",
  listing_closed: "The listing has closed",
  other: "The agent or landlord cancelled this viewing",
};

// What the agency, owner and landlord read.
export const STAFF_CANCEL_REASON_LABELS: Record<CancelReason, string> = {
  applicant_cancelled: "Cancelled by the applicant",
  no_longer_available: "The property is no longer available",
  no_suitable_time: "No suitable time could be found",
  listing_closed: "The listing closed",
  other: "Other",
};

/** The reasons staff may choose when cancelling (listing_closed is set only by closing the listing). */
export const STAFF_CANCEL_CHOICES: CancelReason[] = ["no_longer_available", "no_suitable_time", "other"];

const LABELS: Record<Audience, Record<Status, [string, BadgeTone]>> = {
  applicant: {
    requested: ["Requested", "amber"],
    scheduled: ["Booked", "blue"],
    attended: ["Viewed", "green"],
    no_show: ["Missed", "gray"],
    cancelled: ["Cancelled", "gray"],
  },
  staff: {
    requested: ["Awaiting a time", "amber"],
    scheduled: ["Booked", "blue"],
    attended: ["Attended", "green"],
    no_show: ["No-show", "red"],
    cancelled: ["Cancelled", "gray"],
  },
};

export function viewingStatusLabel(status: Status, audience: Audience): string {
  return LABELS[audience][status][0];
}

/** The status badge, plus the confirmation badge on a booked viewing and "Outcome needed" for staff. */
export function ViewingStatus({
  status, audience, confirmed, outcomeNeeded = false,
}: { status: Status; audience: Audience; confirmed: boolean; outcomeNeeded?: boolean }) {
  const [text, tone] = LABELS[audience][status];
  let extra: [string, BadgeTone] | null = null;
  if (status === "scheduled" && audience === "staff" && outcomeNeeded) extra = ["Outcome needed", "red"];
  else if (status === "scheduled") extra = confirmed ? ["Confirmed", "green"] : [audience === "staff" ? "Not confirmed yet" : "Please confirm", "amber"];
  return (
    <span className="inline-flex flex-wrap gap-1">
      <Badge tone={tone}>{text}</Badge>
      {extra && <Badge tone={extra[1]}>{extra[0]}</Badge>}
    </span>
  );
}

/** "14 Jan 2027, 10:30 (30 minutes)". */
export function bookedTime(startsAt: string, minutes: number | null): string {
  return minutes ? `${formatDateTime(startsAt)} (${minutes} minutes)` : formatDateTime(startsAt);
}
