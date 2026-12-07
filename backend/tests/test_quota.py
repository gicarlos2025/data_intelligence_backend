"""Fase 02: franquia por janela móvel, reserva atômica e devolução. Exige DI_DB_TESTS=1."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.core.database import tenant_session
from app.integrations.mock import SimulatedOidcProvider
from app.main import app
from app.modules.auth.service import get_oidc_provider

pytestmark = pytest.mark.skipif(os.environ.get("DI_DB_TESTS") != "1", reason="Requer DI_DB_TESTS=1")
BODY = {"procedureId": "structural-profile", "fixtureKey": "regular"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def admin() -> Iterator[Engine]:
    engine = create_engine(os.environ["DI_TEST_ADMIN_URL"])
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def no_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.modules.analyses.service.celery_app.send_task", lambda *a, **k: None)


async def account() -> httpx.AsyncClient:
    provider = SimulatedOidcProvider()
    app.dependency_overrides[get_oidc_provider] = lambda: provider
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")
    started = await client.post("/api/v1/auth/google")
    state = parse_qs(urlparse(started.json()["url"]).query)["state"][0]
    await client.get("/api/v1/auth/callback", params={"code": f"q-{uuid4()}", "state": state})
    assert (await client.get("/api/v1/me")).status_code == 200
    return client


@pytest.fixture
async def client(anyio_backend: str) -> AsyncIterator[httpx.AsyncClient]:
    session = await account()
    yield session
    await session.aclose()
    app.dependency_overrides.pop(get_oidc_provider, None)


async def submit(client: httpx.AsyncClient, key: str) -> httpx.Response:
    headers = {"Idempotency-Key": key, "X-CSRF-Token": client.cookies.get("di_csrf") or ""}
    return await client.post("/api/v1/analyses", json=BODY, headers=headers)


async def usage(client: httpx.AsyncClient) -> dict[str, Any]:
    return (await client.get("/api/v1/usage")).json()  # type: ignore[no-any-return]


async def tenant_of(client: httpx.AsyncClient) -> str:
    return (await client.get("/api/v1/me")).json()["tenantId"]  # type: ignore[no-any-return]


@pytest.mark.anyio
async def test_new_account_has_full_basic_franchise(client: httpx.AsyncClient) -> None:
    assert await usage(client) == {
        "total": 5,
        "used": 0,
        "remaining": 5,
        "maxBytes": 2_000_000,
        "nextRelease": None,
        "allowed": True,
    }
    subscription = (await client.get("/api/v1/subscriptions/current")).json()
    assert subscription["plan"] == "basic" and subscription["checkoutAvailable"] is False


@pytest.mark.anyio
async def test_sixth_analysis_is_blocked_with_release_date(client: httpx.AsyncClient) -> None:
    for number in range(5):
        assert (await submit(client, f"k{number}")).status_code == 202
    blocked = await submit(client, "k5")
    assert blocked.status_code == 429 and blocked.json()["code"] == "QUOTA_EXCEEDED"
    assert blocked.json()["details"]["nextRelease"]
    state = await usage(client)
    assert (state["used"], state["remaining"], state["allowed"]) == (5, 0, False)
    assert state["nextRelease"] == blocked.json()["details"]["nextRelease"]


@pytest.mark.anyio
async def test_repeated_idempotency_key_does_not_consume_or_get_blocked(
    client: httpx.AsyncClient,
) -> None:
    first = await submit(client, "same")
    assert (await submit(client, "same")).json()["id"] == first.json()["id"]
    assert (await usage(client))["used"] == 1
    for number in range(4):
        await submit(client, f"fill{number}")
    assert (await usage(client))["allowed"] is False
    again = await submit(client, "same")
    assert again.status_code == 202 and again.json()["id"] == first.json()["id"]
    assert (await usage(client))["used"] == 5


@pytest.mark.anyio
async def test_concurrent_requests_never_exceed_the_franchise(client: httpx.AsyncClient) -> None:
    results = await asyncio.gather(*(submit(client, f"race{n}") for n in range(12)))
    codes = sorted(response.status_code for response in results)
    assert codes == [202] * 5 + [429] * 7
    assert (await usage(client))["used"] == 5


@pytest.mark.anyio
async def test_cancel_and_failure_return_units_but_success_consumes(
    client: httpx.AsyncClient, admin: Engine
) -> None:
    jobs = [(await submit(client, f"j{n}")).json()["id"] for n in range(3)]
    headers = {"X-CSRF-Token": client.cookies.get("di_csrf") or ""}
    cancel = await client.post(f"/api/v1/analyses/{jobs[0]}/cancel", headers=headers)
    assert cancel.json()["status"] == "cancelled"
    assert (await usage(client))["used"] == 2
    with admin.begin() as connection:
        connection.execute(
            text("UPDATE analysis_jobs SET status = 'failed', finished_at = now() WHERE id = :j"),
            {"j": jobs[1]},
        )
        connection.execute(
            text(
                "UPDATE analysis_jobs SET status = 'completed', finished_at = now(),"
                " result = '{}'::jsonb WHERE id = :j"
            ),
            {"j": jobs[2]},
        )
        states = dict(
            connection.execute(
                text("SELECT job_id::text, status FROM quota_reservations WHERE tenant_id = :t"),
                {"t": await tenant_of(client)},
            ).all()
        )
    assert states == {jobs[0]: "released", jobs[1]: "released", jobs[2]: "consumed"}
    assert (await usage(client))["used"] == 1


@pytest.mark.anyio
async def test_units_are_released_when_the_window_passes(
    client: httpx.AsyncClient, admin: Engine
) -> None:
    for number in range(5):
        await submit(client, f"w{number}")
    assert (await usage(client))["allowed"] is False
    with admin.begin() as connection:
        connection.execute(
            text(
                "UPDATE quota_reservations SET created_at = now() - interval '8 days'"
                " WHERE tenant_id = :t AND job_id = (SELECT job_id FROM quota_reservations"
                " WHERE tenant_id = :t ORDER BY created_at LIMIT 1)"
            ),
            {"t": await tenant_of(client)},
        )
    state = await usage(client)
    assert (state["used"], state["allowed"]) == (4, True)
    assert (await submit(client, "after-window")).status_code == 202


@pytest.mark.anyio
async def test_franchise_is_per_tenant_and_not_writable_by_api(client: httpx.AsyncClient) -> None:
    for number in range(5):
        await submit(client, f"a{number}")
    other = await account()
    try:
        assert (await usage(other))["used"] == 0
        assert (await submit(other, "b0")).status_code == 202
    finally:
        await other.aclose()
    me = (await client.get("/api/v1/me")).json()
    for statement in (
        "UPDATE quota_reservations SET status = 'released'",
        "DELETE FROM quota_reservations",
    ):
        with (
            pytest.raises(DBAPIError),
            tenant_session(UUID(me["tenantId"]), UUID(me["id"])) as session,
        ):
            session.execute(text(statement))
    with tenant_session(UUID(me["tenantId"]), UUID(me["id"])) as session:
        rows = session.execute(text("SELECT tenant_id FROM quota_reservations")).scalars().all()
    assert {str(row) for row in rows} == {me["tenantId"]} and len(rows) == 5


@pytest.mark.anyio
async def test_unavailable_plan_cannot_start_analyses(
    client: httpx.AsyncClient, admin: Engine
) -> None:
    with admin.begin() as connection:
        connection.execute(
            text("UPDATE tenant_plans SET plan_id = 'plus' WHERE tenant_id = :t"),
            {"t": await tenant_of(client)},
        )
    blocked = await submit(client, "plus")
    assert blocked.status_code == 403 and blocked.json()["code"] == "PLAN_UNAVAILABLE"
