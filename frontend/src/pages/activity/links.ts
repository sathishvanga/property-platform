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

/** Where an activity line opens, for the viewer's role (spec D7): tenants have their own pages
 * for their tenancy and rent, opened on the line's tenancy with `?tenancy=`. */
export function activityLink(item: Pick<ActivityItem, "link_kind" | "link_id" | "tenancy_id">, group: RoleGroup): string {
  const tenant = group === "tenant";
  switch (item.link_kind) {
    case "tenancy":
      return tenant ? `/tenancy?tenancy=${item.link_id}` : `/tenancies/${item.link_id}`;
    case "rent":
      return tenant ? `/payments?tenancy=${item.link_id}` : `/tenancies/${item.link_id}/rent`;
    case "issue":
      return `/issues/${item.link_id}`;
    case "inspection":
      return `/inspections/${item.link_id}`;
    case "agreement":
      // The managing side and landlords work on an agreement from its tenancy page, as the
      // agreements list does; tenants and applicants sign from the agreements page.
      return !tenant && group !== "applicant" && item.tenancy_id ? `/tenancies/${item.tenancy_id}` : "/agreements";
  }
}
