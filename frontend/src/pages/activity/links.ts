import type { RoleGroup } from "@/layout/nav";
import type { ActivityItem } from "./queries";

export const CATEGORY_OPTIONS: { value: "" | ActivityItem["category"]; label: string }[] = [
  { value: "", label: "All types" },
  { value: "tenancy", label: "Tenancies" },
  { value: "rent", label: "Rent and deposits" },
  { value: "move_out", label: "Notices and move-out" },
  { value: "issues", label: "Issues" },
  { value: "inspections", label: "Inspections" },
  { value: "agreements", label: "Agreements" },
];

/** Where an activity line opens for the viewer's role (spec D7), or null when the viewer has no
 * page that shows it. Tenants have their own pages for their tenancy and rent, opened on the
 * line's tenancy with `?tenancy=`; `myTenancies` is what those pages list for them (active, or
 * ended and not archived), so a line of a draft or cancelled tenancy gets no link (spec D17). */
export function activityLink(
  item: Pick<ActivityItem, "link_kind" | "link_id" | "tenancy_id">,
  group: RoleGroup,
  myTenancies?: ReadonlySet<string>,
): string | null {
  const tenant = group === "tenant";
  const mine = !!myTenancies?.has(item.link_id);
  switch (item.link_kind) {
    case "tenancy":
      if (tenant) return mine ? `/tenancy?tenancy=${item.link_id}` : null;
      return `/tenancies/${item.link_id}`;
    case "rent":
      if (tenant) return mine ? `/payments?tenancy=${item.link_id}` : null;
      return `/tenancies/${item.link_id}/rent`;
    case "issue":
      return `/issues/${item.link_id}`;
    case "inspection":
      return `/inspections/${item.link_id}`;
    case "agreement":
      // The managing side and landlords work on an agreement from its tenancy page, as the
      // agreements list does. A tenant's My tenancy shows the one agreement of a tenancy it
      // lists; otherwise tenants and applicants get the agreements page, which lists every
      // agreement of theirs in every state, completed and cancelled ones too (spec D18).
      if (!item.tenancy_id || group === "applicant") return "/agreements";
      if (tenant) return myTenancies?.has(item.tenancy_id) ? `/tenancy?tenancy=${item.tenancy_id}` : "/agreements";
      return `/tenancies/${item.tenancy_id}?section=documents`;
  }
}
