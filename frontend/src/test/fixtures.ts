import type { Me, Membership, PropertyAccess, WorkspaceCreated } from "@/api/client";
import type { components } from "@/api/schema";

export type Schemas = components["schemas"];
export type Role = "agency_admin" | "agency_staff" | "landlord" | "tenant" | "applicant" | "owner_landlord";

const AGENCY_PERMS = [
  "agreements.manage", "agreements.view",
  "applications.decide", "applications.review", "applications.view", "listings.manage", "people.view", "people.manage",
  "profile.view", "properties.manage", "properties.view", "staff.view", "tenancies.manage", "tenancies.view",
  "viewings.manage", "viewings.view", "messages.manage", "messages.use",
  "issues.view", "issues.update", "issues.manage", "complaints.view", "complaints.manage",
  "inspections.view", "inspections.manage",
  "rent.view", "rent.manage", "rent.statements",
  "move_out.view", "move_out.manage",
];

// workspace.manage: the owner of a workspace held it from the start; an agency admin holds it from migration 0024.
const ADMIN_PERMS = [...AGENCY_PERMS, "audit.view", "personal_data.erase", "staff.invite", "staff.remove", "workspace.manage"].sort();
const OWNER_EXCLUDED = new Set(["staff.view", "staff.invite", "staff.remove", "properties.set_approval"]);

const PERMS: Record<Role, string[]> = {
  agency_admin: ADMIN_PERMS,
  // Overview contract (S-B1): agency_admin's grants minus the staff and approval keys.
  owner_landlord: [...ADMIN_PERMS.filter((p) => !OWNER_EXCLUDED.has(p)), "agreements.sign"].sort(),
  agency_staff: AGENCY_PERMS,
  // listings.manage_own and properties.manage_own: migration 0012 (agency landlords only).
  landlord: [
    "agreements.approve", "agreements.sign", "agreements.view",
    "applications.decide", "applications.view", "listings.manage_own", "profile.view", "properties.manage_own",
    "properties.set_approval", "properties.view", "tenancies.view", "viewings.view", "messages.use",
    "issues.view", "issues.update", "complaints.view",
    "inspections.view", "inspections.request", "inspections.respond",
    "rent.view", "rent.statements",
    "move_out.view",
  ],
  tenant: [
    "agreements.sign", "agreements.view", "profile.view", "tenancies.view", "messages.use",
    "issues.view", "issues.report", "complaints.view", "complaints.raise",
    "inspections.view", "inspections.respond",
    "rent.view",
    "move_out.view", "move_out.give_address",
  ],
  applicant: ["agreements.sign", "agreements.view", "applications.apply", "applications.view", "profile.view", "viewings.request", "viewings.view", "messages.use"],
};

/** A membership as `/auth/me` lists it: in a working workspace that can advertise unless a test says otherwise. */
export function membershipFixture(overrides: Partial<Membership> = {}): Membership {
  return {
    id: "00000000-0000-0000-0000-0000000000a1",
    agency_id: "00000000-0000-0000-0000-00000000aa01",
    agency_name: "Prime Property Management",
    agency_kind: "agency",
    role: "agency_admin",
    agency_status: "active",
    advertising_status: "approved",
    ...overrides,
  };
}

export function meFixture(role: Role, overrides: Partial<Me> = {}): Me {
  const owner = role === "owner_landlord";
  const membership = membershipFixture({
    agency_name: owner ? "My properties" : "Prime Property Management",
    agency_kind: owner ? "self_managed" : "agency",
    role,
  });
  return {
    user: { id: "00000000-0000-0000-0000-0000000000u1", email: "emma.carter@example.test", full_name: "Emma Carter" },
    memberships: [membership],
    active_membership_id: membership.id,
    permissions: PERMS[role],
    csrf_token: "csrf-test",
    new_memberships: [],
    role_lost: false,
    operator_permissions: [],
    pending_invites: [],
    support_email: null,
    public_site_url: null,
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
    let_from: null,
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
    let_from: null,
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
    let_from: null,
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
      ended_on: null,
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
    agreement_status: "completed",
    cancelled_at: null,
    delete_cancels: false,
    renews_tenancy_id: null,
    renewal_tenancy_id: null,
    renewal_state: "none",
    archived_at: null,
    can_archive: false,
    can_renew: true,
    ...overrides,
  };
}

/** The move-out answer of `t-riverside` while it is active with no last day (spec 9, B-4, B-5). */
export function moveOutFixture(overrides: Partial<Schemas["MoveOutOut"]> = {}): Schemas["MoveOutOut"] {
  return {
    tenancy_id: "t-riverside",
    tenancy_status: "active",
    archived: false,
    last_day: null,
    end_reason: null,
    open: false,
    renewed: false,
    notice: null,
    withdrawn_notices: [],
    notice_period_days: 30,
    move_out_on: null,
    keys_returned_on: null,
    keys_note: "",
    meters_read_on: null,
    meter_readings: "",
    note: "",
    forwarding: null,
    check_out: null,
    deposit: null,
    updated_by: null,
    updated_at: null,
    updated_on: null,
    today: "2027-03-10",
    can_edit: false,
    can_give_address: false,
    can_record_notice: true,
    can_withdraw_notice: false,
    can_archive: false,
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
    agreement_status: "completed",
    ended_on: null,
    archived: false,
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
    missing_checks: [],
    listing_slug: null,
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
    missing_checks: [],
    listing_slug: null,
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
    access: [{ membership_id: "m-amelia", role: "applicant", state: "active", invited_at: null, invite_expires_at: null, since: "2026-11-01T09:00:00Z" }],
    history: [],
    can_erase: true,
    erase_blockers: [],
    erase_confirm_with: "full_name",
    erase_notice: null,
    ...overrides,
  };
}

// ---- Workspaces (S-F1) ----
export const OWNER_MEMBERSHIP: Membership = membershipFixture({
  id: "00000000-0000-0000-0000-0000000000b1",
  agency_id: "00000000-0000-0000-0000-00000000bb01",
  agency_name: "My properties",
  agency_kind: "self_managed",
  role: "owner_landlord",
});

export function workspaceCreatedFixture(overrides: Partial<WorkspaceCreated["workspace"]> = {}): WorkspaceCreated {
  return {
    workspace: {
      id: OWNER_MEMBERSHIP.agency_id,
      name: "My properties",
      kind: "self_managed",
      public_label: "Private landlord",
      status: "active",
      advertising_status: "approved",
      details: null,
      ...overrides,
    },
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

// ---- Agreements (sub-project 4) ----
export function agreementFileFixture(overrides: Partial<Schemas["AgreementFileOut"]> = {}): Schemas["AgreementFileOut"] {
  return {
    id: "f-v1",
    kind: "unsigned",
    version_no: 1,
    version_label: "v1",
    display_filename: "AST 2027.pdf",
    content_type: "application/pdf",
    size_bytes: 250_000,
    scan_status: "clean",
    created_at: "2026-12-14T09:00:00Z",
    uploaded_by_name: "Emma Carter",
    signer_id: null,
    on_behalf: false,
    on_behalf_reason: null,
    signed_against_file_id: null,
    is_current: true,
    purged: false,
    can_download: true,
    ...overrides,
  };
}

export function agreementSignerFixture(overrides: Partial<Schemas["AgreementSignerOut"]> = {}): Schemas["AgreementSignerOut"] {
  return {
    id: "s-sarah",
    party: "tenant",
    name: "Sarah Williams",
    has_account: true,
    is_me: false,
    status: "awaiting",
    correction_reason: null,
    current_file_id: null,
    accepted_at: null,
    can_upload: false,
    can_accept: false,
    can_request_correction: false,
    ...overrides,
  };
}

export function agreementFixture(overrides: Partial<Schemas["AgreementOut"]> = {}): Schemas["AgreementOut"] {
  return {
    id: "ag-1",
    tenancy_id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    tenancy_status: "draft",
    status: "awaiting_agency_upload",
    title: null,
    document_type: null,
    jurisdiction: "england",
    signing_deadline: null,
    landlord_approval_required: false,
    landlord_approved_at: null,
    waiting_for_landlord: false,
    ready_to_release: false,
    file_rejected: false,
    released_at: null,
    completed_at: null,
    executed_file_id: null,
    cancelled_at: null,
    cancel_reason: null,
    files_purged: false,
    created_at: "2026-12-14T08:00:00Z",
    signers: [],
    files: [],
    can_upload_unsigned: false,
    can_approve: false,
    can_release: false,
    can_start_review: false,
    can_complete: false,
    can_cancel: false,
    landlord_choices: [],
    ...overrides,
  };
}

export function agreementListItem(overrides: Partial<Schemas["AgreementListItem"]> = {}): Schemas["AgreementListItem"] {
  return {
    id: "ag-1",
    tenancy_id: "t-riverside",
    property_id: "p-riverside",
    property_address: "24 Riverside Apartments, London E14 2AB",
    status: "awaiting_agency_upload",
    title: null,
    signing_deadline: null,
    waiting_for_landlord: false,
    ready_to_release: false,
    file_rejected: false,
    action_needed: false,
    updated_at: "2026-12-14T09:00:00Z",
    ...overrides,
  };
}

// ---- Messages (7a) ----
export function conversationItemFixture(overrides: Partial<Schemas["ConversationListItem"]> = {}): Schemas["ConversationListItem"] {
  return {
    id: "c-boiler",
    kind: "tenancy",
    subject: "Boiler access",
    property_id: "p-riverside",
    tenancy_id: "t-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    last_message_at: "2027-01-14T10:30:00Z",
    last_sender_role: "Tenant",
    unread_count: 2,
    writable: true,
    ...overrides,
  };
}

export function conversationFixture(overrides: Partial<Schemas["ConversationOut"]> = {}): Schemas["ConversationOut"] {
  return {
    ...conversationItemFixture(),
    participants_summary: "Tenants of this tenancy and the agency",
    can_send: true,
    closed_reason: null,
    created_at: "2027-01-10T09:00:00Z",
    ...overrides,
  };
}

export function messageFixture(overrides: Partial<Schemas["MessageOut"]> = {}): Schemas["MessageOut"] {
  return {
    id: "m-1",
    sender: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
    body: "Can someone look at the boiler?",
    blanked: false,
    attachments: [],
    created_at: "2027-01-14T10:30:00Z",
    ...overrides,
  };
}

// ---- Issues and complaints (8a) ----
export function evidenceFixture(overrides: Partial<Schemas["FileOut"]> = {}): Schemas["FileOut"] {
  return {
    id: "f-leak",
    display_filename: "leak.jpg",
    content_type: "image/jpeg",
    size_bytes: 240_000,
    width: 1600,
    height: 1200,
    scan_status: "clean",
    has_thumbnail: true,
    captured_at: null,
    created_at: "2027-01-10T09:00:00Z",
    ...overrides,
  };
}

export function issueItemFixture(overrides: Partial<Schemas["IssueListItem"]> = {}): Schemas["IssueListItem"] {
  return {
    id: "i-leak",
    reference: "ISS-00001",
    title: "Leak under the kitchen sink",
    category: "plumbing",
    status: "submitted",
    priority: "normal",
    property_id: "p-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    tenancy_id: "t-riverside",
    reported_at: "2027-01-14T10:30:00Z",
    last_activity_at: "2027-01-14T10:30:00Z",
    handler_name: null,
    file_count: 0,
    ...overrides,
  };
}

export function issueFixture(overrides: Partial<Schemas["IssueOut"]> = {}): Schemas["IssueOut"] {
  return {
    ...issueItemFixture(),
    description: "Water drips from the trap when the tap runs.",
    reported_by: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
    resolved_at: null,
    files: [],
    handler_user_id: null,
    tenancy_status: "active",
    can_update: true,
    can_comment: true,
    can_reopen: false,
    allowed_statuses: ["under_review", "action_being_arranged", "in_progress", "awaiting_completion", "resolved"],
    ...overrides,
  };
}

export function issueUpdateFixture(overrides: Partial<Schemas["IssueUpdateOut"]> = {}): Schemas["IssueUpdateOut"] {
  return {
    id: "u-1",
    kind: "comment",
    author: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
    from_status: null,
    to_status: null,
    priority: null,
    handler_name: null,
    body: "It is getting worse.",
    blanked: false,
    files: [],
    created_at: "2027-01-14T11:00:00Z",
    ...overrides,
  };
}

export function complaintItemFixture(overrides: Partial<Schemas["ComplaintListItem"]> = {}): Schemas["ComplaintListItem"] {
  return {
    level: "full",
    id: "c-fees",
    reference: "CMP-00001",
    title: "Unexpected admin fee",
    category: "fees_charges",
    status: "submitted",
    property_id: "p-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    received_on: "2027-01-14",
    response_due_on: "2027-02-11",
    overdue: false,
    outcome: null,
    closed_at: null,
    last_activity_at: "2027-01-14T10:30:00Z",
    handler_name: null,
    ...overrides,
  };
}

export function complaintFixture(overrides: Partial<Schemas["ComplaintOut"]> = {}): Schemas["ComplaintOut"] {
  return {
    ...complaintItemFixture(),
    level: "full",
    last_activity_at: "2027-01-14T10:30:00Z",
    title: "Unexpected admin fee",
    tenancy_id: "t-riverside",
    description: "I was charged a fee that was not in my agreement.",
    complainant: { name: "Sarah Williams", is_me: false },
    recorded_by_role: "Tenant",
    files: [],
    handler_user_id: null,
    escalated_at: null,
    tenancy_status: "active",
    can_comment: true,
    can_manage: true,
    ...overrides,
  };
}

export function complaintSummaryFixture(overrides: Partial<Schemas["ComplaintSummaryOut"]> = {}): Schemas["ComplaintSummaryOut"] {
  return {
    level: "summary",
    id: "c-fees",
    reference: "CMP-00001",
    category: "fees_charges",
    status: "acknowledged",
    property_id: "p-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    received_on: "2027-01-14",
    response_due_on: "2027-02-11",
    overdue: true,
    outcome: null,
    closed_at: null,
    ...overrides,
  };
}

export function complaintUpdateFixture(overrides: Partial<Schemas["ComplaintUpdateOut"]> = {}): Schemas["ComplaintUpdateOut"] {
  return {
    id: "cu-1",
    kind: "comment",
    visibility: "shared",
    author: { name: "Sarah Williams", role_label: "Tenant", is_me: false },
    from_status: null,
    to_status: null,
    response_due_on: null,
    outcome: null,
    handler_name: null,
    body: "Any news?",
    blanked: false,
    files: [],
    created_at: "2027-01-15T09:00:00Z",
    ...overrides,
  };
}

// ---- Inspections (8b) ----
export function inspectionItemFixture(overrides: Partial<Schemas["InspectionListItem"]> = {}): Schemas["InspectionListItem"] {
  return {
    id: "ins-1",
    reference: "INS-00001",
    purpose: "routine",
    purpose_label: "",
    status: "scheduled",
    property_id: "p-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    tenancy_id: "t-riverside",
    planned_on: "2027-01-20",
    time_from: "10:00:00",
    time_to: "12:00:00",
    latest_version: null,
    tenant_response: "none",
    bucket_flags: ["upcoming"],
    last_activity_at: "2027-01-14T10:30:00Z",
    purged: false,
    ...overrides,
  };
}

export function inspectionFixture(overrides: Partial<Schemas["InspectionOut"]> = {}): Schemas["InspectionOut"] {
  return {
    ...inspectionItemFixture(),
    level: "manage",
    tenancy_status: "active",
    notice_message: "Please leave the hall clear.",
    request: null,
    tenant_response_at: null,
    tenant_response_note: "",
    scheduled_by_label: "Emma Carter",
    tenant_comments_enabled: false,
    completed_at: null,
    closed_reason: "",
    has_draft: false,
    can_schedule: true,
    can_cancel: true,
    can_decline: false,
    can_mark_missed: false,
    can_reply: false,
    can_edit_report: true,
    can_comment: true,
    can_share: false,
    purged_at: null,
    created_at: "2027-01-10T09:00:00Z",
    ...overrides,
  };
}

export function inspectionUpdateFixture(overrides: Partial<Schemas["InspectionUpdateOut"]> = {}): Schemas["InspectionUpdateOut"] {
  return {
    id: "iu-1",
    kind: "comment",
    visibility: "everyone",
    author: { name: "Emma Carter", role_label: "Agent", is_me: false },
    planned_on: null,
    time_from: null,
    time_to: null,
    response: null,
    report_version: null,
    comments_enabled: null,
    follow_up_id: null,
    issue_reference: null,
    body: "",
    blanked: false,
    created_at: "2027-01-14T10:30:00Z",
    ...overrides,
  };
}

export function reportItemFixture(overrides: Partial<Schemas["ReportListItem"]> = {}): Schemas["ReportListItem"] {
  return {
    version: 1,
    conducted_on: "2027-01-20",
    published_at: "2027-01-21T09:00:00Z",
    published_by: "Emma Carter",
    shared_with_tenants_at: null,
    change_note: "",
    observations_total: 1,
    my_acknowledgement: null,
    purged: false,
    ...overrides,
  };
}

export function followUpFixture(overrides: Partial<Schemas["FollowUpOut"]> = {}): Schemas["FollowUpOut"] {
  return {
    id: "fu-1",
    inspection_id: "ins-1",
    inspection_reference: "INS-00001",
    property_id: "p-riverside",
    address: "24 Riverside Apartments, London E14 2AB",
    room_name: "Bathroom",
    observation_text: "Dripping tap",
    severity: "attention",
    raised_in_version: 1,
    in_latest_version: true,
    status: "open",
    done_note: "",
    done_by_name: null,
    done_at: null,
    issue: null,
    created_at: "2027-01-21T09:00:00Z",
    ...overrides,
  };
}

/** Report content is free-form JSON in the API schema (`Record<string, never>` in the client
 * types), so fixtures cast the shape the editor and the report page read. */
export function reportContent(content: { rooms: unknown[]; meters: unknown[] }): Schemas["DraftOut"]["content"] {
  return content as unknown as Schemas["DraftOut"]["content"];
}

export function draftFixture(overrides: Partial<Schemas["DraftOut"]> = {}): Schemas["DraftOut"] {
  const room = (id: string, name: string) => ({ id, name, condition: null, notes: "", inventory_changes: "", photo_ids: [], observations: [] });
  return {
    revision: 0,
    conducted_on: null,
    attendees: "",
    tenant_present: "not_recorded",
    summary: "",
    content: reportContent({ rooms: [room("00000000-0000-4000-8000-000000000001", "Kitchen"), room("00000000-0000-4000-8000-000000000002", "Bathroom")], meters: [] }),
    files: [],
    next_version: 1,
    can_start_from_previous: false,
    updated_at: null,
    updated_by_name: null,
    ...overrides,
  };
}

export function reportFixture(overrides: Partial<Schemas["app__inspections__schemas__ReportOut"]> = {}): Schemas["app__inspections__schemas__ReportOut"] {
  return {
    version: 1,
    total_versions: 1,
    latest: true,
    conducted_on: "2027-01-20",
    attendees: "Emma Carter, Liam Patel",
    tenant_present: "yes",
    summary: "The flat is in good order.",
    content: reportContent({
      rooms: [
        {
          id: "00000000-0000-4000-8000-000000000001",
          name: "Bathroom",
          condition: "fair",
          notes: "Grout needs cleaning",
          inventory_changes: "",
          photo_ids: ["ph-1"],
          observations: [{ id: "00000000-0000-4000-8000-000000000011", text: "Dripping tap", severity: "attention", follow_up: true, photo_ids: [] }],
        },
      ],
      meters: [{ id: "00000000-0000-4000-8000-000000000021", type: "electricity", label: "Main", serial: "E123", reading: "012345.6", unit: "kWh", photo_id: null }],
    }),
    files: [evidenceFixture({ id: "ph-1", display_filename: "bath.jpg", captured_at: "2027-01-20T10:15:00Z", created_at: "2027-01-20T11:00:00Z" })],
    published_at: "2027-01-21T09:00:00Z",
    published_by: "Emma Carter",
    shared_with_tenants_at: null,
    change_note: "",
    observations_total: 1,
    observations_new: 1,
    acknowledgements: [],
    my_acknowledgement: null,
    can_acknowledge: false,
    can_share: false,
    purged: false,
    ...overrides,
  };
}

// ---- Rent (6a) ----

export function rentAccountFixture(overrides: Partial<Schemas["RentAccountOut"]> = {}): Schemas["RentAccountOut"] {
  return {
    tenancy_id: "t-1",
    tenancy_status: "active",
    tracked: true,
    purged: false,
    rent_pence: 185000,
    rent_frequency: "monthly",
    first_due_on: "2027-01-01",
    opening: null,
    balance_pence: 92500,
    arrears_pence: 92500,
    next_due_on: "2027-04-01",
    next_due_pence: 185000,
    today: "2027-03-10",
    earliest_entry_on: "2026-01-01",
    latest_adjustment_on: "2028-03-10",
    can_set_up: false,
    can_change_setup: false,
    can_record: true,
    reminders_paused: false,
    reminders_pause_note: "",
    can_pause: true,
    ...overrides,
  };
}

export function rentEntryFixture(overrides: Partial<Schemas["RentEntryOut"]> = {}): Schemas["RentEntryOut"] {
  return {
    id: "e-1",
    tenancy_id: "t-1",
    kind: "payment",
    amount_pence: 92500,
    effective_on: "2027-03-02",
    method: "bank_transfer",
    reference: "BACS 0042",
    note: "",
    receipt_number: "RCT-00012",
    recorded_by: "Sam Staff",
    recorded_at: "2027-03-02T10:00:00Z",
    reversed: false,
    reversed_at: null,
    reversed_by: null,
    reversal_reason: "",
    status: null,
    outstanding_pence: null,
    can_reverse: true,
    ...overrides,
  };
}

export function rentRowFixture(overrides: Partial<Schemas["RentRowOut"]> = {}): Schemas["RentRowOut"] {
  return {
    id: "t-1",
    property_id: "p-1",
    address: "12 Elm Street, London E1 6AN",
    lead_tenant_name: "Tom Tenant",
    tenancy_status: "active",
    tracked: true,
    rent_pence: 185000,
    rent_frequency: "monthly",
    next_due_on: "2027-04-01",
    next_due_pence: 40000,
    balance_pence: 92500,
    arrears_pence: 92500,
    ...overrides,
  };
}

export function receiptFixture(overrides: Partial<Schemas["ReceiptOut"]> = {}): Schemas["ReceiptOut"] {
  return {
    id: "e-1",
    tenancy_id: "t-1",
    number: "RCT-00012",
    received_on: "2027-03-02",
    amount_pence: 92500,
    method: "bank_transfer",
    reference: "BACS 0042",
    property_address: "12 Elm Street, London E1 6AN",
    tenant_names: ["Tom Tenant"],
    workspace_name: "Prime Lettings",
    recorded_by: "Agent",
    recorded_at: "2027-03-02T10:00:00Z",
    cancelled: false,
    cancelled_at: null,
    ...overrides,
  };
}

export function depositFixture(overrides: Partial<Schemas["DepositOut"]> = {}): Schemas["DepositOut"] {
  return {
    tenancy_id: "t-riverside",
    tenancy_status: "active",
    recorded: true,
    purged: false,
    amount_pence: 120000,
    received_on: "2027-01-01",
    held_by: "scheme",
    scheme_name: "Deposit Protection",
    reference: "DP-0042",
    protected_on: null,
    information_given_on: null,
    note: "Paid with the first month",
    unprotected_notice: true,
    updated_by: "Emma Carter",
    updated_at: "2027-01-02T10:00:00Z",
    today: "2027-03-10",
    earliest_received_on: "2026-01-01",
    files: [],
    carried_to_renewal: false,
    carried_from_earlier_tenancy: false,
    carried_from_tenancy_id: null,
    can_record: false,
    can_edit: true,
    can_add_files: true,
    ...overrides,
  };
}


export function deductionFixture(overrides: Partial<Schemas["DeductionOut"]> = {}): Schemas["DeductionOut"] {
  return {
    id: "d-1",
    property_id: "p-1",
    dated_on: "2027-03-05",
    category: "management_fee",
    description: "Management fee March",
    amount_pence: 18500,
    recorded_by: "Emma Carter",
    recorded_at: "2027-03-05T10:00:00Z",
    reversed: false,
    reversed_at: null,
    reversed_by: null,
    reversal_reason: "",
    can_reverse: true,
    ...overrides,
  };
}

export function statementFixture(overrides: Partial<Schemas["StatementOut"]> = {}): Schemas["StatementOut"] {
  return {
    landlord_id: "u-lorna",
    landlord_name: "Lorna Landlord",
    workspace_name: "Prime Property Management",
    period_from: "2027-03-01",
    period_to: "2027-03-10",
    produced_at: "2027-03-10T09:30:00Z",
    properties: [
      {
        property_id: "p-1",
        address: "1 High Street, London E1 1AA",
        shared: true,
        payments: [
          { id: "e-1", tenancy_id: "t-1", received_on: "2027-03-01", receipt_number: "RCT-00012", method: "bank_transfer", lead_tenant_name: "Tom Tenant", amount_pence: 185000, reversed: false },
          { id: "e-2", tenancy_id: "t-1", received_on: "2027-03-02", receipt_number: "RCT-00013", method: "cash", lead_tenant_name: "Tom Tenant", amount_pence: 5000, reversed: true },
        ],
        deductions: [deductionFixture()],
        received_pence: 185000,
        deductions_pence: 18500,
        net_pence: 166500,
      },
    ],
    received_pence: 185000,
    deductions_pence: 18500,
    net_pence: 166500,
    can_add_deduction: true,
    ...overrides,
  };
}

export function landlordFixture(overrides: Partial<Schemas["StatementLandlordOut"]> = {}): Schemas["StatementLandlordOut"] {
  return { user_id: "u-lorna", name: "Lorna Landlord", properties: 1, ...overrides };
}

// ---- Agency onboarding, People and the operator console (sub-project 12) ----

/** The active workspace as a person who manages it reads it (`details` is null for everyone else). */
export function workspaceFixture(overrides: Partial<Schemas["WorkspaceOut"]> = {}): Schemas["WorkspaceOut"] {
  return {
    id: "00000000-0000-0000-0000-00000000aa01",
    name: "Prime Property Management",
    kind: "agency",
    public_label: "Prime Lettings",
    status: "active",
    advertising_status: "approved",
    details: workspaceDetails(),
    ...overrides,
  };
}

export function workspaceDetails(overrides: Partial<Schemas["WorkspaceDetailsOut"]> = {}): Schemas["WorkspaceDetailsOut"] {
  return {
    advertising_note: "",
    suspension_note: "",
    contact_email: "office@example.com",
    contact_phone: "020 7946 0000",
    office_address: "1 High Street, London",
    office_postcode: "E14 5AB",
    redress_scheme: "tpo",
    redress_number: "T01234",
    cmp_state: "member",
    cmp_scheme: "propertymark",
    cmp_number: "C0123",
    fees_url: "https://prime.example.com/fees",
    terms_accepted_at: "2026-12-01T09:00:00Z",
    ...overrides,
  };
}

/** What `POST /agencies` answers: a new agency always starts waiting for review. */
export function agencyCreatedFixture(overrides: Partial<WorkspaceCreated["workspace"]> = {}): WorkspaceCreated {
  return {
    workspace: workspaceFixture({ advertising_status: "waiting", ...overrides }),
    membership_id: "00000000-0000-0000-0000-0000000000a1",
  };
}

export function pendingInvite(overrides: Partial<Schemas["PendingInviteOut"]> = {}): Schemas["PendingInviteOut"] {
  return {
    membership_id: "00000000-0000-0000-0000-0000000000c1",
    agency_name: "Prime Property Management",
    agency_kind: "agency",
    role: "agency_staff",
    invited_at: "2026-12-20T10:00:00Z",
    expires_at: "2026-12-27T10:00:00Z",
    agency_status: "active",
    ...overrides,
  };
}

export function peopleRow(overrides: Partial<Schemas["PeopleRowOut"]> = {}): Schemas["PeopleRowOut"] {
  return {
    membership_id: "m-sam",
    user_id: "u-sam",
    full_name: "Sam Staff",
    email: "sam@example.com",
    role: "agency_staff",
    state: "active",
    invited_at: "2026-12-01T09:00:00Z",
    invite_expires_at: null,
    since: "2026-12-02T09:00:00Z",
    properties: 0,
    tenancies: 0,
    is_you: false,
    ...overrides,
  };
}

export function peoplePage(items: Schemas["PeopleRowOut"][], overrides: Partial<Schemas["PeoplePageOut"]> = {}): Schemas["PeoplePageOut"] {
  const pending = items.filter((i) => i.state === "invited" || i.state === "invite_expired").length;
  return { items, page: 1, total: items.length, total_pages: 1, pending, ...overrides };
}

const AGENCY_STEPS = ["details", "team", "landlord", "property", "tenancy", "listing"];
const OWNER_STEPS = ["property", "tenancy", "listing"];

/** The Get started list: six steps for an agency, three for a self-managed workspace (spec 8.1). */
export function gettingStarted(done: string[] = [], { dismissed = false, selfManaged = false } = {}): Schemas["GettingStartedOut"] {
  const keys = selfManaged ? OWNER_STEPS : AGENCY_STEPS;
  return { dismissed, steps: keys.map((key) => ({ key, done: done.includes(key) })) };
}

export const OPERATOR_PERMS = [
  "marketplace.listings.moderate", "marketplace.listings.view", "marketplace.reports.view",
  "platform.accounts.lookup", "platform.activity.view", "platform.operators.manage",
  "platform.workspaces.manage", "platform.workspaces.view",
];

/** An operator: with no membership by default (they land in the operator area). */
export function operatorMe(withMembership = false, operator_permissions: string[] = OPERATOR_PERMS): Me {
  const base = meFixture("agency_admin");
  return withMembership
    ? { ...base, operator_permissions }
    : { ...base, memberships: [], active_membership_id: null, permissions: [], operator_permissions };
}

/** A workspace as the operator console shows it: an agency that is waiting to advertise. */
export function operatorWorkspace(overrides: Partial<Schemas["OperatorWorkspaceOut"]> = {}): Schemas["OperatorWorkspaceOut"] {
  return {
    ...workspaceDetails(),
    id: "ws-prime",
    name: "Prime Property Management",
    public_label: "Prime Lettings",
    owner_name: null,
    kind: "agency",
    status: "active",
    advertising_status: "waiting",
    created_at: "2026-12-20T09:00:00Z",
    admins: 1,
    staff: 2,
    properties: 14,
    active_tenancies: 9,
    live_listings: 0,
    last_team_sign_in: "2026-12-22T08:00:00Z",
    same_name_workspaces: 0,
    people: [{ user_id: "u1", full_name: "Emma Carter", email: "emma.carter@example.test", role: "agency_admin", state: "active" }],
    listings: [],
    history: [],
    ...overrides,
  };
}

/** A private landlord's workspace as the operator console shows it: no contact or scheme details. */
export function operatorLandlordWorkspace(overrides: Partial<Schemas["OperatorWorkspaceOut"]> = {}): Schemas["OperatorWorkspaceOut"] {
  return operatorWorkspace({
    ...workspaceDetails({
      contact_email: "", contact_phone: "", office_address: "", office_postcode: "", redress_scheme: null, redress_number: "",
      cmp_state: "not_recorded", cmp_scheme: null, cmp_number: "", fees_url: "", terms_accepted_at: null,
    }),
    id: "ws-carter",
    name: "My properties",
    public_label: "Private landlord",
    owner_name: "Jane Carter",
    kind: "self_managed",
    advertising_status: "approved",
    admins: 1,
    staff: 0,
    properties: 2,
    active_tenancies: 1,
    live_listings: 1,
    people: [{ user_id: "u-jane", full_name: "Jane Carter", email: "jane.carter@example.test", role: "owner_landlord", state: "active" }],
    ...overrides,
  });
}

export const OPERATOR_OVERVIEW: Schemas["OverviewOut"] = {
  agencies: { active: 12, suspended: 1 },
  landlords: { active: 30, suspended: 0 },
  waiting_to_advertise: 3,
  open_report_listings: 2,
  new_7_days: 4,
  new_30_days: 9,
};
