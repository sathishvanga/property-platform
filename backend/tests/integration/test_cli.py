import argparse
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.cli import SeedRefused, seed_agency, set_app_user_password
from app.core.config import Settings
from tests.fakes import FakeIdentityProvider

pytestmark = pytest.mark.integration


async def test_seed_agency_is_idempotent(migrator_engine: AsyncEngine) -> None:
    idp = FakeIdentityProvider()
    name = f"Seed Agency {uuid.uuid4().hex[:6]}"
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    a1, m1 = await seed_agency(
        migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter"
    )
    a2, m2 = await seed_agency(
        migrator_engine, idp, name=name, admin_email=email, admin_name="Emma Carter"
    )
    assert (a1, m1) == (a2, m2)
    async with migrator_engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(a1)})
        status, role = (
            await conn.execute(
                text(
                    "SELECT m.status, r.key FROM memberships m "
                    "JOIN roles r ON r.id = m.role_id WHERE m.id = :m"
                ),
                {"m": m1},
            )
        ).one()
    assert (status, role) == ("pending", "agency_admin")
    assert email in idp.users


async def test_set_app_user_password(
    migrator_engine: AsyncEngine, migrated_db: dict[str, str]
) -> None:
    await set_app_user_password(migrator_engine, "rotated-pass-1")
    try:
        engine = create_async_engine(migrated_db["app"].replace("app_user_test", "rotated-pass-1"))
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar_one() == "app_user"
        await engine.dispose()
    finally:
        await set_app_user_password(
            migrator_engine, "app_user_test"
        )  # other tests use the original password


async def test_set_app_user_password_quotes_literal(
    migrator_engine: AsyncEngine, migrated_db: dict[str, str]
) -> None:
    tricky = "it's\"a;b:c\\d%s--pw"
    await set_app_user_password(migrator_engine, tricky)
    try:
        url = make_url(migrated_db["app"]).set(password=tricky)
        engine = create_async_engine(url)
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT current_user"))).scalar_one() == "app_user"
        await engine.dispose()
    finally:
        await set_app_user_password(migrator_engine, "app_user_test")


async def test_set_app_user_password_failure_does_not_leak(
    migrator_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "s3cret-leak-check-pw"

    async def boom(self: AsyncConnection, statement: str, *a: object, **k: object) -> None:
        raise DBAPIError(statement, (secret,), Exception("permission denied"))

    monkeypatch.setattr(AsyncConnection, "exec_driver_sql", boom)
    with pytest.raises(RuntimeError) as info:
        await set_app_user_password(migrator_engine, secret)
    exc: BaseException | None = info.value
    while exc is not None:
        assert secret not in str(exc)
        assert secret not in repr(exc)
        exc = exc.__cause__ or exc.__context__
    assert "ALTER ROLE app_user failed" in str(info.value)


async def _user_and_membership_counts(engine: AsyncEngine, email: str) -> int:
    async with engine.connect() as conn:
        return int(
            (
                await conn.execute(
                    text("SELECT count(*) FROM users WHERE email = :e"), {"e": email}
                )
            ).scalar_one()
        )


@pytest.mark.parametrize(
    "stored,verified",
    [("other@example.test", True), ("{email}", False)],
    ids=["mismatch", "unverified"],
)
async def test_seed_agency_refuses_unverified_or_mismatched_existing_identity(
    stored: str, verified: bool, migrator_engine: AsyncEngine
) -> None:
    idp = FakeIdentityProvider()
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    name = f"Seed Refused {uuid.uuid4().hex[:6]}"
    idp.users[email] = f"sub-{uuid.uuid4()}"
    idp.existing_attrs[email] = (stored.format(email=email), verified)
    with pytest.raises(SeedRefused):
        await seed_agency(migrator_engine, idp, name=name, admin_email=email, admin_name="X")
    assert await _user_and_membership_counts(migrator_engine, email) == 0
    async with migrator_engine.connect() as conn:
        n = (
            await conn.execute(text("SELECT count(*) FROM agencies WHERE name = :n"), {"n": name})
        ).scalar_one()
    assert n == 0


async def test_seed_agency_accepts_matching_verified_existing_identity(
    migrator_engine: AsyncEngine,
) -> None:
    idp = FakeIdentityProvider()
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    idp.users[email] = f"sub-{uuid.uuid4()}"
    await seed_agency(
        migrator_engine,
        idp,
        name=f"Seed Match {uuid.uuid4().hex[:6]}",
        admin_email=email.upper(),
        admin_name="X",
    )
    assert await _user_and_membership_counts(migrator_engine, email) == 1


def test_cli_main_exits_nonzero_with_stderr_message_on_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root_logging: None
) -> None:
    import sys

    from app import cli

    async def refuse(*_: object, **__: object) -> None:
        raise SeedRefused("refusing to seed: nope")

    monkeypatch.setattr(cli, "_run", refuse)
    monkeypatch.setattr(
        sys,
        "argv",
        ["app.cli", "seed-agency", "--name", "n", "--admin-email", "a@b.c", "--admin-name", "x"],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1
    assert "refusing to seed" in capsys.readouterr().err


async def test_seed_agency_runs_only_in_local_development(
    settings: Settings, migrator_engine: AsyncEngine, capsys: pytest.CaptureFixture[str]
) -> None:
    """Spec 12, D43: outside PP_ENV=local the command stops before it opens a connection."""
    from app import cli

    name = f"Seed Refused {uuid.uuid4().hex[:8]}"
    args = argparse.Namespace(
        command="seed-agency", name=name, admin_email="admin@example.test", admin_name="Emma"
    )
    for env in ("dev", "prod"):
        with pytest.raises(SystemExit) as exc:
            await cli._run(args, settings.model_copy(update={"env": env}))
        assert exc.value.code == 2
        assert capsys.readouterr().err.strip() == (
            "seed-agency is a local development seed: it runs only with PP_ENV=local"
        )
    async with migrator_engine.connect() as conn:
        made = await conn.scalar(text("SELECT count(*) FROM agencies WHERE name = :n"), {"n": name})
    assert made == 0


async def test_seed_agency_gives_new_agency_a_unique_slug(migrator_engine: AsyncEngine) -> None:
    idp = FakeIdentityProvider()
    suffix = uuid.uuid4().hex[:6]
    a1, _ = await seed_agency(
        migrator_engine,
        idp,
        name=f"Slug Lettings {suffix}",
        admin_email=f"a1-{suffix}@example.test",
        admin_name="A One",
    )
    a2, _ = await seed_agency(
        migrator_engine,
        idp,
        name=f"Slug Lettings {suffix}!",
        admin_email=f"a2-{suffix}@example.test",
        admin_name="A Two",
    )
    async with migrator_engine.connect() as conn:
        slugs = dict(
            (
                await conn.execute(
                    text("SELECT id, slug FROM agencies WHERE id IN (:a, :b)"), {"a": a1, "b": a2}
                )
            ).all()
        )
    assert slugs[a1] == f"slug-lettings-{suffix}"
    assert slugs[a2] == f"slug-lettings-{suffix}-2"


async def test_seed_agency_ignores_a_self_managed_workspace_with_the_same_name(
    migrator_engine: AsyncEngine,
) -> None:
    from tests.factories import create_self_managed_workspace, create_user

    owner = await create_user(migrator_engine)
    name = f"Same Name {uuid.uuid4().hex[:6]}"
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner, name=name)
    email = f"admin-{uuid.uuid4().hex[:6]}@example.test"
    agency, _ = await seed_agency(
        migrator_engine,
        FakeIdentityProvider(),
        name=name,
        admin_email=email,
        admin_name="Emma Carter",
    )
    assert agency != workspace
    async with migrator_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT id, kind FROM agencies WHERE name = :n ORDER BY kind"), {"n": name}
            )
        ).all()
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(workspace)}
        )
        admins = (
            await conn.execute(
                text("SELECT count(*) FROM memberships WHERE agency_id = :a"), {"a": workspace}
            )
        ).scalar_one()
    assert [tuple(r) for r in rows] == [(agency, "agency"), (workspace, "self_managed")]
    assert admins == 1  # only the owner
