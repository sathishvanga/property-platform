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

// ---- Properties (F2) ----
export const PROPERTY_LIST: Schemas["PropertyListItem"][] = [
  {
    id: "p-riverside",
    address_line1: "24 Riverside Apartments",
    town: "London",
    postcode: "E14 2AB",
    occupancy: "occupied",
    rent_pence: 185000,
    rent_frequency: "monthly",
    lead_tenant_name: "Sarah Williams",
    archived_at: null,
  },
  {
    id: "p-alder",
    address_line1: "15 Alder Court",
    town: "London",
    postcode: "E14 9XY",
    occupancy: "vacant",
    rent_pence: null,
    rent_frequency: null,
    lead_tenant_name: null,
    archived_at: null,
  },
];

export const LANDLORD_JAMES: Schemas["LandlordOut"] = {
  user_id: "u-james",
  full_name: "James Anderson",
  email: "james@example.test",
  is_primary: true,
  membership_status: "active",
};

export const LANDLORD_OLIVIA: Schemas["LandlordOut"] = {
  user_id: "u-olivia",
  full_name: "Olivia Brown",
  email: "olivia@example.test",
  is_primary: false,
  membership_status: "pending",
};

export function propertyFixture(overrides: Partial<Schemas["PropertyOut"]> = {}): Schemas["PropertyOut"] {
  return {
    id: "p-riverside",
    reference: "RIV-24",
    address_line1: "24 Riverside Apartments",
    address_line2: null,
    town: "London",
    postcode: "E14 2AB",
    jurisdiction: "england",
    property_type: "flat",
    bedrooms: 2,
    bathrooms: 1,
    furnishing: "furnished",
    approval_authority: "landlord",
    archived_at: null,
    occupancy: "occupied",
    current_tenancy: {
      id: "t-riverside",
      status: "active",
      start_date: "2026-12-01",
      end_date: "2027-11-30",
      rent_pence: 185000,
      rent_frequency: "monthly",
      lead_tenant_name: "Sarah Williams",
    },
    landlords: [LANDLORD_JAMES],
    can_manage: true,
    can_set_approval: false,
    ...overrides,
  };
}

// ---- Tenancies (F6) ----
export const TENANT_SARAH: Schemas["TenancyTenantOut"] = {
  id: "tt-sarah",
  user_id: "u-sarah",
  full_name: "Sarah Williams",
  email: "sarah@example.test",
  is_lead: true,
  pending_invite: false,
};

export const TENANT_TOM_INVITE: Schemas["TenancyTenantOut"] = {
  id: "tt-tom",
  user_id: null,
  full_name: "Tom Reid",
  email: "tom@example.test",
  is_lead: false,
  pending_invite: true,
};

export function tenancyFixture(overrides: Partial<Schemas["TenancyOut"]> = {}): Schemas["TenancyOut"] {
  return {
    id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    property_type: "flat",
    jurisdiction: "england",
    application_id: null,
    status: "active",
    start_date: "2026-12-01",
    end_date: "2027-11-30",
    rent_pence: 185000,
    rent_frequency: "monthly",
    notice_period_days: 30,
    ended_on: null,
    end_reason: null,
    tenants: [TENANT_SARAH],
    landlord_names: ["James Anderson"],
    agency_name: "Prime Property Management",
    can_manage: true,
    ...overrides,
  };
}

export const TENANCY_LIST: Schemas["TenancyListItem"][] = [
  {
    id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    status: "active",
    start_date: "2026-12-01",
    end_date: "2027-11-30",
    rent_pence: 185000,
    rent_frequency: "monthly",
    lead_tenant_name: "Sarah Williams",
  },
];
