import type { Me } from "@/api/client";
import type { components } from "@/api/schema";

export type Schemas = components["schemas"];
export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant";

const AGENCY_PERMS = [
  "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
  "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
];

const PERMS: Record<Role, string[]> = {
  agency_admin: [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort(),
  agency_staff: AGENCY_PERMS,
  landlord: ["applications.decide", "applications.view", "profile.view", "properties.set_approval", "properties.view", "tenancies.view"],
  tenant: ["profile.view", "tenancies.view"],
  applicant: ["applications.apply", "applications.view", "profile.view"],
};

export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
  const membership = {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: "Prime Property Management",
    role,
  };
  return {
    user: { id: "00000000-0000-0000-0000-0000000000u1", email: "emma.carter@example.test", full_name: "Emma Carter" },
    memberships: [membership],
    active_membership_id: membership.id,
    permissions: PERMS[role],
    csrf_token: "csrf-test",
    mfa_setup_required: false,
    new_memberships: [],
    ...overrides,
  };
}

function member(user_id: string, full_name: string, email: string, role: string, status = "active"): Schemas["MemberOut"] {
  return { membership_id: `m-${user_id}`, user_id, email, full_name, role, status, created_at: "2026-11-01T09:00:00Z" } as Schemas["MemberOut"];
}

export const MEMBERS: Schemas["MemberOut"][] = [
  member("u1", "Emma Carter", "emma.carter@example.test", "agency_admin"),
  member("u-james", "James Anderson", "james@example.test", "landlord"),
  member("u-olivia", "Olivia Brown", "olivia@example.test", "landlord", "pending"),
  member("u-sarah", "Sarah Williams", "sarah@example.test", "tenant"),
  member("u-amelia", "Amelia Grant", "amelia@example.test", "applicant"),
  member("u-gone", "Removed Landlord", "gone@example.test", "landlord", "removed"),
];
