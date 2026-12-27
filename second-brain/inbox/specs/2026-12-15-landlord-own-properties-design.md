# Landlords manage their own properties inside an agency - design

Date: 2026-12-15. Status: approved approach (approach 1, "own" permissions).

## Why

The product blueprint gives the landlord "Create property listing: Yes" (section 3), and its
lifecycle step 1 reads "A landlord or authorised agency creates a property profile and
publishes a listing". Section 4 lists "Create or approve a listing" as a landlord action.

Today a landlord who works with an agency (role `landlord`) can only view the properties they
are linked to, decide applications where the property says "landlord decides", and change who
decides. Only agency admins, agency staff and private-landlord owners can add or edit
properties and run listings. This change closes that gap. Private-landlord workspaces
(`owner_landlord`) are unchanged.

## Decisions

- A landlord can **add a property** to their agency, **edit its details**, and **run its
  listing** (create, edit, photos, publish, close).
- A landlord's listing **goes live straight away**. There is no agency approval step. The
  agency sees landlord-added properties and listings immediately and can edit or close them.
- Archiving a property, managing its landlords, setting the primary landlord, tenancies and
  the team stay with the agency.
- `properties.manage` and `listings.manage` keep their current meaning: agency-wide. Landlords
  get two new permissions that only ever reach properties they are linked to.

## Permissions

Migration `0012_landlord_own_properties`:

| Permission | Meaning | Granted to |
|---|---|---|
| `properties.manage_own` | Add a property (caller becomes its primary landlord); edit properties the caller is a landlord of | `landlord` |
| `listings.manage_own` | Every listing action on listings of properties the caller is a landlord of | `landlord` |

The migration only inserts rows into `permissions` and `role_permissions`; its downgrade
removes them.

## Behaviour

A request is allowed when the caller has the agency-wide permission, or has the `_own`
permission **and** is a landlord of the property concerned (`property_landlords`). For an id the
caller cannot see, the answer is 404, as today.

| Endpoint | Agency-wide permission | Landlord with `_own` |
|---|---|---|
| `POST /properties` | `properties.manage` | Allowed; rules below |
| `PATCH /properties/{id}` | `properties.manage` | Own properties only |
| `POST /properties/{id}/archive` | `properties.manage` | Refused (403) |
| `POST/DELETE /properties/{id}/landlords...`, `PUT .../primary` | `properties.manage` | Refused (403) |
| `GET /listings` | `listings.manage` | Listings of own properties only (existing `ListingResolver` rule) |
| `POST /properties/{id}/listing` | `listings.manage` | Own properties only |
| `GET/PATCH /listings/{id}`, `publish`, `close`, all photo routes | `listings.manage` | Own properties only |

### Adding a property as a landlord

- The caller becomes the property's only landlord, marked primary.
- `landlord` in the request must be omitted or null; anything else is 422 on the `landlord`
  field with "You are the landlord of properties you add".
- `approval_authority` must be `landlord` (the default); anything else is 422 on that field
  with "Properties you add start with you deciding applications". The landlord can change it
  afterwards with the existing approval setting, which they already may use.
- Audit: `property.create` and `property.landlord_add`, actor the landlord, as today.

### Visibility

`PropertyResolver` is unchanged in rule: agency-wide only for `properties.manage`, otherwise
properties the caller is a landlord of. `ListingResolver` already follows the same rule for
`listings.manage`.

### Isolation and audit

- Row-level security still scopes everything to the agency.
- A landlord acting on another landlord's property gets 404 and the attempt is audited the
  same way other denials are.
- The route isolation matrix lists the new allowed and refused landlord cases.

## Frontend

- Landlord sidebar gains **Listings** (`/listings`).
- `can()` checks accept either permission: "Add property" and "Edit" show for
  `properties.manage` or `properties.manage_own`; listing actions for `listings.manage` or
  `listings.manage_own`. No per-record flags are needed: a landlord only ever sees properties
  they are linked to, so a visible property is always one they may edit.
- The add-property form hides the "Landlord" and "Who decides applications" fields for a
  landlord and explains: "You will be this property's landlord and decide its applications."
- Archive, landlord management, set-primary and tenancy actions stay hidden for landlords.
- Wording stays agency wording ("your agency"), since these landlords are in an agency.

## Testing

Test first for every rule:

- Backend: landlord adds a property (becomes primary, landlord decides); 422 for another
  landlord or agency authority; edits own property, 404 on another landlord's; 403 on archive and
  landlord management; full listing lifecycle on own property; 404 on another landlord's listing;
  `GET /listings` returns only own; agency admin and staff see and can edit the landlord's
  property and listing; owners unchanged; isolation matrix updated; OpenAPI regenerated.
- Frontend: landlord sees Add property, Edit, Listings and the listing editor on own property;
  form hides the two fields; archive and landlord management hidden; agency and owner screens
  unchanged.
- Live: one browser run of the landlord flow against the local stack.

## Out of scope

- Agency approval of landlord listings.
- Landlords withdrawing an agency's access, and splitting agency staff permissions by area
  (both in the blueprint, both later).
- Landlord-created tenancies.
