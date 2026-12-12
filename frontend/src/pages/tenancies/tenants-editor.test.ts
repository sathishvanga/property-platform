import { tenancyFixture, TENANT_SARAH, TENANT_TOM_INVITE } from "@/test/fixtures";
import { rowsFromTenancy, toTenantIn, validateTenants, type TenantRow } from "./TenantsEditor";

const existing = (userId: string, isLead = false): TenantRow => ({ key: userId, mode: "existing", userId, fullName: "", email: "", isLead });
const invite = (email: string, isLead = false): TenantRow => ({ key: email, mode: "new", userId: "", fullName: "Tom Reid", email, isLead });

test("needs at least one tenant and exactly one lead", () => {
  expect(validateTenants([])).toEqual({ tenants: "Add at least one tenant" });
  expect(validateTenants([existing("u-1"), existing("u-2")])).toEqual({ tenants: "Choose one lead tenant" });
  expect(validateTenants([existing("u-1", true), existing("u-2", true)])).toEqual({ tenants: "Choose one lead tenant" });
  expect(validateTenants([existing("u-1", true), invite("tom@example.test")])).toEqual({});
});

test("row level errors use the API field paths", () => {
  expect(
    validateTenants([
      existing("", true),
      existing("u-2"),
      existing("u-2"),
      { ...invite("bad"), fullName: " " },
      invite("Tom@Example.test"),
      invite("tom@example.test"),
    ]),
  ).toEqual({
    "tenants.0.user_id": "Choose a person",
    "tenants.2.user_id": "This person is already a tenant",
    "tenants.3.full_name": "Enter the tenant's full name",
    "tenants.3.email": "Enter a valid email address, like name@example.com",
    "tenants.5.email": "This email is already used for another tenant",
  });
});

test("converts rows to and from the API shapes", () => {
  const rows = rowsFromTenancy(tenancyFixture({ status: "draft", tenants: [TENANT_SARAH, TENANT_TOM_INVITE] }));
  expect(rows.map((r) => [r.mode, r.userId, r.fullName, r.email, r.isLead])).toEqual([
    ["existing", "u-sarah", "Sarah Williams", "sarah@example.test", true],
    ["new", "", "Tom Reid", "tom@example.test", false],
  ]);
  expect(rows.map(toTenantIn)).toEqual([
    { user_id: "u-sarah", full_name: null, email: null, is_lead: true },
    { user_id: null, full_name: "Tom Reid", email: "tom@example.test", is_lead: false },
  ]);
});
