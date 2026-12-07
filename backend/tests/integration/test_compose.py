import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest

from app.modules.auth.profiles import PROFILES

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("DI_INTEGRATION") != "1",
        reason="Execute com DI_INTEGRATION=1 após inicializar o Compose",
    ),
]
BASE = os.environ.get("DI_TEST_BASE_URL", "http://127.0.0.1:8186")
ROOT = Path(__file__).resolve().parents[3]


def authenticate(client: httpx.Client, subject: str) -> None:
    response = client.post("/api/v1/dev/session", json={"profile": subject})
    assert response.status_code == 200, response.text
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/v1/me").json()["tenantId"] == str(PROFILES[subject].tenant_id)


def submit(client: httpx.Client, fixture: str, key: str) -> httpx.Response:
    return client.post(
        "/api/v1/analyses",
        json={"procedureId": "structural-profile", "fixtureKey": fixture},
        headers={"Idempotency-Key": key, "X-CSRF-Token": client.cookies["di_csrf"]},
    )


def wait_job(client: httpx.Client, job_id: str) -> dict[str, object]:
    deadline = monotonic() + 15
    while monotonic() < deadline:
        response = client.get("/api/v1/analyses/" + job_id)
        assert response.status_code == 200, response.text
        state: dict[str, object] = response.json()
        if state["status"] in {"completed", "failed", "cancelled"}:
            return state
        sleep(0.15)
    pytest.fail("A execução não chegou ao estado terminal no prazo")


def test_health_and_openapi_through_caddy() -> None:
    with httpx.Client(base_url=BASE) as client:
        response = client.get("/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "checks": {"postgres": "up", "redis": "up"}}
        assert client.get("/openapi.json").status_code == 200


def test_multipart_upload_and_removal_through_caddy() -> None:
    with httpx.Client(base_url=BASE) as client:
        authenticate(client, "empresa-b")
        quota_before = client.get("/api/v1/usage").raise_for_status().json()
        headers = {"X-CSRF-Token": client.cookies["di_csrf"], "Idempotency-Key": str(uuid4())}
        path = ROOT / "fixtures" / "synthetic_datasets" / "estoque_regular.xlsx"
        content = path.read_bytes()
        uploaded = client.post(
            "/api/v1/uploads", headers=headers, files={"files": (path.name, content)}
        )
        assert uploaded.status_code == 201, uploaded.text
        location = uploaded.headers["Location"]
        view = client.get(location).json()
        assert view == uploaded.json()
        assert view["totalBytes"] == len(content)
        assert view["files"][0]["format"] == "xlsx"
        structure_path = f"{location}/files/{view['files'][0]['id']}/structure"
        recognized = client.get(structure_path)
        assert recognized.status_code == 200, recognized.text
        (sheet,) = recognized.json()["sheets"]
        assert sheet["name"] == "Inventário"
        assert [region["address"] for region in sheet["regions"]] == ["A1:D4"]
        assert sheet["regions"][0]["headerRow"] == 1
        assert client.get("/api/v1/usage").raise_for_status().json() == quota_before
        assert client.delete(location, headers=headers).status_code == 204
        assert client.get(location).status_code == 404
        assert client.get(structure_path).status_code == 404


@pytest.mark.parametrize(
    ("fixture", "records", "empty", "header"),
    [("regular", 3, 1, 1), ("displaced", 4, 3, 4), ("regional", 3, 2, 1)],
)
def test_api_worker_persists_each_expected_result(
    fixture: str, records: int, empty: int, header: int
) -> None:
    with httpx.Client(base_url=BASE) as client:
        authenticate(client, "empresa-a")
        response = submit(client, fixture, str(uuid4()))
        assert response.status_code == 202, response.text
        job_id = response.json()["id"]
        assert response.headers["Location"].endswith(job_id)
        state = wait_job(client, job_id)
        assert state["status"] == "completed", state
        assert isinstance(state["durationMs"], int) and state["durationMs"] >= 0
        assert state["startedAt"] is not None and state["finishedAt"] is not None
        result = client.get(f"/api/v1/analyses/{job_id}/results").json()
        assert (result["records"], result["emptyCells"], result["headerRow"]) == (
            records,
            empty,
            header,
        )


def test_other_tenant_and_new_session_get_no_job_or_result() -> None:
    with httpx.Client(base_url=BASE) as first, httpx.Client(base_url=BASE) as second:
        authenticate(first, "empresa-a")
        authenticate(second, "empresa-b")
        job_id = submit(first, "regular", str(uuid4())).json()["id"]
        assert wait_job(first, job_id)["status"] == "completed"
        url = f"/api/v1/analyses/{job_id}"
        assert second.get(url).status_code == 404
        assert second.get(url + "/results").status_code == 404
        assert (
            second.post(
                url + "/cancel", headers={"X-CSRF-Token": second.cookies["di_csrf"]}
            ).status_code
            == 404
        )
        assert first.post(
            "/api/v1/auth/logout", headers={"X-CSRF-Token": first.cookies["di_csrf"]}
        ).json() == {"ok": True}
        assert first.get(url).status_code == 401
        authenticate(first, "empresa-a")
        assert first.get(url).status_code == 404


def test_idempotency_is_atomic_under_parallel_requests() -> None:
    with httpx.Client(base_url=BASE) as client:
        authenticate(client, "empresa-a")
        key = str(uuid4())
        with ThreadPoolExecutor(max_workers=6) as executor:
            responses = list(executor.map(lambda _: submit(client, "displaced", key), range(6)))
        assert {response.status_code for response in responses} == {202}
        (job_id,) = {response.json()["id"] for response in responses}
        assert wait_job(client, job_id)["status"] == "completed"
        conflict = submit(client, "regional", key)
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"


def test_postgres_rls_in_operational_role_and_transaction_resets_context() -> None:
    own = PROFILES["empresa-a"]
    other = PROFILES["empresa-b"]
    sql = f"""
        SELECT rolname || ':' || (rolsuper OR rolbypassrls)::text
            FROM pg_roles WHERE rolname IN ('di_api','di_worker') ORDER BY rolname;
        SELECT count(*) FROM workspaces;
        BEGIN;
        SET LOCAL di.tenant_id = '{own.tenant_id}';
        SET LOCAL di.user_id = '{own.user_id}';
        SELECT count(*) FROM workspaces;
        SELECT count(*) FROM workspaces WHERE id = '{other.workspace_id}';
        COMMIT;
        SELECT count(*) FROM workspaces;
    """
    result = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "postgres",
            "sh",
            "-c",
            'PGPASSWORD="$DI_DB_API_PASSWORD" exec psql -h 127.0.0.1 -U di_api -d "$POSTGRES_DB" -qAt -v ON_ERROR_STOP=1',
        ],
        cwd=ROOT,
        input=sql,
        text=True,
        check=True,
        capture_output=True,
        timeout=10,
    )
    assert result.stdout.splitlines() == ["di_api:false", "di_worker:false", "0", "1", "0", "0"]
