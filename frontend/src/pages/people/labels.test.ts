import { countLine, dateLine, GROUPS, historyLabel, INVITE_ROLES, STATE_FILTER, STATE_LABELS, STATE_TONES } from "./labels";

const base = { invited_at: "2026-12-20T10:00:00Z", invite_expires_at: "2026-12-27T10:00:00Z", since: "2026-12-20T10:00:00Z" };

test("each state has its words and its line of dates", () => {
  expect(STATE_LABELS).toEqual({
    not_invited: "Not invited",
    invited: "Invited",
    invite_expired: "Invite expired",
    active: "Active",
    removed: "Access removed",
  });
  expect(dateLine({ ...base, state: "invited" })).toBe("Invited 20 Dec 2026 - expires 27 Dec 2026");
  expect(dateLine({ ...base, state: "invite_expired" })).toBe("Invite expired 27 Dec 2026");
  expect(dateLine({ ...base, state: "not_invited", invited_at: null, invite_expires_at: null })).toBe("Added 20 Dec 2026 - not invited");
  expect(dateLine({ ...base, state: "active" })).toBe("Active since 20 Dec 2026");
  expect(dateLine({ ...base, state: "removed" })).toBe("Access removed 20 Dec 2026");
});

test("every state has a badge tone and a place in the filter, which starts with All", () => {
  expect(Object.keys(STATE_TONES).sort()).toEqual(Object.keys(STATE_LABELS).sort());
  expect(STATE_FILTER.map((o) => o.label)).toEqual(["All", "Not invited", "Invited", "Invite expired", "Active", "Access removed"]);
  expect(STATE_FILTER[0].value).toBe("");
  expect(GROUPS.map((g) => [g.key, g.label])).toEqual([["team", "Team"], ["landlords", "Landlords"], ["tenants", "Tenants"]]);
});

test("landlords and tenants show what they are linked to", () => {
  expect(countLine("landlords", { properties: 0, tenancies: 0 })).toBe("No properties yet");
  expect(countLine("landlords", { properties: 1, tenancies: 0 })).toBe("1 property");
  expect(countLine("landlords", { properties: 3, tenancies: 0 })).toBe("3 properties");
  expect(countLine("tenants", { properties: 0, tenancies: 1 })).toBe("1 tenancy");
  expect(countLine("tenants", { properties: 0, tenancies: 2 })).toBe("2 tenancies");
  expect(countLine("team", { properties: 0, tenancies: 0 })).toBeNull();
});

test("access history is put into words", () => {
  expect(historyLabel("member.add")).toBe("Added");
  expect(historyLabel("member.invite")).toBe("Invited");
  expect(historyLabel("member.resend_invite")).toBe("Invite resent");
  expect(historyLabel("membership.activate")).toBe("Joined");
  expect(historyLabel("member.remove")).toBe("Access removed");
  expect(historyLabel("member.restore")).toBe("Access restored");
  expect(historyLabel("member.role_change", "agency_admin")).toBe("Made admin");
  expect(historyLabel("member.role_change", "agency_staff")).toBe("Made staff");
  expect(historyLabel("member.leave")).toBe("Left");
});

test("the invite choices explain each role", () => {
  expect(INVITE_ROLES.map((r) => [r.role, r.title])).toEqual([
    ["agency_admin", "Admin"],
    ["agency_staff", "Staff"],
    ["landlord", "Landlord"],
  ]);
  expect(INVITE_ROLES[1].help).toBe(
    "Manages properties, tenancies, listings, repairs and rent. Can add landlords. Cannot invite or remove team members or change agency settings.",
  );
});
