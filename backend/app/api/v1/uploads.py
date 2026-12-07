from collections.abc import AsyncGenerator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response, status
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.formparsers import MultiPartException, MultiPartParser

from app.core.errors import AppError, ErrorResponse
from app.modules.auth.service import CurrentScope
from app.modules.quota.service import usage
from app.modules.uploads.service import (
    UploadView,
    accept_files,
    delete_upload,
    get_upload,
    over_limit,
    read_upload_file,
    save_upload,
)
from app.modules.uploads.structure import Delimiter, FileStructure, recognize

router = APIRouter(
    prefix="/api/v1/uploads",
    tags=["Ingestão"],
    responses={code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 413, 415, 422)},
)
MAX_FILES = 16
MULTIPART_OVERHEAD = 64 * 1024


class CompleteMultipartParser(MultiPartParser):
    complete = False

    def on_end(self) -> None:
        self.complete = True

    async def parse(self) -> FormData:
        form = await super().parse()
        if not self.complete:
            await form.close()
            raise MultiPartException("Incomplete multipart body.")
        return form


async def _bounded_stream(request: Request, max_bytes: int) -> AsyncGenerator[bytes, None]:
    limit = max_bytes + MULTIPART_OVERHEAD
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise over_limit(max_bytes)
        yield chunk


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["files"],
                        "properties": {
                            "files": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": MAX_FILES,
                                "items": {"type": "string", "format": "binary"},
                            }
                        },
                    }
                }
            },
        }
    },
)
async def create(
    request: Request,
    response: Response,
    scope: CurrentScope,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._-]{1,128}$")
    ],
) -> UploadView:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "multipart/form-data":
        raise AppError(415, "INVALID_UPLOAD", "Use multipart/form-data para enviar os arquivos.")
    max_bytes = (await run_in_threadpool(usage, scope)).maxBytes
    length = request.headers.get("content-length", "")
    if (
        length.isascii()
        and length.isdecimal()
        and (len(length) > 20 or int(length) > max_bytes + MULTIPART_OVERHEAD)
    ):
        raise over_limit(max_bytes)
    parser = CompleteMultipartParser(
        request.headers, _bounded_stream(request, max_bytes), max_files=MAX_FILES, max_fields=0
    )
    try:
        form = await parser.parse()
    except MultiPartException as exc:
        raise AppError(400, "INVALID_MULTIPART", "Envio multipart inválido.") from exc
    try:
        files = await run_in_threadpool(accept_files, form, max_bytes)
    finally:
        await form.close()
    uploaded = await run_in_threadpool(save_upload, scope, files, idempotency_key)
    response.headers["Location"] = f"/api/v1/uploads/{uploaded.id}"
    return uploaded


@router.get("/{upload_id}")
def get(upload_id: UUID, scope: CurrentScope) -> UploadView:
    return get_upload(scope, upload_id)


@router.get("/{upload_id}/files/{file_id}/structure", tags=["Reconhecimento estrutural"])
def get_structure(
    upload_id: UUID, file_id: UUID, scope: CurrentScope, delimiter: Delimiter | None = None
) -> FileStructure:
    file, content = read_upload_file(scope, upload_id, file_id)
    return recognize(file, content, delimiter)


@router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(upload_id: UUID, scope: CurrentScope) -> None:
    delete_upload(scope, upload_id)
