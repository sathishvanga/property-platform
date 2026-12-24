import type { components } from "@/api/schema";
import { Badge, type BadgeTone } from "@/ui";

export type NotPublic = NonNullable<components["schemas"]["OperatorListingOut"]["not_public"]>;

/** Why the public cannot see a home, in a few words for a badge and as a sentence. */
const WHY: Record<NotPublic, { badge: string; tone: BadgeTone; text: string }> = {
  taken_down: { badge: "Taken down", tone: "red", text: "The public cannot see this listing: an operator took it down." },
  suspended: { badge: "Not public: workspace suspended", tone: "red", text: "The public cannot see this listing: its workspace is suspended." },
  waiting: { badge: "Not public: waiting for review", tone: "amber", text: "The public cannot see this listing: its workspace is waiting for review before it can advertise." },
  refused: { badge: "Not public: advertising refused", tone: "red", text: "The public cannot see this listing: advertising was refused for its workspace." },
};

/** "Live" only when the public can really see the home (spec D89): the API answers by the same
 * rule as the public site, and gives the reason when it cannot be seen. */
export function PublicBadge({ why }: { why: NotPublic | null }) {
  return why ? <Badge tone={WHY[why].tone}>{WHY[why].badge}</Badge> : <Badge tone="green">Live</Badge>;
}

export const notPublicText = (why: NotPublic) => WHY[why].text;
