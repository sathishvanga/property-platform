"""Spec 12, D14: suspension is enforced where the request context is built, so no agency
route can forget it. This sweep finds every write route built on `get_ctx` from the app
itself; a route added later is covered without anyone remembering to list it."""

import re
import uuid
from collections.abc import Iterable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.auth.deps import SUSPENDED_ALLOWED, UNSAFE_METHODS, get_ctx
from tests.auth_helpers import bearer_for_role, login_with_role
from tests.factories import set_workspace_state
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
PARAM = re.compile(r"\{[a-z_]+\}")


def _uses_ctx(dependant: Dependant) -> bool:
    return dependant.call is get_ctx or any(_uses_ctx(d) for d in dependant.dependencies)


def _api_routes(routes: Iterable[Any]) -> Iterator[APIRoute]:
    """Every API route, also those of an included router (which this version of the
    framework keeps as a wrapper round the router, not as copies of its routes)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from _api_routes(route.original_router.routes)


def _agency_writes(app: FastAPI) -> list[tuple[str, str]]:
    found = []
    for route in _api_routes(app.routes):
        if _uses_ctx(route.dependant):
            for method in sorted(route.methods & UNSAFE_METHODS):
                if (method, PARAM.sub("{}", route.path)) not in SUSPENDED_ALLOWED:
                    found.append((method, route.path))
    return found


def test_the_sweep_sees_the_agency_routes(app: FastAPI) -> None:
    writes = _agency_writes(app)
    assert len(writes) > WRITES_AT_LEAST
    # Every path the sweep found is a path the app serves, spelt the same way.
    served = {
        (method.upper(), path) for path, ops in app.openapi()["paths"].items() for method in ops
    }
    assert set(writes) <= served
    # And it found every write of the API that is not the operator's, the public site's or a
    # person's own account.
    outside = ("/api/v1/operator/", "/api/v1/public/", "/api/v1/auth/")
    open_to_anyone_signed_in = {
        ("POST", "/api/v1/apply/{slug}"),
        ("POST", "/api/v1/viewings/request/{slug}"),
        ("POST", "/api/v1/workspaces"),
        ("POST", "/api/v1/agencies"),
    }
    allowed = {
        (method, path)
        for method, path in served
        if (method, PARAM.sub("{}", path)) in SUSPENDED_ALLOWED
    }
    expected = {
        (method, path)
        for method, path in served
        if method in UNSAFE_METHODS and not path.startswith(outside)
    }
    assert expected - set(writes) - allowed == open_to_anyone_signed_in
    for known in (
        ("POST", "/api/v1/members/invite"),
        ("POST", "/api/v1/members/leave"),
        ("POST", "/api/v1/members/resend-pending"),
        ("POST", "/api/v1/members/{membership_id}/restore"),
        ("POST", "/api/v1/members/{membership_id}/role"),
        ("DELETE", "/api/v1/members/{membership_id}"),
        ("PATCH", "/api/v1/workspaces/current"),
        ("POST", "/api/v1/workspaces/current/advertising-review"),
        ("POST", "/api/v1/workspaces/current/terms"),
    ):
        assert known in writes, known
    assert ("POST", "/api/v1/notifications/read-all") not in writes  # allowed while suspended
    # Operator routes and a person's own account routes are not workspace writes.
    assert not any(path.startswith("/api/v1/operator") for _, path in writes)
    assert not any(path.startswith("/api/v1/auth/me") for _, path in writes)


WRITES_AT_LEAST = 100


@pytest.mark.parametrize("mode", ["cookie", "bearer"])
@pytest.mark.parametrize("role", ["agency_admin", "tenant", "owner_landlord"])
async def test_every_agency_write_is_refused_while_suspended(
    mode: str,
    role: str,
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    if mode == "cookie":
        who = await login_with_role(client, cognito, idp, migrator_engine, role)
        headers = {"X-CSRF-Token": who["csrf"]}
    else:
        who = await bearer_for_role(issuer, idp, migrator_engine, role)
        headers = who["headers"]
    # No rate limit may answer first while this many requests are made.
    for name in type(app.state.settings).model_fields:
        if name.startswith("rate_limit_"):
            setattr(app.state.settings, name, 100_000)
    await set_workspace_state(migrator_engine, who["agency"], status="suspended")
    writes = _agency_writes(app)
    assert len(writes) > WRITES_AT_LEAST  # never an empty sweep
    for method, template in writes:
        path = PARAM.sub(str(uuid.uuid4()), template)
        r = await client.request(method, path, headers=headers, json={})
        # Refused before the permission check, the record lookup and body validation: the
        # same answer for every role, every id and every body.
        assert (r.status_code, r.json().get("type")) == (409, "workspace-suspended"), (
            method,
            template,
            r.text,
        )
    # Reading still works, so the banner can say why.
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
