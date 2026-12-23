import argparse
import asyncio
import json
import logging
import os
import sys
import uuid
from collections.abc import Awaitable
from pathlib import Path
from typing import TypeVar, cast
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.access import repository as repo
from app.access.service import identity_matches_email
from app.access.slugs import unique_agency_slug
from app.agreements.retention import purge_agreements
from app.auth.idp import CognitoIdentityProvider, IdentityProvider
from app.cases.retention import CasePurge, purge_cases
from app.core.config import Settings, get_settings
from app.core.db import set_db_scope
from app.core.documents import DocumentStore, S3DocumentStore
from app.core.email import EmailSender, build_email_sender
from app.core.logging import configure_logging
from app.core.maintenance import PurgeIncomplete
from app.inspections.retention import InspectionPurge, purge_inspections
from app.marketplace.operators import (
    OperatorRefused,
    grant_operator,
    list_operators,
    revoke_operator,
)
from app.marketplace.postcodes import PostcodeFileError, import_postcodes
from app.marketplace.reports import ReportPurge, purge_reports
from app.marketplace.sync import rebuild_marketplace
from app.messages.retention import MessagePurge, purge_messages
from app.move_out.daily import MoveOutJob, run_move_out
from app.move_out.reminders import RenewalJob, run_renewal_reminders
from app.people.erasure import RetryRefused, retry_erasure_disable
from app.people.retention import purge_applications, purge_viewings
from app.rent.daily import RentJob, run_rent
from app.rent.reminder_job import ReminderJob, run_reminders
from app.tenancies.scheduled import run_scheduled_ends

log = logging.getLogger(__name__)
T = TypeVar("T")


class SeedRefused(Exception):
    """The requested admin email belongs to an unverified or different provider identity."""


async def seed_agency(
    engine: AsyncEngine, idp: IdentityProvider, *, name: str, admin_email: str, admin_name: str
) -> tuple[UUID, UUID]:
    admin_email = admin_email.strip().lower()
    created = await idp.create_user(admin_email, admin_name)
    if not identity_matches_email(created, admin_email):
        raise SeedRefused(
            "refusing to seed: an identity already exists for this email but its email is "
            "unverified or differs; no database rows were created"
        )
    async with engine.begin() as conn:
        session = AsyncSession(bind=conn)
        # agencies has owner policies for app_migrator, so this lookup/insert works without scope.
        existing = (
            await session.execute(
                text("SELECT id FROM agencies WHERE name = :n AND kind = 'agency'"), {"n": name}
            )
        ).scalar_one_or_none()
        agency_id = existing or uuid.uuid4()
        # memberships is FORCE RLS: scope the transaction to this agency before any membership
        # write. (The owner-only SELECT policy memberships_owner_select exists for the
        # person_other_agency_membership function, not for general cross-agency reads.)
        await set_db_scope(session, agency_id=agency_id)
        if existing is None:
            await session.execute(
                text(
                    "INSERT INTO agencies (id, name, slug, public_label) "
                    "VALUES (:id, :n, :s, left(:n, 80))"
                ),
                {"id": agency_id, "n": name, "s": await unique_agency_slug(session, name)},
            )
        user = await repo.find_or_create_user(
            session,
            sub=created.sub,
            email=admin_email,
            full_name=admin_name,
            email_verified=True,
        )
        membership = await repo.upsert_membership(
            session,
            agency_id=agency_id,
            user_id=user.id,
            role_key="agency_admin",
            invited_by=None,
            typed_name=admin_name,
            typed_email=admin_email,
        )
        await session.flush()
        return agency_id, membership.id


_ALTER_SQL = "SELECT format('ALTER ROLE app_user WITH LOGIN PASSWORD %L', CAST(:p AS text))"


async def set_app_user_password(engine: AsyncEngine, password: str) -> None:
    failure: str | None = None
    try:
        async with engine.begin() as conn:
            # format(%L) quotes the literal server-side (ALTER ROLE takes no bind params).
            stmt = (
                await conn.execute(
                    text(_ALTER_SQL),
                    {"p": password},
                )
            ).scalar_one()
            # exec_driver_sql avoids text() treating ':' in the password as a bind parameter.
            await conn.exec_driver_sql(stmt)
    except DBAPIError as exc:
        # SQLAlchemy errors embed the statement and parameters, which contain the password.
        failure = type(exc.orig).__name__
    if failure is not None:
        # Raised outside the except block so the original error is not kept as __context__.
        raise RuntimeError(f"ALTER ROLE app_user failed: {failure}")


def export_openapi(path: Path) -> None:
    from app.main import create_app

    # The schema does not depend on the environment; the docs routes (off outside local) are
    # not involved because the schema is built from the app object.
    spec = create_app(Settings(env="local")).openapi()
    path.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n")


# Maintenance commands run as the runtime role (subject to row-level security), not the owner.
APP_USER_COMMANDS = frozenset(
    {"retry-erasure-disable", "purge-applications", "rebuild-marketplace"}
)


class PurgeFailed(Exception):
    """Some purge families or agencies failed; the others ran and their counters were printed."""


async def _family(job: str, empty: T, failed: list[str], run: Awaitable[T]) -> T:
    """Run one purge family; a failure is recorded and the next family still runs."""
    try:
        return await run
    except PurgeIncomplete as exc:
        failed.append(job)
        return cast(T, exc.partial)
    except Exception as exc:  # noqa: BLE001 - one family must not stop the others
        failed.append(job)
        log.error(
            "retention purge failed",
            extra={"fields": {"job": job, "error_type": type(exc).__name__}},
        )
        return empty


async def _purge(
    settings: Settings,
    engine: AsyncEngine,
    documents: DocumentStore | None,
    email: EmailSender | None = None,
) -> None:
    failed: list[str] = []
    days = settings.application_retention_days
    # A hung purge must exit non-zero: the scheduler only alarms on stopped tasks.
    async with asyncio.timeout(settings.purge_timeout_seconds):
        purged = await _family(
            "applications", 0, failed, purge_applications(engine, retention_days=days)
        )
        viewings = await _family("viewings", 0, failed, purge_viewings(engine, retention_days=days))
        reports = await _family("reports", ReportPurge(0, 0), failed, purge_reports(engine))
        agreements = 0
        store: DocumentStore | None = None
        if settings.documents_bucket:
            store = documents or S3DocumentStore(settings)
            agreements = await _family(
                "agreements",
                0,
                failed,
                purge_agreements(
                    engine,
                    store,
                    years=settings.agreement_retention_years,
                    cancelled_days=settings.cancelled_agreement_retention_days,
                ),
            )
        messages = await _family(
            "messages",
            MessagePurge(),
            failed,
            purge_messages(
                engine,
                store,
                years=settings.message_retention_years,
                cancelled_days=settings.cancelled_agreement_retention_days,
                notification_days=settings.notification_retention_days,
            ),
        )
        cases = await _family(
            "cases",
            CasePurge(),
            failed,
            purge_cases(
                engine,
                store,
                issue_years=settings.issue_retention_years,
                complaint_years=settings.complaint_retention_years,
            ),
        )
        inspections = await _family(
            "inspections",
            InspectionPurge(),
            failed,
            purge_inspections(engine, store, years=settings.inspection_retention_years),
        )
        # Scheduled tenancy ends whose last day has passed: before rent and its reminders.
        ended = await _family("tenancies", 0, failed, run_scheduled_ends(engine))
        # Rent (spec 6a): the day's charges, then the retention blanking.
        rent = await _family(
            "rent",
            RentJob(),
            failed,
            run_rent(engine, years=settings.rent_retention_years, store=store),
        )

        # Rent reminders (spec 6b): after the day's charges exist. The email sender is built
        # inside the family, so a failure to build it fails this family only.
        async def reminders_run() -> ReminderJob:
            sender = email or build_email_sender(settings)
            return await run_reminders(engine, sender, settings.app_base_url)

        reminders = await _family("rent-reminders", ReminderJob(), failed, reminders_run())
        # Renewals and move-out (spec 9): after the rent families, so a tenancy is archived
        # only after its last charges exist.
        move_out = await _family(
            "move-out",
            MoveOutJob(),
            failed,
            run_move_out(
                engine,
                archive_days=settings.move_out_archive_days,
                forwarding_days=settings.move_out_forwarding_days,
                years=settings.move_out_retention_years,
            ),
        )

        async def renewals_run() -> RenewalJob:
            sender = email or build_email_sender(settings)
            return await run_renewal_reminders(engine, sender, settings.app_base_url)

        renewals = await _family("renewal-reminders", RenewalJob(), failed, renewals_run())
    print(
        json.dumps(
            {
                "purged": purged,
                "viewings_purged": viewings,
                "agreements_purged": agreements,
                "conversations_purged": messages.conversations,
                "unsent_attachments_purged": messages.unsent_attachments,
                "notifications_deleted": messages.notifications,
                "deliveries_deleted": messages.deliveries,
                "cases_purged": cases.issues,
                "complaints_purged": cases.complaints,
                "staged_evidence_purged": cases.staged_evidence,
                "inspections_purged": inspections.inspections,
                "unused_inspection_files_purged": inspections.unused_files,
                "tenancies_ended": ended,
                "rent_charges_created": rent.charges_created,
                "rent_accounts_purged": rent.accounts_purged,
                "rent_deposits_purged": rent.deposits_purged,
                "rent_deductions_purged": rent.deductions_purged,
                "rent_reminders_sent": reminders.reminders_sent,
                "rent_alerts": reminders.alerts,
                "rent_reminder_emails_failed": reminders.emails_failed,
                "tenancies_archived": move_out.archived,
                "forwarding_addresses_blanked": move_out.forwarding_blanked,
                "move_outs_purged": move_out.purged,
                "renewal_reminders_sent": renewals.sent,
                "renewal_reminder_emails_failed": renewals.emails_failed,
                "report_ip_hashes_cleared": reports.ip_hashes_cleared,
                "reports_deleted": reports.reports_deleted,
            }
        )
    )
    if failed:
        raise PurgeFailed(f"purge incomplete: {', '.join(failed)} (see the error log)")


SEED_LOCAL_ONLY = "seed-agency is a local development seed: it runs only with PP_ENV=local"


async def _run(
    args: argparse.Namespace,
    settings: Settings,
    idp: IdentityProvider | None = None,
    documents: DocumentStore | None = None,
    email: EmailSender | None = None,
) -> None:
    if args.command == "seed-agency" and settings.env != "local":
        # Spec 12, D43: agencies sign themselves up, or an operator creates one in the console.
        print(SEED_LOCAL_ONLY, file=sys.stderr)
        raise SystemExit(2)
    url = (
        settings.database_url
        if args.command in APP_USER_COMMANDS
        else settings.migrator_database_url
    )
    engine = create_async_engine(url, hide_parameters=True)
    try:
        if args.command == "seed-agency":
            agency_id, membership_id = await seed_agency(
                engine,
                CognitoIdentityProvider(settings),
                name=args.name,
                admin_email=args.admin_email,
                admin_name=args.admin_name,
            )
            print(json.dumps({"agency_id": str(agency_id), "membership_id": str(membership_id)}))
        elif args.command == "set-app-user-password":
            password = os.environ.get("PP_APP_USER_PASSWORD", "")
            if len(password) < 16:
                raise SystemExit("PP_APP_USER_PASSWORD must be set (16+ characters)")
            await set_app_user_password(engine, password)
            print("app_user password updated")
        elif args.command == "retry-erasure-disable":
            async with engine.begin() as conn:
                await retry_erasure_disable(
                    AsyncSession(bind=conn), idp or CognitoIdentityProvider(settings), args.user_id
                )
            print(json.dumps({"user_id": str(args.user_id), "disabled": True}))
        elif args.command == "purge-applications":
            await _purge(settings, engine, documents, email)
        elif args.command == "rebuild-marketplace":
            print(json.dumps((await rebuild_marketplace(engine)).as_dict()))
        elif args.command == "import-postcodes":
            # The owner role: the reference tables are read-only for the runtime role.
            result = await import_postcodes(engine, args.file, args.names)
            print(json.dumps(result.as_dict()))
        elif args.command == "grant-operator":
            user_id = await grant_operator(engine, email=args.email, granted_by=args.by)
            print(json.dumps({"user_id": str(user_id), "operator": True}))
        elif args.command == "revoke-operator":
            user_id = await revoke_operator(engine, email=args.email)
            print(json.dumps({"user_id": str(user_id), "operator": False}))
        elif args.command == "list-operators":
            print(json.dumps(await list_operators(engine)))
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser(
        "seed-agency", help="Local development only: create an agency and its first admin"
    )
    seed.add_argument("--name", required=True)
    seed.add_argument("--admin-email", required=True)
    seed.add_argument("--admin-name", required=True)
    sub.add_parser("set-app-user-password")
    retry = sub.add_parser("retry-erasure-disable")
    retry.add_argument("user_id", type=UUID)
    sub.add_parser("purge-applications")
    sub.add_parser("rebuild-marketplace")
    imp = sub.add_parser("import-postcodes")
    imp.add_argument("file", type=Path)
    imp.add_argument("--names", required=True, action="append", type=Path)
    grant = sub.add_parser("grant-operator")
    grant.add_argument("email")
    grant.add_argument("--by", required=True, help="who is granting it (kept for review)")
    revoke = sub.add_parser("revoke-operator")
    revoke.add_argument("email")
    sub.add_parser("list-operators")
    exp = sub.add_parser("export-openapi")
    exp.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.command == "export-openapi":
        export_openapi(args.out)
        return
    settings = get_settings()
    # JSON log lines (ids and types only) go to stderr: stdout carries the command's result.
    configure_logging(settings.log_level, sys.stderr)
    try:
        asyncio.run(_run(args, settings))
    except (
        SeedRefused,
        RetryRefused,
        PostcodeFileError,
        OperatorRefused,
        FileNotFoundError,
        PurgeFailed,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except TimeoutError:
        if args.command != "purge-applications":
            raise
        print("error: purge timed out", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
