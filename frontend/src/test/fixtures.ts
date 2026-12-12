import type { Me } from "@/api/client";

type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant";

const PERMS: Record<Role, string[]> = {
  agency_admin: ["audit.view", "profile.view", "staff.invite", "staff.remove", "staff.view"],
  agency_staff: ["profile.view", "staff.view"],
  landlord: ["profile.view"],
  tenant: ["profile.view"],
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
