from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app.contracts import TenantScope
from app.integrations.local_storage import LocalFileStorage
from app.integrations.mock import MockIdentityProvider, MockLLMProvider, MockPaymentProvider
from app.main import app
from app.modules.plans.registry import get_plans


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def client(anyio_backend: str) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as session,
    ):
        yield session


@pytest.mark.anyio
async def test_public_health_contract_and_version(client: httpx.AsyncClient) -> None:
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    assert (await client.get("/api/v1/status")).json()["phase"] == 0
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert "post" in paths["/api/v1/analyses"]
    assert "get" in paths["/api/v1/analyses/{analysis_id}/results"]


@pytest.mark.anyio
async def test_validation_hides_supplied_values_and_returns_request_id(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/api/v1/dev/session", json={"profile": "invalid-private-value"})
    assert response.status_code == 422
    assert "invalid-private-value" not in response.text
    assert response.json()["code"] == "INVALID_INPUT"
    assert response.json()["requestId"] == response.headers["X-Request-ID"]


@pytest.mark.anyio
async def test_private_routes_and_cross_origin_writes_are_rejected(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/api/v1/me")).json()["code"] == "SESSION_EXPIRED"
    response = await client.post(
        "/api/v1/dev/session",
        json={"profile": "empresa-a"},
        headers={"Origin": "https://unapproved.example.test"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "ORIGIN_DENIED"


def test_plan_catalog_has_only_basic_enabled() -> None:
    plans = {plan.id: plan for plan in get_plans().plans}
    assert plans["basic"].available and plans["basic"].pricing == "free"
    assert plans["basic"].analyses == 5 and plans["basic"].maxBytes == 2_000_000
    assert not plans["plus"].available and plans["plus"].pricing == "pending"
    assert plans["plus"].cycle == "month" and plans["plus"].retentionDays == 30


def test_mock_providers_run_without_credentials() -> None:
    scope = TenantScope(uuid4(), uuid4(), uuid4(), uuid4())
    assert MockIdentityProvider().resolve("empresa-a").subject == "empresa-a"
    with pytest.raises(ValueError):
        MockIdentityProvider().resolve("unavailable")
    assert "simulado" in MockLLMProvider().summarize({"records": 2})
    assert MockPaymentProvider().checkout(scope, "plus") == "disabled"


def test_local_storage_is_namespaced_and_does_not_follow_external_targets(tmp_path: Path) -> None:
    first, second = uuid4(), uuid4()
    provider = LocalFileStorage(tmp_path)
    provider.write(first, "sheets/input.csv", b"original")
    provider.write(second, "sheets/input.csv", b"separado")
    provider.write(first, "sheets/input.csv", b"atualizado")
    assert provider.read(first, "sheets/input.csv") == b"atualizado"
    assert provider.read(second, "sheets/input.csv") == b"separado"
    with pytest.raises(ValueError):
        provider.read(first, "../input.csv")
    (tmp_path / str(first) / "other").symlink_to(tmp_path / str(second), target_is_directory=True)
    with pytest.raises(ValueError):
        provider.read(first, "other/sheets/input.csv")
    provider.delete(first, "sheets/input.csv")
    provider.delete(first, "sheets/input.csv")
    assert provider.read(second, "sheets/input.csv") == b"separado"
