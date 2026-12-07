"""Fase 01: OIDC com PKCE, sessões revogáveis, CSRF, auditoria e isolamento.

Os testes de token não precisam de banco. Os demais exigem PostgreSQL migrado e
DI_DB_TESTS=1, com DATABASE_URL (role di_api) e DI_TEST_ADMIN_URL (role de migração).
"""

import os
import time
from collections.abc import AsyncIterator, Iterator
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.database import tenant_session
from app.core.errors import AppError
from app.integrations.mock import SimulatedOidcProvider
from app.integrations.oidc import verify_id_token
from app.main import app
from app.modules.auth.service import get_oidc_provider

db = pytest.mark.skipif(os.environ.get("DI_DB_TESTS") != "1", reason="Requer DI_DB_TESTS=1")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def provider() -> Iterator[SimulatedOidcProvider]:
    simulated = SimulatedOidcProvider()
    app.dependency_overrides[get_oidc_provider] = lambda: simulated
    yield simulated
    app.dependency_overrides.pop(get_oidc_provider, None)


@pytest.fixture
async def client(
    anyio_backend: str, provider: SimulatedOidcProvider
) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as session:
        yield session


@pytest.fixture
def admin() -> Iterator[object]:
    engine = create_engine(os.environ["DI_TEST_ADMIN_URL"])
    yield engine
    engine.dispose()


async def login(client: httpx.AsyncClient, subject: str) -> httpx.Response:
    started = await client.post("/api/v1/auth/google")
    assert started.status_code == 200, started.text
    state = parse_qs(urlparse(started.json()["url"]).query)["state"][0]
    return await client.get("/api/v1/auth/callback", params={"code": subject, "state": state})


def claims_for(provider: SimulatedOidcProvider, **overrides: object) -> str:
    provider.claim_overrides = overrides
    return provider.mint("alice", "nonce-1")


def verify(provider: SimulatedOidcProvider, token: str, nonce: str = "nonce-1") -> None:
    verify_id_token(
        token, provider.keys, issuer=provider.issuer, audience=provider.client_id, nonce=nonce
    )


def test_valid_token_is_accepted(provider: SimulatedOidcProvider) -> None:
    claims = verify_id_token(
        claims_for(provider),
        provider.keys,
        issuer=provider.issuer,
        audience=provider.client_id,
        nonce="nonce-1",
    )
    assert (claims.issuer, claims.subject, claims.email) == (
        provider.issuer,
        "alice",
        "alice@example.test",
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://evil.test"},
        {"aud": "other-client"},
        {"exp": int(time.time()) - 10},
        {"nonce": "different"},
        {"email_verified": False},
        {"email": None},
    ],
)
def test_token_claims_are_enforced(
    provider: SimulatedOidcProvider, overrides: dict[str, object]
) -> None:
    token = claims_for(provider, **overrides)
    with pytest.raises(AppError) as error:
        verify(provider, token)
    assert error.value.code == "INVALID_IDENTITY"


def test_token_signature_and_algorithm_are_enforced(provider: SimulatedOidcProvider) -> None:
    other = SimulatedOidcProvider()
    with pytest.raises(AppError):
        verify(provider, other.mint("alice", "nonce-1"))
    with pytest.raises(AppError):
        verify(provider, provider.mint("alice", "nonce-1", key_id="unknown"))
    unsigned = jwt.encode({"sub": "alice"}, key=None, algorithm="none")
    with pytest.raises(AppError):
        verify(provider, unsigned)
    hmac_token = jwt.encode({"sub": "alice"}, "x" * 64, algorithm="HS256", headers={"kid": "sim-1"})
    with pytest.raises(AppError):
        verify(provider, hmac_token)


@db
@pytest.mark.anyio
async def test_login_provisions_account_idempotently(client: httpx.AsyncClient) -> None:
    first = await login(client, "user-one")
    assert first.status_code == 303 and first.headers["location"].endswith(
        "/entrar?status=concluido"
    )
    cookies = first.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("di_session="))
    assert "HttpOnly" in session_cookie and "SameSite=strict" in session_cookie
    me = (await client.get("/api/v1/auth/session")).json()
    assert me["plan"] == "basic" and me["synthetic"] is False and me["role"] == "owner"
    client.cookies.clear()
    again = (await login(client, "user-one")).status_code
    assert again == 303
    assert (await client.get("/api/v1/me")).json()["tenantId"] == me["tenantId"]
    client.cookies.clear()
    await login(client, "user-two")
    assert (await client.get("/api/v1/me")).json()["tenantId"] != me["tenantId"]


@db
@pytest.mark.anyio
async def test_invalid_callbacks_do_not_create_sessions(client: httpx.AsyncClient) -> None:
    started = await client.post("/api/v1/auth/google")
    state = parse_qs(urlparse(started.json()["url"]).query)["state"][0]
    wrong = await client.get("/api/v1/auth/callback", params={"code": "x", "state": "forged"})
    assert wrong.status_code == 303 and "error=INVALID_STATE" in wrong.headers["location"]
    client.cookies.clear()
    missing = await client.get("/api/v1/auth/callback", params={"code": "x", "state": state})
    assert "error=INVALID_STATE" in missing.headers["location"]
    assert (await client.get("/api/v1/me")).status_code == 401


@db
@pytest.mark.anyio
async def test_state_is_single_use(client: httpx.AsyncClient) -> None:
    started = await client.post("/api/v1/auth/google")
    state = parse_qs(urlparse(started.json()["url"]).query)["state"][0]
    first = await client.get("/api/v1/auth/callback", params={"code": "once", "state": state})
    assert "error" not in first.headers["location"]
    cleared = [c for c in first.headers.get_list("set-cookie") if c.startswith("di_oauth=")]
    assert cleared and "Max-Age=0" in cleared[0]
    client.cookies.clear()
    replay = await client.get("/api/v1/auth/callback", params={"code": "once", "state": state})
    assert "error=INVALID_STATE" in replay.headers["location"]
    assert (await client.get("/api/v1/me")).status_code == 401


@db
@pytest.mark.anyio
async def test_pkce_mismatch_is_rejected(
    client: httpx.AsyncClient, provider: SimulatedOidcProvider
) -> None:
    started = await client.post("/api/v1/auth/google")
    state = parse_qs(urlparse(started.json()["url"]).query)["state"][0]
    provider.expected_challenge = "tampered"
    response = await client.get("/api/v1/auth/callback", params={"code": "p", "state": state})
    assert "error=INVALID_IDENTITY" in response.headers["location"]
    assert (await client.get("/api/v1/me")).status_code == 401


@db
@pytest.mark.anyio
async def test_csrf_and_revocation(client: httpx.AsyncClient) -> None:
    await login(client, "csrf-user")
    token = client.cookies.get("di_session")
    csrf = client.cookies.get("di_csrf")
    assert token and csrf
    rejected = await client.post("/api/v1/auth/logout")
    assert rejected.status_code == 403 and rejected.json()["code"] == "CSRF_REJECTED"
    forged = await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": "forged"})
    assert forged.status_code == 403
    assert (await client.get("/api/v1/me")).status_code == 200
    assert (
        await client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    ).status_code == 200
    client.cookies.set("di_session", token, domain="testserver.local")
    assert (await client.get("/api/v1/me")).json()["code"] == "SESSION_EXPIRED"
    assert (await client.post("/api/v1/auth/logout")).status_code == 200


@db
@pytest.mark.anyio
async def test_session_expiry_and_audit_trail(client: httpx.AsyncClient, admin: object) -> None:
    await login(client, "expiring")
    assert (await client.get("/api/v1/me")).status_code == 200
    with admin.begin() as connection:  # type: ignore[attr-defined]
        connection.execute(
            text(
                "UPDATE auth_sessions SET created_at = now() - interval '2 hours',"
                " expires_at = now() - interval '1 hour'"
            )
        )
        logins = connection.execute(
            text("SELECT count(*) FROM audit_events WHERE action = 'auth.login'")
        ).scalar_one()
    assert logins >= 1
    assert (await client.get("/api/v1/me")).json()["code"] == "SESSION_EXPIRED"


@db
@pytest.mark.anyio
async def test_tenants_are_isolated_and_api_role_is_restricted(client: httpx.AsyncClient) -> None:
    await login(client, "company-a")
    first = (await client.get("/api/v1/me")).json()
    client.cookies.clear()
    await login(client, "company-b")
    second = (await client.get("/api/v1/me")).json()
    from uuid import UUID

    with tenant_session(UUID(first["tenantId"]), UUID(first["id"])) as session:
        plans = session.execute(text("SELECT tenant_id FROM tenant_plans")).scalars().all()
        users = session.execute(text("SELECT id FROM users")).scalars().all()
    assert [str(p) for p in plans] == [first["tenantId"]]
    assert [str(u) for u in users] == [first["id"]] and second["id"] != first["id"]
    for statement in (
        "SELECT * FROM auth_sessions",
        "SELECT * FROM audit_events",
        "INSERT INTO audit_events (action, outcome) VALUES ('x', 'success')",
        "UPDATE tenant_plans SET plan_id = 'plus'",
    ):
        with (
            pytest.raises(DBAPIError),
            tenant_session(UUID(first["tenantId"]), UUID(first["id"])) as session,
        ):
            session.execute(text(statement))


@db
@pytest.mark.anyio
async def test_demo_login_is_disabled_in_production(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import routes
    from app.core.config import get_settings

    monkeypatch.setattr(
        routes, "get_settings", lambda: get_settings().model_copy(update={"app_env": "production"})
    )
    response = await client.post("/api/v1/dev/session", json={"profile": "empresa-a"})
    assert response.status_code == 404


@db
@pytest.mark.anyio
async def test_demo_session_still_works_and_is_marked_synthetic(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/dev/session", json={"profile": "empresa-a"})
    assert response.status_code == 200
    assert response.json()["synthetic"] is True and response.json()["plan"] == "basic"
