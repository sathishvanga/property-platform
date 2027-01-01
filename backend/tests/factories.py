import json
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from app.marketplace.sync import sync_marketplace_listing


async def create_agency(
    engine: AsyncEngine, name: str | None = None, slug: str | None = None
) -> UUID:
    name = name or f"Agency {uuid.uuid4().hex[:6]}"
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO agencies (name, slug, public_label) VALUES (:n, :s, :n) "
                    "RETURNING id"
                ),
                {"n": name, "s": slug or f"agency-{uuid.uuid4().hex[:12]}"},
            )
        ).scalar_one()


async def create_self_managed_workspace(
    engine: AsyncEngine,
    owner_user_id: UUID,
    *,
    name: str = "My properties",
    public_label: str = "Private landlord",
    approved: bool = True,
) -> tuple[UUID, UUID]:
    """(agency_id, membership_id) of a new self-managed workspace, made the way the API makes
    it: through the SECURITY DEFINER function, with the transaction scoped to the owner. It may
    advertise already unless `approved` is false, which leaves it waiting as a new one is."""
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, true)"), {"u": str(owner_user_id)}
        )
        row = (
            await conn.execute(
                text(
                    "SELECT agency_id, membership_id "
                    "FROM create_self_managed_workspace(:o, :n, :l)"
                ),
                {"o": owner_user_id, "n": name, "l": public_label},
            )
        ).one()
    if approved:
        await set_workspace_state(engine, row[0], advertising_status="approved")
    return row[0], row[1]


async def workspace_owner(engine: AsyncEngine, agency_id: UUID) -> tuple[UUID, UUID, str]:
    """(user_id, membership_id, cognito_sub) of a self-managed workspace's owner."""
    async with engine.connect() as conn:
        await _scoped(conn, agency_id)
        row = (
            await conn.execute(
                text(
                    "SELECT u.id, m.id, u.cognito_sub FROM agencies a "
                    "JOIN users u ON u.id = a.owner_user_id "
                    "JOIN memberships m ON m.agency_id = a.id AND m.user_id = u.id "
                    "JOIN roles r ON r.id = m.role_id AND r.key = 'owner_landlord' "
                    "WHERE a.id = :a"
                ),
                {"a": agency_id},
            )
        ).one()
        return row[0], row[1], row[2]


async def create_user(
    engine: AsyncEngine,
    email: str | None = None,
    sub: str | None = None,
    full_name: str = "Test User",
) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO users (cognito_sub, email, full_name) "
                    "VALUES (:s, :e, :f) RETURNING id"
                ),
                {
                    "s": sub or f"sub-{uuid.uuid4()}",
                    "e": email or f"user-{uuid.uuid4().hex[:10]}@example.test",
                    "f": full_name,
                },
            )
        ).scalar_one()


async def create_membership(
    engine: AsyncEngine,
    agency_id: UUID,
    user_id: UUID,
    role_key: str,
    status: str = "active",
    *,
    accepted: bool | None = None,
) -> UUID:
    """A membership row. `accepted` says whether the person ever held this access (spec 12,
    D47); by default every row but a pending one was. A row that was never accepted carries
    the user's name and email as "what the workspace typed", as an invite would."""
    was_accepted = status != "pending" if accepted is None else accepted
    async with engine.begin() as conn:
        # Set the agency so this also works if the migrator is subject to RLS (e.g. on RDS).
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)}
        )
        current = await conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' "
                "AND table_name = 'memberships' AND column_name = 'accepted_at'"
            )
        )
        if current.first() is None:  # a schema from before migration 0024 (the chain test)
            return (
                await conn.execute(
                    text(
                        "INSERT INTO memberships (agency_id, user_id, role_id, status) "
                        "VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), :s) RETURNING id"
                    ),
                    {"a": agency_id, "u": user_id, "r": role_key, "s": status},
                )
            ).scalar_one()
        return (
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status, accepted_at, "
                    "invite_full_name, invite_email) "
                    "SELECT :a, u.id, (SELECT id FROM roles WHERE key = :r), :s, "
                    "CASE WHEN CAST(:acc AS boolean) THEN now() END, "
                    "left(u.full_name, 200), left(u.email::text, 320) "
                    "FROM users u WHERE u.id = :u RETURNING id"
                ),
                {"a": agency_id, "u": user_id, "r": role_key, "s": status, "acc": was_accepted},
            )
        ).scalar_one()


async def _scoped(conn: AsyncConnection, agency_id: UUID) -> None:
    await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)})


async def create_property(
    engine: AsyncEngine,
    agency_id: UUID,
    *,
    address_line1: str | None = None,
    town: str = "London",
    postcode: str = "E14 5AB",
    jurisdiction: str = "england",
    property_type: str = "flat",
    bedrooms: int = 2,
    bathrooms: int = 1,
    furnishing: str = "furnished",
    approval_authority: str = "landlord",
    reference: str | None = None,
    archived: bool = False,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO properties (agency_id, reference, address_line1, town, postcode, "
                    "jurisdiction, property_type, bedrooms, bathrooms, furnishing, "
                    "approval_authority, archived_at) VALUES (:a, :ref, :l1, :town, :pc, :j, :pt, "
                    ":bed, :bath, :f, :aa, CASE WHEN :arch THEN now() END) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "ref": reference,
                    "l1": address_line1 or f"{uuid.uuid4().int % 900 + 1} Test Street",
                    "town": town,
                    "pc": postcode,
                    "j": jurisdiction,
                    "pt": property_type,
                    "bed": bedrooms,
                    "bath": bathrooms,
                    "f": furnishing,
                    "aa": approval_authority,
                    "arch": archived,
                },
            )
        ).scalar_one()


async def create_landlord_link(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    user_id: UUID,
    *,
    is_primary: bool = True,
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO property_landlords (agency_id, property_id, user_id, is_primary) "
                "VALUES (:a, :p, :u, :prim)"
            ),
            {"a": agency_id, "p": property_id, "u": user_id, "prim": is_primary},
        )


async def create_tenancy(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    *,
    status: str = "draft",
    start_date: date | None = None,
    end_date: date | None = None,
    rent_pence: int = 185000,
    rent_frequency: str = "monthly",
    notice_period_days: int = 30,
    application_id: UUID | None = None,
    approval_required: bool = False,
    renews_tenancy_id: UUID | None = None,
) -> UUID:
    start = start_date or date.today()
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        tenancy_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO tenancies (agency_id, property_id, application_id, status, "
                    "start_date, end_date, rent_pence, rent_frequency, notice_period_days, "
                    "activated_at, ended_on, end_reason, renews_tenancy_id) VALUES (:a, :p, "
                    ":app, :s, :sd, :ed, :rent, :freq, :notice, "
                    "CASE WHEN :s <> 'draft' THEN now() END, "
                    "CASE WHEN :s = 'ended' THEN CAST(:sd AS date) END, "
                    "CASE WHEN :s = 'ended' THEN 'other' END, :renews) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "p": property_id,
                    "app": application_id,
                    "s": status,
                    "sd": start,
                    "ed": end_date,
                    "rent": rent_pence,
                    "freq": rent_frequency,
                    "notice": notice_period_days,
                    "renews": renews_tenancy_id,
                },
            )
        ).scalar_one()
        if status == "draft":  # as the app does: every draft has its agreement
            await conn.execute(
                text(
                    "INSERT INTO agreements (agency_id, tenancy_id, jurisdiction, "
                    "landlord_approval_required) SELECT :a, :t, p.jurisdiction, :req "
                    "FROM properties p WHERE p.id = :p"
                ),
                {"a": agency_id, "t": tenancy_id, "p": property_id, "req": approval_required},
            )
        return tenancy_id


async def add_tenancy_tenant(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    *,
    user_id: UUID | None = None,
    invite_full_name: str | None = None,
    invite_email: str | None = None,
    is_lead: bool = False,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id, "
                    "invite_full_name, invite_email, is_lead) VALUES (:a, :t, :u, :n, :e, :lead) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "u": user_id,
                    "n": invite_full_name,
                    "e": invite_email,
                    "lead": is_lead,
                },
            )
        ).scalar_one()


def random_slug() -> str:
    return secrets.token_hex(6)


async def create_listing(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    *,
    status: str = "draft",
    slug: str | None = None,
    headline: str = "Bright two-bed flat near the river",
    description: str = "A bright flat with a balcony.",
    area_label: str = "Canary Wharf",
    rent_pence: int = 145000,
    rent_frequency: str = "monthly",
    available_from: date | None = None,
    accepting_applications: bool = True,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO listings (agency_id, property_id, slug, status, headline, "
                    "description, area_label, rent_pence, rent_frequency, available_from, "
                    "accepting_applications, published_at, closed_at) VALUES (:a, :p, :slug, :s, "
                    ":h, :d, :area, :rent, :freq, :af, :acc, "
                    "CASE WHEN :s IN ('published', 'closed') THEN now() END, "
                    "CASE WHEN :s = 'closed' THEN now() END) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "p": property_id,
                    "slug": slug or random_slug(),
                    "s": status,
                    "h": headline,
                    "d": description,
                    "area": area_label,
                    "rent": rent_pence,
                    "freq": rent_frequency,
                    "af": available_from or date.today(),
                    "acc": accepting_applications,
                },
            )
        ).scalar_one()


async def create_listing_photo(
    engine: AsyncEngine,
    agency_id: UUID,
    listing_id: UUID,
    *,
    position: int = 0,
    status: str = "ready",
    width: int | None = 1600,
    height: int | None = 1067,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO listing_photos (agency_id, listing_id, position, status, width, "
                    "height) VALUES (:a, :l, :pos, :s, :w, :h) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "l": listing_id,
                    "pos": position,
                    "s": status,
                    "w": width if status == "ready" else None,
                    "h": height if status == "ready" else None,
                },
            )
        ).scalar_one()


async def create_application(
    engine: AsyncEngine,
    agency_id: UUID,
    listing_id: UUID,
    lead_user_id: UUID,
    *,
    status: str = "submitted",
    move_in_date: date | None = None,
    lead_full_name: str = "Lead Applicant",
    lead_email: str | None = None,
    decided_by: UUID | None = None,
    decision_reason: str | None = None,
) -> UUID:
    """An application with its lead person row (kind='lead')."""
    decided = status in ("approved", "rejected")
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        application_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO applications (agency_id, listing_id, property_id, lead_user_id, "
                    "status, move_in_date, decided_by, decided_at, decision_reason, withdrawn_at) "
                    "SELECT :a, l.id, l.property_id, :lead, :s, :mid, :by, "
                    "CASE WHEN :decided THEN now() END, :reason, "
                    "CASE WHEN :s = 'withdrawn' THEN now() END "
                    "FROM listings l WHERE l.id = :l RETURNING id"
                ),
                {
                    "a": agency_id,
                    "l": listing_id,
                    "lead": lead_user_id,
                    "s": status,
                    "mid": move_in_date or date.today() + timedelta(days=30),
                    "by": (decided_by or lead_user_id) if decided else None,
                    "decided": decided,
                    "reason": decision_reason
                    or ("Did not meet criteria" if status == "rejected" else None),
                },
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO application_people (agency_id, application_id, kind, user_id, "
                "full_name, email, employment_status) "
                "VALUES (:a, :app, 'lead', :u, :n, :e, 'employed')"
            ),
            {
                "a": agency_id,
                "app": application_id,
                "u": lead_user_id,
                "n": lead_full_name,
                "e": lead_email or f"lead-{uuid.uuid4().hex[:8]}@example.test",
            },
        )
        return application_id


async def add_application_person(
    engine: AsyncEngine,
    agency_id: UUID,
    application_id: UUID,
    *,
    kind: str,
    full_name: str = "Joint Applicant",
    email: str | None = None,
    user_id: UUID | None = None,
    employment_status: str | None = None,
    annual_income_pence: int | None = None,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO application_people (agency_id, application_id, kind, user_id, "
                    "full_name, email, employment_status, annual_income_pence) "
                    "VALUES (:a, :app, :k, :u, :n, :e, :emp, :inc) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "app": application_id,
                    "k": kind,
                    "u": user_id,
                    "n": full_name,
                    "e": email,
                    "emp": employment_status,
                    "inc": annual_income_pence,
                },
            )
        ).scalar_one()


async def create_application_check(
    engine: AsyncEngine,
    agency_id: UUID,
    person_id: UUID,
    check_type_key: str,
    *,
    status: str = "pending",
    checked_by: UUID | None = None,
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        result = await conn.execute(
            text(
                "INSERT INTO application_checks (agency_id, application_person_id, "
                "check_type_id, status, checked_by, checked_at) SELECT :a, :p, ct.id, :s, :by, "
                "CASE WHEN :s <> 'pending' THEN now() END FROM check_types ct WHERE ct.key = :k"
            ),
            {"a": agency_id, "p": person_id, "s": status, "by": checked_by, "k": check_type_key},
        )
        assert result.rowcount == 1, f"unknown check type {check_type_key}"


async def audit_rows(
    engine: AsyncEngine, agency_id: UUID, action: str | None = None
) -> list[dict[str, Any]]:
    """Audit rows of one agency, oldest first, as dicts (action, outcome, target_id, metadata)."""
    async with engine.connect() as conn:
        await _scoped(conn, agency_id)
        rows = await conn.execute(
            text(
                "SELECT action, outcome, target_type, target_id, metadata, actor_user_id "
                "FROM audit_log WHERE agency_id = :a AND (CAST(:act AS text) IS NULL "
                "OR action = :act) ORDER BY id"
            ),
            {"a": agency_id, "act": action},
        )
        return [dict(r._mapping) for r in rows]


async def set_user_erased(engine: AsyncEngine, user_id: UUID) -> None:
    """Mark a user as erased the way the erasure service will (test shortcut)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE users SET full_name = '', phone = NULL, erased_at = now(), "
                "email = 'erased+' || id::text || '@invalid' WHERE id = :u"
            ),
            {"u": user_id},
        )


# ---- Marketplace (sub-project 5a) ----
# Test sectors use outward codes starting with Q (no real UK postcode area does), unique in the
# test run, so tests sharing the session database never collide.
_USED_SECTORS: set[str] = set()


def new_sector() -> str:
    """A fresh postcode sector such as "QB4X 3"."""
    letters = "ABCDEFGHJKLMNPRSTUWXYZ"
    while True:
        outward = (
            "Q" + secrets.choice(letters) + secrets.choice("0123456789") + secrets.choice(letters)
        )
        sector = f"{outward} {secrets.choice('0123456789')}"
        if sector not in _USED_SECTORS:
            _USED_SECTORS.add(sector)
            return sector


def postcode_in(sector: str, unit: str = "AA") -> str:
    """A full postcode inside `sector`: ("QB4X 3", "AB") -> "QB4X 3AB"."""
    return f"{sector}{unit}"


async def create_postcode_sector(
    engine: AsyncEngine,
    sector: str,
    *,
    town: str,
    lat: float = 53.8,
    lng: float = -1.55,
    postcodes: tuple[str, ...] = (),
) -> None:
    """A postcode sector (and optionally full postcodes in it at the sector centre)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO postcode_sectors (sector, district, town, lat, lng) "
                "VALUES (:s, :d, :t, :lat, :lng) ON CONFLICT (sector) DO UPDATE "
                "SET district = :d, town = :t, lat = :lat, lng = :lng"
            ),
            {"s": sector, "d": sector.split(" ")[0], "t": town, "lat": lat, "lng": lng},
        )
        for postcode in postcodes:
            await conn.execute(
                text(
                    "INSERT INTO postcodes (postcode, sector, lat, lng) "
                    "VALUES (:p, :s, :lat, :lng) ON CONFLICT (postcode) DO NOTHING"
                ),
                {"p": postcode, "s": sector, "lat": lat, "lng": lng},
            )


async def sync_listing(engine: AsyncEngine, agency_id: UUID, listing_id: UUID) -> None:
    """Run the marketplace sync for a listing made by the factories (which bypass the API)."""
    async with AsyncSession(engine) as db:
        async with db.begin():
            await db.execute(
                text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)}
            )
            await sync_marketplace_listing(db, listing_id)


async def marketplace_row(engine: AsyncEngine, listing_id: UUID) -> dict[str, Any] | None:
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT * FROM marketplace_listings WHERE listing_id = :l"), {"l": listing_id}
            )
        ).one_or_none()
    return dict(row._mapping) if row else None


async def make_operator(engine: AsyncEngine, user_id: UUID) -> None:
    """Grant the platform operator role (what `grant-operator` does, without the audit row)."""
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO platform_operators (user_id, created_by) VALUES (:u, 'tests')"),
            {"u": user_id},
        )


async def take_down_row(
    engine: AsyncEngine, agency_id: UUID, listing_id: UUID, operator: UUID, reason: str = "scam"
) -> None:
    """An open take-down written directly, then the copy re-synced (test shortcut)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                "operator_user_id) SELECT id, slug, agency_id, :r, 'Test note', :o "
                "FROM listings WHERE id = :l"
            ),
            {"l": listing_id, "o": operator, "r": reason},
        )
    await sync_listing(engine, agency_id, listing_id)


async def create_viewing(
    engine: AsyncEngine,
    agency_id: UUID,
    listing_id: UUID,
    requester_user_id: UUID,
    *,
    status: str = "requested",
    starts_at: datetime | None = None,
    ended_at: datetime | None = None,
    message: str | None = "Could I see it on a Saturday?",
    staff_note: str | None = None,
    cancel_reason: str = "other",
    confirmed: bool = False,
) -> UUID:
    """A viewing written directly (test shortcut), with the fields its status needs: booked
    statuses get a time (3 days ahead when scheduled, a day ago once ended) booked by the
    requester; `ended_at` is the outcome or cancellation time (default now)."""
    booked = status in ("scheduled", "attended", "no_show")
    if booked and starts_at is None:
        starts_at = datetime.now(UTC) + timedelta(days=3 if status == "scheduled" else -1)
    ended = ended_at or datetime.now(UTC)
    preferred = [{"date": (date.today() + timedelta(days=2)).isoformat(), "part": "morning"}]
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        viewing_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO viewings (agency_id, listing_id, property_id, requester_user_id, "
                    "status, preferred_times, message, starts_at, duration_minutes, scheduled_by, "
                    "scheduled_at, applicant_confirmed_at, outcome_by, outcome_at, staff_note, "
                    "cancelled_by, cancelled_at, cancel_reason) "
                    "SELECT :a, l.id, l.property_id, :u, :s, CAST(:pt AS jsonb), :msg, :starts, "
                    "CASE WHEN :booked THEN 30 END, CASE WHEN :booked THEN CAST(:u AS uuid) END, "
                    "CASE WHEN :booked THEN now() END, CASE WHEN :confirmed THEN now() END, "
                    "CASE WHEN :outcome THEN CAST(:u AS uuid) END, "
                    "CASE WHEN :outcome THEN CAST(:ended AS timestamptz) END, :note, "
                    "CASE WHEN :cancelled THEN CAST(:u AS uuid) END, "
                    "CASE WHEN :cancelled THEN CAST(:ended AS timestamptz) END, "
                    "CASE WHEN :cancelled THEN CAST(:reason AS text) END "
                    "FROM listings l WHERE l.id = :l RETURNING id"
                ),
                {
                    "a": agency_id,
                    "l": listing_id,
                    "u": requester_user_id,
                    "s": status,
                    "pt": json.dumps(preferred),
                    "msg": message,
                    "starts": starts_at,
                    "booked": booked,
                    "confirmed": confirmed,
                    "outcome": status in ("attended", "no_show"),
                    "ended": ended,
                    "note": staff_note,
                    "cancelled": status == "cancelled",
                    "reason": cancel_reason,
                },
            )
        ).scalar_one()
    return viewing_id


AGREEMENT_ORDER = (
    "awaiting_agency_upload",
    "agency_draft_uploaded",
    "awaiting_tenant_signature",
    "signed_document_received",
    "under_agency_review",
    "awaiting_other_signature",
    "completed",
)
PDF_BYTES = b"%PDF-1.7\n% test agreement\n"


async def _insert_agreement_file(
    conn: AsyncConnection,
    agency_id: UUID,
    agreement_id: UUID,
    actor: UUID,
    kind: str,
    *,
    version: int = 1,
    signer_id: UUID | None = None,
    against: UUID | None = None,
    scan_status: str = "clean",
) -> UUID:
    file_id = uuid.uuid4()
    await conn.execute(
        text(
            "INSERT INTO agreement_files (id, agency_id, agreement_id, kind, version_no, "
            "signed_against_file_id, signer_id, uploaded_by, object_key, display_filename, "
            "content_type, size_bytes, sha256, scan_status) VALUES (:id, :a, :ag, :k, :v, "
            ":against, :signer, :by, :key, :name, 'application/pdf', :size, :sha, :scan)"
        ),
        {
            "id": file_id,
            "a": agency_id,
            "ag": agreement_id,
            "k": kind,
            "v": version,
            "against": against,
            "signer": signer_id,
            "by": actor,
            "key": f"agreements/{agency_id}/{agreement_id}/{file_id}",
            "name": f"{kind}.pdf",
            "size": len(PDF_BYTES),
            "sha": "0" * 64,
            "scan": scan_status,
        },
    )
    return file_id


async def set_agreement_state(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    status: str,
    *,
    actor: UUID | None = None,
    landlord_signers: tuple[UUID, ...] = (),
) -> dict[str, Any]:
    """Bring the tenancy's open agreement (from awaiting_agency_upload) to `status` by writing
    its rows directly (test shortcut): an unsigned file once uploaded; one signer per tenancy
    tenant (plus `landlord_signers`) once released; signed copies once received (accepted from
    awaiting_other_signature on, where the landlords' copies stay received); the executed copy
    when completed. Returns the ids written."""
    actor = actor or await create_user(engine)
    step = AGREEMENT_ORDER.index(status)
    out: dict[str, Any] = {"signers": [], "signed": []}
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        agreement_id = (
            await conn.execute(
                text("SELECT id FROM agreements WHERE tenancy_id = :t AND status <> 'cancelled'"),
                {"t": tenancy_id},
            )
        ).scalar_one()
        out["agreement"] = agreement_id
        if step >= 1:
            out["unsigned"] = await _insert_agreement_file(
                conn, agency_id, agreement_id, actor, "unsigned"
            )
            await conn.execute(
                text(
                    "UPDATE agreements SET title = 'Assured shorthold tenancy', "
                    "document_type = 'tenancy_agreement', responsibility_confirmed_at = now(), "
                    "responsibility_confirmed_by = :u, status = 'agency_draft_uploaded', "
                    "landlord_approved_at = CASE WHEN landlord_approval_required AND :rel "
                    "THEN now() END, landlord_approved_by = CASE WHEN "
                    "landlord_approval_required AND :rel THEN CAST(:u AS uuid) END "
                    "WHERE id = :ag"
                ),
                {"u": actor, "ag": agreement_id, "rel": step >= 2},
            )
        if step >= 2:
            tenants = (
                await conn.execute(
                    text(
                        "SELECT id, user_id FROM tenancy_tenants WHERE tenancy_id = :t "
                        "ORDER BY created_at, id"
                    ),
                    {"t": tenancy_id},
                )
            ).all()
            parties = [("tenant", tid, uid) for tid, uid in tenants]
            parties += [("landlord", None, uid) for uid in landlord_signers]
            for party, tenant_id, user_id in parties:
                signer = (
                    await conn.execute(
                        text(
                            "INSERT INTO agreement_signers (agency_id, agreement_id, party, "
                            "tenancy_tenant_id, user_id) VALUES (:a, :ag, :p, :tt, :u) "
                            "RETURNING id"
                        ),
                        {
                            "a": agency_id,
                            "ag": agreement_id,
                            "p": party,
                            "tt": tenant_id,
                            "u": user_id,
                        },
                    )
                ).scalar_one()
                out["signers"].append(signer)
                if step >= 3:
                    signed = await _insert_agreement_file(
                        conn,
                        agency_id,
                        agreement_id,
                        actor,
                        "signed",
                        version=len(out["signed"]) + 1,
                        signer_id=signer,
                        against=out["unsigned"],
                    )
                    out["signed"].append(signed)
                    accepted = step >= 5 and party == "tenant" or step >= 6
                    await conn.execute(
                        text(
                            "UPDATE agreement_signers SET current_file_id = :f, status = :s, "
                            "accepted_at = CASE WHEN :acc THEN now() END, accepted_by = CASE "
                            "WHEN :acc THEN CAST(:u AS uuid) END WHERE id = :id"
                        ),
                        {
                            "f": signed,
                            "s": "accepted" if accepted else "received",
                            "acc": accepted,
                            "u": actor,
                            "id": signer,
                        },
                    )
            await conn.execute(
                text(
                    "UPDATE agreements SET status = :s, released_at = now(), released_by = :u "
                    "WHERE id = :ag"
                ),
                {
                    "s": status if step < 6 else "awaiting_other_signature",
                    "u": actor,
                    "ag": agreement_id,
                },
            )
        if step >= 6:
            out["executed"] = await _insert_agreement_file(
                conn, agency_id, agreement_id, actor, "executed"
            )
            await conn.execute(
                text(
                    "UPDATE agreements SET status = 'completed', completed_at = now(), "
                    "executed_file_id = :f WHERE id = :ag"
                ),
                {"f": out["executed"], "ag": agreement_id},
            )
    return out


async def complete_agreement(engine: AsyncEngine, agency_id: UUID, tenancy_id: UUID) -> None:
    """Make the draft's agreement completed so the tenancy can be activated (test shortcut).
    Does nothing for a tenancy without an open agreement (one that is not a draft)."""
    async with engine.connect() as conn:
        open_one = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM agreements WHERE tenancy_id = :t "
                    "AND status = 'awaiting_agency_upload'"
                ),
                {"t": tenancy_id},
            )
        ).scalar_one()
    if open_one:
        await set_agreement_state(engine, agency_id, tenancy_id, "completed")


async def create_conversation(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    created_by: UUID,
    *,
    tenancy_id: UUID | None = None,
    subject: str = "Boiler access",
    last_message_at: datetime | None = None,
) -> UUID:
    """A conversation without messages: a tenancy conversation when `tenancy_id` is given,
    otherwise a property conversation."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        conversation_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO conversations (agency_id, kind, property_id, tenancy_id, "
                    "subject, created_by, last_message_at) VALUES (:a, :k, :p, :t, :s, :by, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "k": "tenancy" if tenancy_id else "property",
                    "p": property_id,
                    "t": tenancy_id,
                    "s": subject,
                    "by": created_by,
                    "at": last_message_at,
                },
            )
        ).scalar_one()
    return conversation_id


async def create_message(
    engine: AsyncEngine,
    agency_id: UUID,
    conversation_id: UUID,
    sender: UUID,
    *,
    body: str = "Can you come on Tuesday?",
    created_at: datetime | None = None,
) -> UUID:
    """A message, moving the conversation's last_message_at to its time."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        row = (
            await conn.execute(
                text(
                    "INSERT INTO messages (agency_id, conversation_id, sender_user_id, body, "
                    "created_at) VALUES (:a, :c, :s, :b, coalesce(CAST(:at AS timestamptz), "
                    "now())) RETURNING id, created_at"
                ),
                {"a": agency_id, "c": conversation_id, "s": sender, "b": body, "at": created_at},
            )
        ).one()
        await conn.execute(
            text(
                "UPDATE conversations SET last_message_at = greatest(last_message_at, :at) "
                "WHERE id = :c"
            ),
            {"c": conversation_id, "at": row[1]},
        )
    message_id: UUID = row[0]
    return message_id


async def create_attachment(
    engine: AsyncEngine,
    agency_id: UUID,
    conversation_id: UUID,
    uploaded_by: UUID,
    *,
    message_id: UUID | None = None,
    scan_status: str = "clean",
    created_at: datetime | None = None,
    display_filename: str = "photo.pdf",
) -> UUID:
    attachment_id = uuid.uuid4()
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO message_attachments (id, agency_id, conversation_id, message_id, "
                "uploaded_by, object_key, display_filename, content_type, size_bytes, sha256, "
                "scan_status, created_at) VALUES (:id, :a, :c, :m, :by, :key, :name, "
                "'application/pdf', 26, :sha, :scan, coalesce(CAST(:at AS timestamptz), now()))"
            ),
            {
                "id": attachment_id,
                "a": agency_id,
                "c": conversation_id,
                "m": message_id,
                "by": uploaded_by,
                "key": f"messages/{agency_id}/{conversation_id}/{attachment_id}",
                "name": display_filename,
                "sha": "0" * 64,
                "scan": scan_status,
                "at": created_at,
            },
        )
    return attachment_id


async def create_notification(
    engine: AsyncEngine,
    agency_id: UUID,
    recipient: UUID,
    target_id: UUID,
    *,
    type_: str = "message.received",
    category: str = "messages",
    target_type: str = "conversation",
    created_at: datetime | None = None,
    read: bool = False,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        notification_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO notifications (agency_id, recipient_user_id, type, category, "
                    "target_type, target_id, read_at, created_at) VALUES (:a, :u, :t, :c, :tt, "
                    ":tid, CASE WHEN :read THEN now() END, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "u": recipient,
                    "t": type_,
                    "c": category,
                    "tt": target_type,
                    "tid": target_id,
                    "read": read,
                    "at": created_at,
                },
            )
        ).scalar_one()
    return notification_id


# ---- Issues and complaints (sub-project 8a) ----


async def _next_reference(conn: AsyncConnection, agency_id: UUID, kind: str) -> int:
    """The next reference number, taken from the workspace counter as the app does."""
    value: int = (
        await conn.execute(
            text(
                "INSERT INTO record_counters (agency_id, kind, last_value) VALUES (:a, :k, 1) "
                "ON CONFLICT (agency_id, kind) DO UPDATE "
                "SET last_value = record_counters.last_value + 1 RETURNING last_value"
            ),
            {"a": agency_id, "k": kind},
        )
    ).scalar_one()
    return value


async def create_issue(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    reported_by: UUID,
    *,
    tenancy_id: UUID | None = None,
    category: str = "plumbing",
    title: str = "Leaking tap",
    description: str = "The kitchen tap drips all night.",
    status: str = "submitted",
    priority: str = "normal",
    handler_user_id: UUID | None = None,
    last_activity_at: datetime | None = None,
) -> UUID:
    """An issue with its `reported` update, at `status` (a resolved one has resolved_at)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        number = await _next_reference(conn, agency_id, "issue")
        issue_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO issues (agency_id, reference_no, property_id, tenancy_id, "
                    "category, title, description, status, priority, handler_user_id, "
                    "reported_by, resolved_at, last_activity_at) VALUES (:a, :n, :p, :t, :c, "
                    ":ti, :d, :s, :pr, :h, :by, CASE WHEN :s = 'resolved' THEN now() END, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "n": number,
                    "p": property_id,
                    "t": tenancy_id,
                    "c": category,
                    "ti": title,
                    "d": description,
                    "s": status,
                    "pr": priority,
                    "h": handler_user_id,
                    "by": reported_by,
                    "at": last_activity_at,
                },
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, to_status) "
                "VALUES (:a, :i, :by, 'reported', 'submitted')"
            ),
            {"a": agency_id, "i": issue_id, "by": reported_by},
        )
    return issue_id


async def create_issue_update(
    engine: AsyncEngine,
    agency_id: UUID,
    issue_id: UUID,
    author: UUID,
    *,
    body: str = "We have booked a plumber for Tuesday.",
    created_at: datetime | None = None,
) -> UUID:
    """A comment on an issue."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        update_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO issue_updates (agency_id, issue_id, author_user_id, kind, body, "
                    "created_at) VALUES (:a, :i, :by, 'comment', :b, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {"a": agency_id, "i": issue_id, "by": author, "b": body, "at": created_at},
            )
        ).scalar_one()
    return update_id


async def create_complaint(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    tenancy_id: UUID,
    complainant: UUID,
    *,
    recorded_by: UUID | None = None,
    category: str = "communication",
    title: str = "No reply to my emails",
    description: str = "I have emailed three times about the deposit.",
    status: str = "submitted",
    outcome: str | None = None,
    response_due_on: date | None = None,
    received_on: date | None = None,
    handler_user_id: UUID | None = None,
    closed_at: datetime | None = None,
    last_activity_at: datetime | None = None,
) -> UUID:
    """A complaint with its `submitted` update. A closed one needs `outcome`."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        number = await _next_reference(conn, agency_id, "complaint")
        complaint_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO complaints (agency_id, reference_no, property_id, tenancy_id, "
                    "complainant_user_id, recorded_by, received_on, category, title, "
                    "description, status, handler_user_id, response_due_on, escalated_at, "
                    "outcome, closed_at, last_activity_at) VALUES (:a, :n, :p, :t, :c, :rb, "
                    "coalesce(CAST(:ro AS date), current_date), :cat, :ti, :d, :s, :h, :due, "
                    "CASE WHEN :s = 'escalated' THEN now() END, :o, "
                    "CASE WHEN :s = 'closed' THEN coalesce(CAST(:ca AS timestamptz), now()) END, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "n": number,
                    "p": property_id,
                    "t": tenancy_id,
                    "c": complainant,
                    "rb": recorded_by or complainant,
                    "ro": received_on,
                    "cat": category,
                    "ti": title,
                    "d": description,
                    "s": status,
                    "h": handler_user_id,
                    "due": response_due_on,
                    "o": outcome,
                    "ca": closed_at,
                    "at": last_activity_at,
                },
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
                "visibility, to_status) VALUES (:a, :c, :by, 'submitted', 'shared', 'submitted')"
            ),
            {"a": agency_id, "c": complaint_id, "by": recorded_by or complainant},
        )
    return complaint_id


async def create_complaint_update(
    engine: AsyncEngine,
    agency_id: UUID,
    complaint_id: UUID,
    author: UUID,
    *,
    kind: str = "response",
    body: str = "We are looking into this.",
    created_at: datetime | None = None,
) -> UUID:
    """A response, comment or internal note (visibility follows the kind)."""
    visibility = "internal" if kind == "internal_note" else "shared"
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        update_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO complaint_updates (agency_id, complaint_id, author_user_id, kind, "
                    "visibility, body, created_at) VALUES (:a, :c, :by, :k, :v, :b, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "c": complaint_id,
                    "by": author,
                    "k": kind,
                    "v": visibility,
                    "b": body,
                    "at": created_at,
                },
            )
        ).scalar_one()
    return update_id


async def create_evidence(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    uploaded_by: UUID,
    *,
    subject_type: str = "issue",
    tenancy_id: UUID | None = None,
    issue_id: UUID | None = None,
    complaint_id: UUID | None = None,
    issue_update_id: UUID | None = None,
    complaint_update_id: UUID | None = None,
    inspection_id: UUID | None = None,
    deposit_id: UUID | None = None,
    scan_status: str = "clean",
    content_type: str = "image/jpeg",
    display_filename: str = "leak.jpg",
    created_at: datetime | None = None,
    captured_at: datetime | None = None,
) -> UUID:
    """An evidence file row (no object is stored). Images get a thumbnail key."""
    file_id = uuid.uuid4()
    key = f"evidence/{agency_id}/{subject_type}/{file_id}"
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO evidence_files (id, agency_id, subject_type, property_id, "
                "tenancy_id, issue_id, complaint_id, issue_update_id, complaint_update_id, "
                "inspection_id, deposit_id, uploaded_by, object_key, thumb_key, display_filename, "
                "content_type, size_bytes, width, height, sha256, scan_status, created_at, "
                "captured_at) VALUES (:id, :a, :st, :p, :t, :i, :c, :iu, :cu, :ins, :dep, :by, "
                ":key, :thumb, :name, :ct, 26, :w, :h, :sha, :scan, "
                "coalesce(CAST(:at AS timestamptz), now()), :cap)"
            ),
            {
                "id": file_id,
                "a": agency_id,
                "st": subject_type,
                "p": property_id,
                "t": tenancy_id,
                "i": issue_id,
                "c": complaint_id,
                "iu": issue_update_id,
                "cu": complaint_update_id,
                "ins": inspection_id,
                "dep": deposit_id,
                "by": uploaded_by,
                "key": key,
                "thumb": f"{key}.thumb" if content_type.startswith("image/") else None,
                "name": display_filename,
                "ct": content_type,
                "w": 40 if content_type.startswith("image/") else None,
                "h": 30 if content_type.startswith("image/") else None,
                "sha": "a" * 64,
                "scan": scan_status,
                "at": created_at,
                "cap": captured_at,
            },
        )
    return file_id


# ---- Inspections (sub-project 8b) ----


def room(
    name: str = "Kitchen",
    *,
    condition: str | None = "good",
    observations: list[dict[str, Any]] | None = None,
    photo_ids: list[UUID] | None = None,
    room_id: UUID | None = None,
) -> dict[str, Any]:
    """One room of report content (spec 5.5), JSON-ready."""
    return {
        "id": str(room_id or uuid.uuid4()),
        "name": name,
        "condition": condition,
        "notes": "",
        "inventory_changes": "",
        "photo_ids": [str(p) for p in photo_ids or []],
        "observations": observations or [],
    }


def observation(
    text_: str = "Dripping tap",
    *,
    severity: str = "minor",
    follow_up: bool = False,
    observation_id: UUID | None = None,
    photo_ids: list[UUID] | None = None,
) -> dict[str, Any]:
    return {
        "id": str(observation_id or uuid.uuid4()),
        "text": text_,
        "severity": severity,
        "follow_up": follow_up,
        "photo_ids": [str(p) for p in photo_ids or []],
    }


async def create_inspection(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    created_by: UUID,
    *,
    tenancy_id: UUID | None = None,
    purpose: str = "routine",
    purpose_label: str = "",
    status: str = "scheduled",
    planned_on: date | None = None,
    time_from: str | None = None,
    time_to: str | None = None,
    notice_message: str = "",
    requested_by: UUID | None = None,
    request_note: str = "",
    preferred_on: date | None = None,
    tenant_comments_enabled: bool = False,
    closed_reason: str = "",
    last_activity_at: datetime | None = None,
    with_update: bool = True,
) -> UUID:
    """An inspection at `status` with its first timeline entry (`requested` or `scheduled`).
    A scheduled one is planned for today unless `planned_on` is given; a completed one has
    `completed_at` (its report versions are made with `create_inspection_report`)."""
    planned = planned_on or (None if status == "requested" else date.today())
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        number = await _next_reference(conn, agency_id, "inspection")
        inspection_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO inspections (agency_id, reference_no, property_id, tenancy_id, "
                    "purpose, purpose_label, status, requested_by, preferred_on, request_note, "
                    "planned_on, time_from, time_to, notice_message, scheduled_by, "
                    "tenant_comments_enabled, completed_at, closed_reason, last_activity_at, "
                    "created_by) VALUES (:a, :n, :p, :t, :pu, :pl, :s, :rb, :pref, :rn, :po, "
                    "CAST(:tf AS time), CAST(:tt AS time), :msg, "
                    "CASE WHEN :s <> 'requested' THEN CAST(:by AS uuid) END, :tce, "
                    "CASE WHEN :s = 'completed' THEN now() END, :cr, "
                    "coalesce(CAST(:at AS timestamptz), now()), :by) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "n": number,
                    "p": property_id,
                    "t": tenancy_id,
                    "pu": purpose,
                    "pl": purpose_label,
                    "s": status,
                    "rb": requested_by,
                    "pref": preferred_on,
                    "rn": request_note,
                    "po": planned,
                    "tf": time_from,
                    "tt": time_to,
                    "msg": notice_message,
                    "tce": tenant_comments_enabled,
                    "cr": closed_reason,
                    "at": last_activity_at,
                    "by": created_by,
                },
            )
        ).scalar_one()
        if with_update:
            first = "requested" if requested_by is not None else "scheduled"
            await conn.execute(
                text(
                    "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, "
                    "kind, visibility, planned_on, time_from, time_to) VALUES (:a, :i, :by, :k, "
                    ":v, :po, CAST(:tf AS time), CAST(:tt AS time))"
                ),
                {
                    "a": agency_id,
                    "i": inspection_id,
                    "by": requested_by or created_by,
                    "k": first,
                    "v": "landlords" if first == "requested" else "everyone",
                    "po": planned if first == "scheduled" else None,
                    "tf": time_from if first == "scheduled" else None,
                    "tt": time_to if first == "scheduled" else None,
                },
            )
    return inspection_id


async def create_inspection_update(
    engine: AsyncEngine,
    agency_id: UUID,
    inspection_id: UUID,
    author: UUID,
    *,
    kind: str = "comment",
    visibility: str = "everyone",
    body: str = "Please use the side gate.",
    response: str | None = None,
    report_version: int | None = None,
    created_at: datetime | None = None,
) -> UUID:
    """A timeline entry of a kind that needs no visit snapshot (a comment by default)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        update_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO inspection_updates (agency_id, inspection_id, author_user_id, "
                    "kind, visibility, response, report_version, body, created_at) VALUES (:a, "
                    ":i, :by, :k, :v, :r, :rv, :b, coalesce(CAST(:at AS timestamptz), now())) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "i": inspection_id,
                    "by": author,
                    "k": kind,
                    "v": visibility,
                    "r": response,
                    "rv": report_version,
                    "b": body,
                    "at": created_at,
                },
            )
        ).scalar_one()
    return update_id


async def create_inspection_report(
    engine: AsyncEngine,
    agency_id: UUID,
    inspection_id: UUID,
    published_by: UUID,
    *,
    version_no: int = 1,
    rooms: list[dict[str, Any]] | None = None,
    file_ids: list[UUID] | None = None,
    shared: bool = False,
    change_note: str | None = None,
    conducted_on: date | None = None,
    attendees: str = "Sam Staff",
    summary: str = "In good order.",
    observations_new: int | None = None,
    published_at: datetime | None = None,
) -> UUID:
    """A published report version (the inspection is not changed: make it `completed`)."""
    content = {"rooms": rooms if rooms is not None else [room()], "meters": []}
    total = sum(len(r["observations"]) for r in content["rooms"])
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        report_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO inspection_reports (agency_id, inspection_id, version_no, "
                    "conducted_on, attendees, tenant_present, summary, content, file_ids, "
                    "observations_total, observations_new, change_note, published_by, "
                    "published_at, shared_with_tenants_at, shared_by) VALUES (:a, :i, :v, :c, "
                    ":att, 'yes', :sum, CAST(:content AS jsonb), CAST(:files AS uuid[]), :tot, "
                    ":new, :note, :by, coalesce(CAST(:at AS timestamptz), now()), "
                    "CASE WHEN :sh THEN now() END, CASE WHEN :sh THEN CAST(:by AS uuid) END) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "i": inspection_id,
                    "v": version_no,
                    "c": conducted_on or date.today(),
                    "att": attendees,
                    "sum": summary,
                    "content": json.dumps(content),
                    "files": [str(f) for f in file_ids or []],
                    "tot": total,
                    "new": total if observations_new is None else observations_new,
                    "note": change_note
                    if change_note is not None
                    else ("" if version_no == 1 else "Corrected the kitchen."),
                    "by": published_by,
                    "at": published_at,
                    "sh": shared,
                },
            )
        ).scalar_one()
    return report_id


async def create_follow_up(
    engine: AsyncEngine,
    agency_id: UUID,
    inspection_id: UUID,
    report_id: UUID,
    observation_id: UUID,
    *,
    done_by: UUID | None = None,
    created_at: datetime | None = None,
    done_at: datetime | None = None,
) -> UUID:
    """A follow-up, open, or done by `done_by`."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        follow_up_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO inspection_follow_ups (agency_id, inspection_id, report_id, "
                    "observation_id, status, done_by, done_at, created_at) VALUES (:a, :i, :r, "
                    ":o, CASE WHEN CAST(:by AS uuid) IS NULL THEN 'open' ELSE 'done' END, :by, "
                    "CASE WHEN CAST(:by AS uuid) IS NOT NULL "
                    "THEN coalesce(CAST(:dat AS timestamptz), now()) END, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "i": inspection_id,
                    "r": report_id,
                    "o": observation_id,
                    "by": done_by,
                    "dat": done_at,
                    "at": created_at,
                },
            )
        ).scalar_one()
    return follow_up_id


async def create_inspection_plan(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    updated_by: UUID,
    *,
    interval_months: int | None = 3,
    starts_on: date | None = None,
    next_due_on: date | None = None,
) -> None:
    start = starts_on or (date.today() if interval_months else None)
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO inspection_plans (agency_id, property_id, interval_months, "
                "starts_on, next_due_on, updated_by) VALUES (:a, :p, :m, :s, :n, :by)"
            ),
            {
                "a": agency_id,
                "p": property_id,
                "m": interval_months,
                "s": start,
                "n": next_due_on if next_due_on is not None else start,
                "by": updated_by,
            },
        )


# ---- Rent (sub-project 6a) ----


async def create_rent_account(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID,
    *,
    first_due_on: date | None = None,
    charged_through: date | None = None,
) -> None:
    """A rent account with no entries (the setup and the job create charges; tests add the
    entries they need with `create_rent_entry`)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO rent_accounts (agency_id, tenancy_id, first_due_on, charged_through, "
                "created_by) VALUES (:a, :t, :f, :c, :by)"
            ),
            {
                "a": agency_id,
                "t": tenancy_id,
                "f": first_due_on or date.today(),
                "c": charged_through,
                "by": created_by,
            },
        )


async def create_rent_entry(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID | None,
    *,
    kind: str = "payment",
    amount_pence: int = 185000,
    effective_on: date | None = None,
    method: str | None = None,
    reference: str = "",
    note: str = "",
    created_at: datetime | None = None,
    reversed_at: datetime | None = None,
    reversal_reason: str = "",
) -> UUID:
    """One ledger entry as the app writes it: payments get a method and the next receipt
    number, manual kinds a request key, debits and credits a note."""
    manual = kind in ("payment", "debit", "credit")
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        number = await _next_reference(conn, agency_id, "receipt") if kind == "payment" else None
        entry_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO rent_entries (agency_id, tenancy_id, kind, amount_pence, "
                    "effective_on, method, reference, note, receipt_number, request_key, "
                    "created_by, created_at, reversed_at, reversed_by, reversal_reason) "
                    "VALUES (:a, :t, :k, :amt, :on, :m, :ref, :note, :num, :key, :by, "
                    "coalesce(CAST(:at AS timestamptz), now()), :rat, "
                    "CASE WHEN CAST(:rat AS timestamptz) IS NOT NULL THEN CAST(:rby AS uuid) END, "
                    ":reason) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "k": kind,
                    "amt": amount_pence,
                    "on": effective_on or date.today(),
                    "m": (method or "bank_transfer") if kind == "payment" else None,
                    "ref": reference,
                    "note": note or ("Adjustment" if kind in ("debit", "credit") else ""),
                    "num": number,
                    "key": uuid.uuid4() if manual else None,
                    "by": created_by,
                    "at": created_at,
                    "rat": reversed_at,
                    "rby": created_by,
                    "reason": reversal_reason or ("Recorded in error" if reversed_at else ""),
                },
            )
        ).scalar_one()
    return entry_id


# ---- Rent reminders (sub-project 6b) ----


async def create_reminder_settings(
    engine: AsyncEngine,
    agency_id: UUID,
    updated_by: UUID,
    *,
    enabled: bool = True,
    before_days: int = 3,
    after_days: int = 3,
    final_days: int = 14,
    enabled_on: date | None = None,
) -> None:
    """The workspace's reminder settings; `enabled_on` defaults to long ago so every charge of
    a test is eligible."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO rent_reminder_settings (agency_id, enabled, before_days, after_days, "
                "final_days, enabled_on, updated_by) VALUES (:a, :e, :b, :af, :f, :on, :by)"
            ),
            {
                "a": agency_id,
                "e": enabled,
                "b": before_days,
                "af": after_days,
                "f": final_days,
                "on": enabled_on or (date(2000, 1, 1) if enabled else None),
                "by": updated_by,
            },
        )


# ---- Deposits and deductions (sub-project 6c) ----


async def create_deposit(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID,
    *,
    amount_pence: int = 120000,
    received_on: date | None = None,
    held_by: str = "scheme",
    scheme_name: str = "Deposit Protection",
    reference: str = "",
    protected_on: date | None = None,
    note: str = "",
    updated_at: datetime | None = None,
) -> UUID:
    """A deposit record as the app writes it (the tenancy must be active or ended)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deposit_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_deposits (agency_id, tenancy_id, amount_pence, "
                    "received_on, held_by, scheme_name, reference, protected_on, note, "
                    "created_by, updated_by, created_at, updated_at) VALUES (:a, :t, :amt, :rec, "
                    ":held, :scheme, :ref, :prot, :note, :by, :by, "
                    "coalesce(CAST(:at AS timestamptz), now()), "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "amt": amount_pence,
                    "rec": received_on or date.today(),
                    "held": held_by,
                    "scheme": scheme_name if held_by == "scheme" or scheme_name else "",
                    "ref": reference,
                    "prot": protected_on,
                    "note": note,
                    "by": created_by,
                    "at": updated_at,
                },
            )
        ).scalar_one()
    return deposit_id


async def create_rent_deduction(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    created_by: UUID,
    *,
    dated_on: date | None = None,
    category: str = "management_fee",
    description: str = "Management fee",
    amount_pence: int = 18500,
    created_at: datetime | None = None,
    reversed_at: datetime | None = None,
    reversal_reason: str = "",
) -> UUID:
    """A deduction as the app writes it: a request key, reversed with a reason when asked."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deduction_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO rent_deductions (agency_id, property_id, dated_on, category, "
                    "description, amount_pence, request_key, created_by, created_at, "
                    "reversed_at, reversed_by, reversal_reason) VALUES (:a, :p, :on, :cat, "
                    ":desc, :amt, :key, :by, coalesce(CAST(:at AS timestamptz), now()), :rat, "
                    "CASE WHEN CAST(:rat AS timestamptz) IS NOT NULL THEN CAST(:by AS uuid) END, "
                    ":reason) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "p": property_id,
                    "on": dated_on or date.today(),
                    "cat": category,
                    "desc": description,
                    "amt": amount_pence,
                    "key": uuid.uuid4(),
                    "by": created_by,
                    "at": created_at,
                    "rat": reversed_at,
                    "reason": reversal_reason or ("Recorded in error" if reversed_at else ""),
                },
            )
        ).scalar_one()
    return deduction_id


# ---- Renewals and move-out (sub-project 9) ----


async def archive_tenancy(
    engine: AsyncEngine, agency_id: UUID, tenancy_id: UUID, *, by: UUID | None = None
) -> None:
    """Mark an ended tenancy archived, as the app or the job does (memberships untouched)."""
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text("UPDATE tenancies SET archived_at = now(), archived_by = :by WHERE id = :t"),
            {"t": tenancy_id, "by": by},
        )


async def create_notice(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    recorded_by: UUID,
    *,
    given_by: str = "tenant",
    given_on: date | None = None,
    last_day: date | None = None,
    note: str = "",
    withdrawn_reason: str = "",
) -> UUID:
    """A notice row only: it does not touch the tenancy's scheduled end."""
    given = given_on or date.today()
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        notice_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_notices (agency_id, tenancy_id, given_by, given_on, "
                    "last_day, note, recorded_by) VALUES (:a, :t, :g, :on, :last, :note, :by) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "g": given_by,
                    "on": given,
                    "last": last_day or given + timedelta(days=30),
                    "note": note,
                    "by": recorded_by,
                },
            )
        ).scalar_one()
        if withdrawn_reason:
            await conn.execute(
                text(
                    "UPDATE tenancy_notices SET withdrawn_at = now(), withdrawn_by = :by, "
                    "withdrawal_reason = :r WHERE id = :n"
                ),
                {"n": notice_id, "by": recorded_by, "r": withdrawn_reason},
            )
    return notice_id


async def create_move_out(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    created_by: UUID,
    *,
    forwarding_address: str = "",
    note: str = "",
    keys_note: str = "",
    meter_readings: str = "",
    updated_at: datetime | None = None,
    deposit_returned_on: date | None = None,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        move_out_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO move_outs (agency_id, tenancy_id, forwarding_address, "
                    "forwarding_given_on, forwarding_given_by, note, keys_note, meter_readings, "
                    "deposit_returned_on, "
                    "created_by, updated_by, created_at, updated_at) VALUES (:a, :t, :addr, "
                    "CASE WHEN :addr <> '' THEN CURRENT_DATE END, "
                    "CASE WHEN :addr <> '' THEN CAST(:by AS uuid) END, :note, :keys, :meters, "
                    ":returned, "
                    ":by, :by, coalesce(CAST(:at AS timestamptz), now()), "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "addr": forwarding_address,
                    "note": note,
                    "keys": keys_note,
                    "meters": meter_readings,
                    "returned": deposit_returned_on,
                    "by": created_by,
                    "at": updated_at,
                },
            )
        ).scalar_one()
    return move_out_id


async def create_deposit_deduction(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    deposit_id: UUID,
    created_by: UUID,
    *,
    category: str = "cleaning",
    description: str = "End of tenancy clean",
    amount_pence: int = 15000,
    created_at: datetime | None = None,
    reversed_at: datetime | None = None,
    reversal_reason: str = "",
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        deduction_id: UUID = (
            await conn.execute(
                text(
                    "INSERT INTO deposit_deductions (agency_id, tenancy_id, deposit_id, category, "
                    "description, amount_pence, request_key, created_by, created_at) VALUES "
                    "(:a, :t, :d, :c, :desc, :amt, :key, :by, "
                    "coalesce(CAST(:at AS timestamptz), now())) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "d": deposit_id,
                    "c": category,
                    "desc": description,
                    "amt": amount_pence,
                    "key": uuid.uuid4(),
                    "by": created_by,
                    "at": created_at,
                },
            )
        ).scalar_one()
        if reversed_at is not None:
            await conn.execute(
                text(
                    "UPDATE deposit_deductions SET reversed_at = :at, reversed_by = :by, "
                    "reversal_reason = :r WHERE id = :d"
                ),
                {"d": deduction_id, "at": reversed_at, "by": created_by, "r": reversal_reason},
            )
    return deduction_id


# ---- Agency onboarding (sub-project 12) ----


async def set_workspace_state(
    engine: AsyncEngine,
    agency_id: UUID,
    *,
    status: str | None = None,
    advertising_status: str | None = None,
) -> None:
    """Set a workspace's status or advertising status directly (owner role), as an operator
    action would, without the history row."""
    async with engine.begin() as conn:
        if status is not None:
            await conn.execute(
                text("UPDATE agencies SET status = :s WHERE id = :a"), {"s": status, "a": agency_id}
            )
        if advertising_status is not None:
            await conn.execute(
                text("UPDATE agencies SET advertising_status = :s WHERE id = :a"),
                {"s": advertising_status, "a": agency_id},
            )


async def set_last_login(engine: AsyncEngine, user_id: UUID, at: datetime | None = None) -> None:
    """Mark a person as having signed in before (spec D19)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE users SET last_login_at = coalesce(CAST(:at AS timestamptz), now()) "
                "WHERE id = :u"
            ),
            {"at": at, "u": user_id},
        )


async def set_invite_sent(
    engine: AsyncEngine, agency_id: UUID, membership_id: UUID, at: datetime | None
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text("UPDATE memberships SET invite_sent_at = :at WHERE id = :m"),
            {"at": at, "m": membership_id},
        )


async def call_as(engine: AsyncEngine, user_id: UUID, sql: str, **params: Any) -> Any:
    """Run one statement with the transaction scoped to `user_id`; returns the first column of
    the first row, decoded when it is JSON text."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)})
        value = (await conn.execute(text(sql), params)).scalar()
    return json.loads(value) if isinstance(value, str) and value.startswith(("[", "{")) else value


async def create_signed_up_agency(
    engine: AsyncEngine, user_id: UUID, *, name: str | None = None, label: str | None = None
) -> tuple[UUID, UUID]:
    """(agency_id, membership_id) of an agency made the way sign-up makes it."""
    name = name or f"Agency {uuid.uuid4().hex[:6]}"
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": str(user_id)})
        row = (
            await conn.execute(
                text(
                    "SELECT agency_id, membership_id FROM create_agency(:u, :n, :l, "
                    "CAST(:d AS jsonb), 'test-terms')"
                ),
                {
                    "u": user_id,
                    "n": name,
                    "l": label or name,
                    "d": json.dumps(
                        {
                            "contact_email": "office@example.test",
                            "contact_phone": "0113 496 0000",
                            "office_postcode": "LS1 5HD",
                        }
                    ),
                },
            )
        ).one()
        return row[0], row[1]


async def operator_audit_rows(
    engine: AsyncEngine, actor_user_id: UUID, action: str | None = None
) -> list[dict[str, Any]]:
    """One operator's audit rows (they have no agency), oldest first."""
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, outcome, target_type, target_id, metadata FROM audit_log "
                "WHERE agency_id IS NULL AND actor_user_id = :u "
                "AND (CAST(:act AS text) IS NULL OR action = :act) ORDER BY id"
            ),
            {"u": actor_user_id, "act": action},
        )
        return [dict(r._mapping) for r in rows]


async def set_public_label(engine: AsyncEngine, agency_id: UUID, label: str) -> None:
    """Rename what a workspace shows on its listings, as its owner or admin would (the review
    trigger runs)."""
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET public_label = :l WHERE id = :a"),
            {"l": label, "a": agency_id},
        )
