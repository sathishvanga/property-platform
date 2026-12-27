import type { IconName } from "./Icon";

export type RoleGroup = "agency" | "owner" | "landlord" | "tenant" | "applicant";
/** `end`: the item is open only on its own address, not on the pages under it. */
export type NavItem = { label: string; to: string; icon: IconName; permission?: string; badge?: "viewings" | "messages"; end?: boolean };

export const ROLE_LABELS: Record<string, string> = {
  agency_admin: "Agency admin",
  agency_staff: "Agency staff",
  landlord: "Landlord",
  tenant: "Tenant",
  applicant: "Applicant",
  owner_landlord: "Owner",
};

export function roleGroup(role: string | null): RoleGroup {
  if (role === "landlord") return "landlord";
  if (role === "tenant") return "tenant";
  if (role === "applicant") return "applicant";
  if (role === "owner_landlord") return "owner";
  return "agency";
}

export function homePath(group: RoleGroup): string {
  return group === "applicant" ? "/my-applications" : "/home";
}

export function initials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

/** The phone's tab bar: the few pages used most. Everything else is one press away under More,
 * which lists the whole menu below. */
export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
  agency: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
  ],
  owner: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
  ],
  landlord: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Applications", to: "/applications", icon: "users", permission: "applications.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
  ],
  tenant: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "My tenancy", to: "/tenancy", icon: "building" },
    { label: "Payments", to: "/payments", icon: "wallet" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
  ],
  applicant: [
    { label: "Applications", to: "/my-applications", icon: "file" },
    { label: "Viewings", to: "/my-viewings", icon: "clip" },
    { label: "Agreement", to: "/agreements", icon: "receipt" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
};

export type NavGroup = { heading?: string; items: NavItem[] };

const MESSAGES: NavItem = { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" };
const VIEWINGS: NavItem = { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" };
const RENT: NavItem = { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" };
const FINANCE: NavItem = { label: "Finance", to: "/finance", icon: "receipt", permission: "rent.statements" };
const INSPECTIONS: NavItem = { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" };
const ISSUES: NavItem = { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" };
const COMPLAINTS: NavItem = { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" };
const PEOPLE: NavItem = { label: "People", to: "/people", icon: "team", permission: "people.view" };
const ACTIVITY: NavItem = { label: "Activity", to: "/activity", icon: "activity" };
const GET_STARTED: NavItem = { label: "Get started", to: "/get-started", icon: "check", permission: "workspace.manage" };
const PROFILE: NavItem = { label: "Profile", to: "/profile", icon: "user" };

/** The whole menu, in groups with plain headings. The side menu on a wide screen, More on a phone. */
export const SIDEBAR: Record<RoleGroup, NavGroup[]> = {
  agency: [
    { items: [{ label: "Dashboard", to: "/home", icon: "home" }, MESSAGES] },
    {
      heading: "Lettings",
      items: [
        { label: "Properties", to: "/properties", icon: "building" },
        VIEWINGS,
        { label: "Applications", to: "/applications", icon: "users" },
        { label: "Agreements", to: "/agreements", icon: "file" },
      ],
    },
    { heading: "Tenancies", items: [{ label: "Tenancies", to: "/tenancies", icon: "file", permission: "tenancies.manage" }, RENT, ISSUES, INSPECTIONS, COMPLAINTS] },
    { heading: "Business", items: [FINANCE, PEOPLE, ACTIVITY] },
    { heading: "Settings", items: [GET_STARTED, { label: "Agency settings", to: "/settings/agency", icon: "sliders", permission: "workspace.manage" }, PROFILE] },
  ],
  // Self-managing landlords: People has no Team tab (co-owners are added from a property's Landlords card).
  owner: [
    { items: [{ label: "Dashboard", to: "/home", icon: "home" }, MESSAGES] },
    {
      heading: "Lettings",
      items: [
        { label: "Properties", to: "/properties", icon: "building" },
        { label: "Listings", to: "/listings", icon: "photo" },
        VIEWINGS,
        { label: "Applications", to: "/applications", icon: "users" },
        { label: "Agreements", to: "/agreements", icon: "receipt" },
      ],
    },
    { heading: "Tenancies", items: [{ label: "Tenancies", to: "/tenancies", icon: "file" }, RENT, ISSUES, INSPECTIONS, COMPLAINTS] },
    { heading: "Business", items: [FINANCE, PEOPLE, ACTIVITY] },
    { heading: "Settings", items: [GET_STARTED, { label: "Workspace settings", to: "/settings/agency", icon: "sliders", permission: "workspace.manage" }, PROFILE] },
  ],
  landlord: [
    { items: [{ label: "Dashboard", to: "/home", icon: "home" }, MESSAGES] },
    {
      heading: "Lettings",
      items: [
        { label: "My properties", to: "/properties", icon: "building" },
        // Landlords in an agency run their own listings; co-owners in a workspace hold no listings.manage_own.
        { label: "Listings", to: "/listings", icon: "photo", permission: "listings.manage_own" },
        // A landlord decides applications for their homes unless they let the agency decide.
        { label: "Applications", to: "/applications", icon: "users", permission: "applications.view" },
        { label: "Agreements", to: "/agreements", icon: "file" },
      ],
    },
    { heading: "Money and care", items: [FINANCE, ISSUES, INSPECTIONS, COMPLAINTS, ACTIVITY] },
    { heading: "Settings", items: [PROFILE] },
  ],
  tenant: [
    { items: [{ label: "Home", to: "/home", icon: "home" }, MESSAGES] },
    {
      heading: "My home",
      items: [
        { label: "My tenancy", to: "/tenancy", icon: "building" },
        { label: "Agreement", to: "/agreements", icon: "file" },
        { label: "Payments", to: "/payments", icon: "wallet" },
        ISSUES,
        INSPECTIONS,
        COMPLAINTS,
      ],
    },
    { heading: "Settings", items: [PROFILE] },
  ],
  applicant: [
    {
      items: [
        { label: "My applications", to: "/my-applications", icon: "file" },
        { label: "My viewings", to: "/my-viewings", icon: "clip" },
        // A tenancy's people are still applicants while they sign: the tenant role comes with activation.
        { label: "Agreement", to: "/agreements", icon: "receipt" },
        PROFILE,
      ],
    },
  ],
};

/** The platform operator's console (spec 2026-12-22, section 9.10), in this order. Each item
 * shows only with its permission key. */
export const OPERATOR_SIDEBAR: NavItem[] = [
  { label: "Overview", to: "/operator", icon: "home", permission: "platform.workspaces.view", end: true },
  { label: "Agencies", to: "/operator/workspaces", icon: "building", permission: "platform.workspaces.view" },
  { label: "Reports", to: "/operator/reports", icon: "alert", permission: "marketplace.reports.view" },
  { label: "Listings", to: "/operator/listings", icon: "search", permission: "marketplace.listings.view" },
  { label: "Accounts", to: "/operator/accounts", icon: "user", permission: "platform.accounts.lookup" },
  { label: "Activity", to: "/operator/activity", icon: "activity", permission: "platform.activity.view" },
  { label: "Operators", to: "/operator/operators", icon: "shield", permission: "platform.operators.manage" },
];

/** Where the console opens: Overview when the operator may see it, else the first page they may. */
export function operatorHome(canOperate: (permission: string) => boolean): string {
  return OPERATOR_SIDEBAR.find((item) => !item.permission || canOperate(item.permission))?.to ?? "/operator/reports";
}
