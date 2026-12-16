import type { Me, Membership, PropertyAccess, WorkspaceCreated } from "@/api/client";
import type { components } from "@/api/schema";

export type Schemas = components["schemas"];
export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant" | "owner_landlord";

const AGENCY_PERMS = [
  "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view",
  "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
  "viewings.manage", "viewings.view",
];

const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove"].sort();
const OWNER_EXCLUDED = new Set(["staff.view", "staff.invite", "staff.remove", "properties.set_approval"]);

const PERMS: Record<Role, string[]> = {
  agency_admin: ADMIN_PERMS,
  // Overview contract (S-B1): agency_admin's grants minus the staff and approval keys, plus workspace.manage.
  owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "workspace.manage"].sort(),
  agency_staff: AGENCY_PERMS,
  // listings.manage_own and properties.manage_own: migration 0012 (agency landlords only).
  landlord: [
    "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
    "properties.set_approval", "properties.view", "tenancies.view", "viewings.view",
  ],
  tenant: ["profile.view", "tenancies.view"],
  applicant: ["applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view"],
};

export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
  const owner = role === "owner_landlord";
  const membership: Membership = {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: owner ? "My properties" : "Prime Property Management",
    agency_kind: owner ? "self_managed" : "agency",
    role,
  };
  return {
    user: { id: "00000000-0000-0000-0000-0000000000u1", email: "emma.carter@example.test", full_name: "Emma Carter" },
    memberships: [membership],
    active_membership_id: membership.id,
    permissions: PERMS[role],
    csrf_token: "csrf-test",
    new_memberships: [],
    operator_permissions: [],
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

// ---- Listings (F4) ----
export const ALDER = propertyFixture({
  id: "p-alder",
  address_line1: "15 Alder Court",
  postcode: "E14 9XY",
  occupancy: "vacant",
  current_tenancy: null,
});

export const PHOTO_1: Schemas["PhotoOut"] = {
  id: "ph-1",
  position: 0,
  status: "ready",
  width: 1600,
  height: 1067,
  thumb_url: "https://bucket.test/private/ph-1/thumb.webp",
  large_url: "https://bucket.test/private/ph-1/large.webp",
};

export const PHOTO_2: Schemas["PhotoOut"] = {
  id: "ph-2",
  position: 1,
  status: "ready",
  width: 1600,
  height: 1200,
  thumb_url: "https://bucket.test/private/ph-2/thumb.webp",
  large_url: "https://bucket.test/private/ph-2/large.webp",
};

export function listingFixture(overrides: Partial<Schemas["ListingOut"]> = {}): Schemas["ListingOut"] {
  return {
    id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    slug: "k3J9xQ2mP0aZ",
    status: "draft",
    headline: "Bright two-bed flat near the river",
    description: "A bright flat with a balcony and river views, five minutes from the station.",
    area_label: "Canary Wharf",
    rent_pence: 145000,
    rent_frequency: "monthly",
    deposit_pence: null,
    available_from: "2027-01-15",
    accepting_applications: true,
    published_at: null,
    closed_at: null,
    photos: [PHOTO_1, PHOTO_2],
    apply_path: "/apply/k3J9xQ2mP0aZ",
    moderation: null,
    ...overrides,
  };
}

// ---- Apply (F7) ----
export const PUBLIC_LISTING: Schemas["PublicListingOut"] = {
  slug: "k3J9xQ2mP0aZ",
  agency: { name: "Prime Property Management", slug: "prime-property-management" },
  headline: "Bright two-bed flat near the river",
  description: "A bright flat with a balcony and river views.\nFive minutes from the station.",
  area_label: "Canary Wharf",
  postcode_district: "E14",
  property_type: "flat",
  bedrooms: 2,
  bathrooms: 1,
  furnishing: "furnished",
  rent_pence: 145000,
  rent_frequency: "monthly",
  deposit_pence: null,
  available_from: "2027-01-15",
  accepting_applications: true,
  photos: [
    {
      large_url: "https://cdn.test/media/k3J9xQ2mP0aZ/ph-1/large.webp",
      thumb_url: "https://cdn.test/media/k3J9xQ2mP0aZ/ph-1/thumb.webp",
      width: 1600,
      height: 1067,
    },
  ],
};

// An applicant's own applications (F5 has its own staff-side APPLICATION_LIST; F7 does not depend on F5).
export const MY_APPLICATIONS: Schemas["ApplicationListItem"][] = [
  {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "Canary Wharf",
    headline: "Bright two-bed flat near the river",
    lead_name: "Emma Carter",
    status: "submitted",
    created_at: "2026-11-27T10:00:00Z",
  },
  {
    id: "a-old",
    listing_id: "l-battersea",
    property_id: "p-battersea",
    property_address: "Battersea",
    headline: "Garden flat",
    lead_name: "Emma Carter",
    status: "rejected",
    created_at: "2026-10-02T10:00:00Z",
  },
];

// The applicant's view of one application (no checks, no decision reason, area label only).
export function myApplicationOut(overrides: Partial<Schemas["ApplicationOut"]> = {}): Schemas["ApplicationOut"] {
  const item = MY_APPLICATIONS[0];
  return {
    id: item.id,
    listing_id: item.listing_id,
    property_id: item.property_id,
    property_address: item.property_address,
    headline: item.headline,
    status: item.status,
    created_at: item.created_at,
    move_in_date: "2027-02-01",
    children_count: 0,
    has_pets: false,
    pets_detail: null,
    message: null,
    people: [],
    decision: null,
    viewing: null,
    tenancy_id: null,
    can_review: false,
    can_decide: false,
    can_withdraw: true,
    ...overrides,
  };
}

// ---- Applications (F5) ----
export const APPLICATION_LIST: Schemas["ApplicationListItem"][] = [
  {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    lead_name: "Amelia Grant",
    status: "submitted",
    created_at: "2026-11-27T10:00:00Z",
  },
  {
    id: "a-noah",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    lead_name: "Noah Bennett",
    status: "under_review",
    created_at: "2026-11-25T10:00:00Z",
  },
];

const CHECK_NAMES: Record<string, [string, boolean]> = {
  right_to_rent: ["Right to Rent", true],
  affordability: ["Affordability", false],
};

export function checkFixture(key: "right_to_rent" | "affordability", overrides: Partial<Schemas["CheckOut"]> = {}): Schemas["CheckOut"] {
  return {
    check_type_key: key,
    name: CHECK_NAMES[key][0],
    required: CHECK_NAMES[key][1],
    status: "pending",
    checked_by_name: null,
    checked_at: null,
    note: null,
    follow_up_on: null,
    ...overrides,
  };
}

export function applicationFixture(overrides: Partial<Schemas["ApplicationOut"]> = {}): Schemas["ApplicationOut"] {
  return {
    id: "a-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    property_address: "15 Alder Court, London E14 9XY",
    headline: "Bright two-bed flat near the river",
    status: "submitted",
    move_in_date: "2027-01-20",
    children_count: 1,
    has_pets: true,
    pets_detail: "One cat",
    message: "We would love to rent the flat.",
    created_at: "2026-11-27T10:00:00Z",
    people: [
      {
        id: "pp-amelia",
        kind: "lead",
        full_name: "Amelia Grant",
        email: "amelia@example.test",
        employment_status: "employed",
        annual_income_pence: 4200000,
        checks: [checkFixture("right_to_rent"), checkFixture("affordability")],
      },
      {
        id: "pp-ben",
        kind: "occupier",
        full_name: "Ben Grant",
        email: null,
        employment_status: null,
        annual_income_pence: null,
        checks: [checkFixture("right_to_rent")],
      },
    ],
    decision: null,
    viewing: null,
    can_review: true,
    can_decide: true,
    can_withdraw: false,
    tenancy_id: null,
    ...overrides,
  };
}

// ---- People (F8) ----
export function personFixture(overrides: Partial<Schemas["PersonOut"]> = {}): Schemas["PersonOut"] {
  return {
    user_id: "u-amelia",
    full_name: "Amelia Grant",
    email: "amelia@example.test",
    phone: "07700 900123",
    erased: false,
    memberships: [{ role_key: "applicant", status: "active" }],
    tenancies: [],
    applications: [{ id: "a-amelia", property_address: "15 Alder Court, London E14 9XY", status: "rejected" }],
    can_erase: true,
    erase_blockers: [],
    erase_confirm_with: "full_name",
    ...overrides,
  };
}

// ---- Workspaces (S-F1) ----
export const OWNER_MEMBERSHIP: Membership = {
  id: "00000000-0000-0000-0000-0000000000b1",
  agency_id: "00000000-0000-0000-0000-00000000bb01",
  agency_name: "My properties",
  agency_kind: "self_managed",
  role: "owner_landlord",
};

export function workspaceCreatedFixture(overrides: Partial<WorkspaceCreated["workspace"]> = {}): WorkspaceCreated {
  return {
    workspace: { id: OWNER_MEMBERSHIP.agency_id, name: "My properties", kind: "self_managed", public_label: "Private landlord", ...overrides },
    membership_id: OWNER_MEMBERSHIP.id,
  };
}

// ---- Property access (S-F3) ----
export function propertyAccessFixture(overrides: Partial<PropertyAccess> = {}): PropertyAccess {
  return {
    agency_name: "Prime Property Management",
    managed_since: "2026-03-14",
    members: [
      { full_name: "Emma Carter", role: "agency_admin" },
      { full_name: "Liam Patel", role: "agency_staff" },
    ],
    ...overrides,
  };
}

// ---- Viewings (sub-project 5b) ----
export function viewingListItem(overrides: Partial<Schemas["ViewingListItem"]> = {}): Schemas["ViewingListItem"] {
  return {
    id: "v-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    headline: "Bright two-bed flat near the river",
    address: "Canary Wharf",
    requester_name: "Amelia Grant",
    status: "requested",
    starts_at: null,
    duration_minutes: null,
    arrival_instructions: null,
    applicant_confirmed: false,
    outcome_needed: false,
    cancel_reason: null,
    created_at: "2026-12-10T09:00:00Z",
    can_confirm: false,
    can_cancel: true,
    ...overrides,
  };
}

export function viewingFixture(overrides: Partial<Schemas["ViewingOut"]> = {}): Schemas["ViewingOut"] {
  return {
    id: "v-amelia",
    listing_id: "l-alder",
    property_id: "p-alder",
    headline: "Bright two-bed flat near the river",
    address: "15 Alder Court, London E14 9XY",
    status: "requested",
    requester: { name: "Amelia Grant", email: "amelia@example.test", phone: "+44 7700 900123" },
    preferred_times: [
      { date: "2027-01-14", part: "morning" },
      { date: "2027-01-15", part: "evening" },
    ],
    message: "Could I see it before work?",
    starts_at: null,
    duration_minutes: null,
    arrival_instructions: null,
    applicant_confirmed_at: null,
    outcome_at: null,
    staff_note: null,
    cancel_reason: null,
    cancelled_at: null,
    created_at: "2026-12-10T09:00:00Z",
    can_schedule: true,
    can_confirm: false,
    can_cancel: true,
    can_record_outcome: false,
    ...overrides,
  };
}
