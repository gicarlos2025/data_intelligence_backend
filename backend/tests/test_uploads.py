import asyncio
import os
from collections.abc import AsyncIterator
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import httpx
import pytest
from openpyxl import Workbook

from app.core.errors import AppError
from app.main import app
from app.modules.uploads.validation import validate_file

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_datasets"
TEXT = "código;valor\nA;15\n".encode()
db = pytest.mark.skipif(os.environ.get("DI_DB_TESTS") != "1", reason="Requer DI_DB_TESTS=1")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_accepts_real_xlsx_and_tabular_text_fixtures() -> None:
    path = FIXTURES / "estoque_regular.xlsx"
    assert validate_file(path.name, path.read_bytes()) == "xlsx"
    assert validate_file("regional.CSV", TEXT) == "csv"
    assert validate_file("regional.tsv", "código\tvalor\n".encode("utf-16")) == "tsv"
    assert validate_file("regional.txt", TEXT.decode().encode("cp1252")) == "txt"


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("../dados.csv", TEXT, "INVALID_FILENAME"),
        ("pasta\\dados.csv", TEXT, "INVALID_FILENAME"),
        ("dados.csv", b"", "EMPTY_FILE"),
        ("dados.xls", TEXT, "UNSUPPORTED_FILE_TYPE"),
        ("dados.csv", b"%PDF-1.5", "INVALID_FILE_CONTENT"),
        ("dados.xlsx", TEXT, "INVALID_FILE_CONTENT"),
        ("dados.txt", b"texto sem separador", "INVALID_FILE_CONTENT"),
    ],
)
def test_rejects_invalid_names_formats_and_signatures(name: str, data: bytes, code: str) -> None:
    with pytest.raises(AppError) as failure:
        validate_file(name, data)
    assert failure.value.code == code


def test_rejects_workbook_with_a_formula() -> None:
    workbook = Workbook()
    assert workbook.active is not None
    workbook.active["A1"] = "=1+1"
    payload = BytesIO()
    workbook.save(payload)
    with pytest.raises(AppError) as failure:
        validate_file("com-formula.xlsx", payload.getvalue())
    assert failure.value.code == "UNSAFE_FILE_CONTENT"


def test_rejects_xlsx_with_external_relationship_and_caps_archive_size(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workbook = Workbook()
    assert workbook.active is not None
    workbook.active["A1"] = "Referência externa"
    workbook.active["A1"].hyperlink = "https://example.invalid/"
    payload = BytesIO()
    workbook.save(payload)
    with pytest.raises(AppError) as failure:
        validate_file("link.xlsx", payload.getvalue())
    assert failure.value.code == "UNSAFE_FILE_CONTENT"

    monkeypatch.setattr("app.modules.uploads.validation.MAX_EXPANDED_BYTES", 32)
    archive_buffer = BytesIO()
    with ZipFile(archive_buffer, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("workbook.xml", "x" * 33)
    with pytest.raises(AppError) as failure:
        validate_file("grande.xlsx", archive_buffer.getvalue())
    assert failure.value.code == "ARCHIVE_LIMIT"


@pytest.fixture
async def client(anyio_backend: str) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as session:
        yield session


async def login(client: httpx.AsyncClient, profile: str = "empresa-a") -> dict[str, str]:
    session = await client.post("/api/v1/dev/session", json={"profile": profile})
    assert session.status_code == 200, session.text
    return {"X-CSRF-Token": client.cookies["di_csrf"], "Idempotency-Key": str(uuid4())}


@pytest.mark.anyio
async def test_upload_requires_a_session(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/uploads",
        headers={"Idempotency-Key": str(uuid4())},
        files={"files": ("dados.csv", TEXT)},
    )
    assert response.status_code == 401


@db
@pytest.mark.anyio
async def test_upload_retries_and_delete_are_isolated_to_the_session(
    client: httpx.AsyncClient,
) -> None:
    headers = await login(client)
    files = [("files", ("dados.csv", TEXT)), ("files", ("outros.tsv", b"a\t1\n"))]
    rejected = await client.post(
        "/api/v1/uploads", files=files, headers={"Idempotency-Key": str(uuid4())}
    )
    assert rejected.status_code == 403

    responses = await asyncio.gather(
        *(client.post("/api/v1/uploads", headers=headers, files=files) for _ in range(4))
    )
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses
    ]
    view = responses[0].json()
    assert all(response.json() == view for response in responses)
    assert view["totalBytes"] == len(TEXT) + 4
    assert [file["name"] for file in view["files"]] == ["dados.csv", "outros.tsv"]
    assert view["files"][0]["sha256"] == sha256(TEXT).hexdigest()
    path = responses[0].headers["location"]
    assert (await client.get(path)).json() == view
    structure_path = f"{path}/files/{view['files'][0]['id']}/structure"
    recognized = await client.get(structure_path)
    assert recognized.status_code == 200, recognized.text
    result = recognized.json()
    assert result["file"] == view["files"][0]
    assert result["delimiter"] == ";"
    assert result["sheets"][0]["regions"][0]["headerRow"] == 1
    assert "content" not in result and "content" not in result["file"]
    assert (
        await client.get(f"/api/v1/uploads/{uuid4()}/files/{view['files'][0]['id']}/structure")
    ).status_code == 404
    conflict = await client.post(
        "/api/v1/uploads", headers=headers, files={"files": ("diferente.csv", TEXT)}
    )
    assert (conflict.status_code, conflict.json()["code"]) == (409, "IDEMPOTENCY_CONFLICT")

    for profile in ("empresa-b", "empresa-a"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as outsider:
            outside_headers = await login(outsider, profile)
            assert (await outsider.get(path)).status_code == 404
            assert (await outsider.get(structure_path)).status_code == 404
            assert (await outsider.delete(path, headers=outside_headers)).status_code == 404
    assert (await client.delete(path, headers=headers)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert (await client.get(structure_path)).status_code == 404


@db
@pytest.mark.anyio
async def test_upload_caps_total_bytes_and_does_not_save_partial_batches(
    client: httpx.AsyncClient,
) -> None:
    headers = await login(client)
    limit = (await client.get("/api/v1/usage")).json()["maxBytes"]
    half = b"x" * (limit // 2)
    response = await client.post(
        "/api/v1/uploads",
        headers=headers,
        files=[("files", ("a.csv", half)), ("files", ("b.csv", half + b"xx"))],
    )
    assert (response.status_code, response.json()["code"]) == (413, "FILE_TOO_LARGE")
    assert response.json()["details"]["maxBytes"] == limit

    invalid = await client.post(
        "/api/v1/uploads",
        headers=headers,
        files=[("files", ("bom.csv", TEXT)), ("files", ("privado.xlsx", b"payload-sensivel"))],
    )
    assert invalid.status_code == 422
    assert "privado.xlsx" not in invalid.text and "payload-sensivel" not in invalid.text
    retried = await client.post(
        "/api/v1/uploads", headers=headers, files={"files": ("completo.csv", half + half)}
    )
    assert retried.status_code == 201, retried.text
    assert retried.json()["totalBytes"] == limit
    assert (await client.delete(retried.headers["location"], headers=headers)).status_code == 204


@db
@pytest.mark.anyio
async def test_multipart_rejects_truncation_and_stops_reading_oversized_stream(
    client: httpx.AsyncClient,
) -> None:
    headers = {
        **await login(client),
        "Content-Type": "multipart/form-data; boundary=test-boundary",
    }
    prefix = (
        b'--test-boundary\r\nContent-Disposition: form-data; name="files"; filename="a.csv"\r\n\r\n'
    )
    truncated = await client.post(
        "/api/v1/uploads",
        headers=headers,
        content=prefix
        + TEXT
        + b'\r\n--test-boundary\r\nContent-Disposition: form-data; name="files"',
    )
    assert (truncated.status_code, truncated.json()["code"]) == (400, "INVALID_MULTIPART")

    fully_read = False

    async def chunks() -> AsyncIterator[bytes]:
        nonlocal fully_read
        yield prefix
        yield b"a" * 2_100_000
        fully_read = True
        yield b"\r\n--test-boundary--\r\n"

    oversized = await client.post("/api/v1/uploads", headers=headers, content=chunks())
    assert oversized.status_code == 413, oversized.text
    assert not fully_read
