import type { IconName } from "./Icon";

export type RoleGroup = "agency" | "owner" | "landlord" | "tenant" | "applicant";
export type NavItem = { label: string; to: string; icon: IconName; permission?: string; badge?: "viewings" | "messages" };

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
  if (parts.length === 0) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export const MOBILE_TABS: Record<RoleGroup, NavItem[]> = {
  agency: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  owner: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  landlord: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "My Tenancy", to: "/tenancy", icon: "file" },
    { label: "Payments", to: "/payments", icon: "wallet" },
    { label: "Issues", to: "/issues", icon: "alert" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  applicant: [
    { label: "My applications", to: "/my-applications", icon: "file" },
    { label: "My viewings", to: "/my-viewings", icon: "clip" },
    { label: "Agreement", to: "/agreements", icon: "receipt" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
};

export const SIDEBAR: Record<RoleGroup, NavItem[]> = {
  agency: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "Documents", to: "/documents", icon: "receipt" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "People", to: "/people", icon: "team", permission: "people.view" },
    { label: "Get started", to: "/get-started", icon: "check", permission: "workspace.manage" },
    { label: "Agency settings", to: "/settings/agency", icon: "sliders", permission: "workspace.manage" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  // Self-managing landlords: People has no Team tab (co-owners are added from a property's Landlords card).
  owner: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "Properties", to: "/properties", icon: "building" },
    { label: "Listings", to: "/listings", icon: "photo" },
    { label: "Applications", to: "/applications", icon: "users" },
    { label: "Viewings", to: "/viewings", icon: "clip", permission: "viewings.manage", badge: "viewings" },
    { label: "Tenancies", to: "/tenancies", icon: "file" },
    { label: "Rent", to: "/rent", icon: "wallet", permission: "rent.manage" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Agreements", to: "/agreements", icon: "receipt" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "People", to: "/people", icon: "team", permission: "people.view" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Get started", to: "/get-started", icon: "check", permission: "workspace.manage" },
    { label: "Workspace settings", to: "/settings/agency", icon: "sliders", permission: "workspace.manage" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  landlord: [
    { label: "Dashboard", to: "/home", icon: "home" },
    { label: "My properties", to: "/properties", icon: "building" },
    // Landlords in an agency run their own listings; co-owners in a workspace hold no listings.manage_own.
    { label: "Listings", to: "/listings", icon: "photo", permission: "listings.manage_own" },
    { label: "Agreements", to: "/agreements", icon: "file" },
    { label: "Finance", to: "/finance", icon: "wallet", permission: "rent.statements" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "Activity", to: "/activity", icon: "activity" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  tenant: [
    { label: "Home", to: "/home", icon: "home" },
    { label: "My tenancy", to: "/tenancy", icon: "building" },
    { label: "Agreement", to: "/agreements", icon: "file" },
    { label: "Payments", to: "/payments", icon: "wallet" },
    { label: "Inspections", to: "/inspections", icon: "clip", permission: "inspections.view" },
    { label: "Issues", to: "/issues", icon: "alert", permission: "issues.view" },
    { label: "Complaints", to: "/complaints", icon: "flag", permission: "complaints.view" },
    { label: "Messages", to: "/messages", icon: "msg", permission: "messages.use", badge: "messages" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
  applicant: [
    { label: "My applications", to: "/my-applications", icon: "file" },
    { label: "My viewings", to: "/my-viewings", icon: "clip" },
    // A tenancy's people are still applicants while they sign: the tenant role comes with activation.
    { label: "Agreement", to: "/agreements", icon: "receipt" },
    { label: "Profile", to: "/profile", icon: "user" },
  ],
};

/** The platform operator's area (spec 2026-12-16, section 8). */
export const OPERATOR_SIDEBAR: NavItem[] = [
  { label: "Reports", to: "/operator/reports", icon: "alert", permission: "marketplace.reports.view" },
  { label: "Listings", to: "/operator/listings", icon: "search", permission: "marketplace.listings.view" },
];

export const COMING_SOON_ROUTES = [
  { path: "/documents", title: "Documents" },
];
