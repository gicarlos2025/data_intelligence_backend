from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.datastructures import FormData, UploadFile

from app.contracts import TenantScope
from app.core.database import tenant_session
from app.core.errors import AppError
from app.modules.uploads.validation import FileFormat, validate_file


class FileView(BaseModel):
    id: UUID
    name: str
    bytes: int
    format: FileFormat
    sha256: str


class UploadView(BaseModel):
    id: UUID
    totalBytes: int
    files: list[FileView]


@dataclass(frozen=True)
class AcceptedFile:
    filename: str
    content: bytes
    format: FileFormat
    digest: str


def over_limit(max_bytes: int) -> AppError:
    return AppError(
        413, "FILE_TOO_LARGE", "O tamanho total excede o limite do plano.", {"maxBytes": max_bytes}
    )


def accept_files(form: FormData, max_bytes: int) -> list[AcceptedFile]:
    accepted = []
    remaining = max_bytes
    for field, file in form.multi_items():
        if field != "files" or not isinstance(file, UploadFile):
            raise AppError(422, "INVALID_UPLOAD", "Envie arquivos no campo files.")
        filename = file.filename or ""
        content = file.file.read(remaining + 1)
        if len(content) > remaining:
            raise over_limit(max_bytes)
        remaining -= len(content)
        file_format = validate_file(filename, content)
        accepted.append(AcceptedFile(filename, content, file_format, sha256(content).hexdigest()))
    if not accepted:
        raise AppError(422, "INVALID_UPLOAD", "Selecione ao menos um arquivo.")
    return accepted


def _view(session: Session, upload_id: UUID) -> UploadView:
    rows = (
        session.execute(
            text(
                """SELECT b.total_bytes, f.id AS id, f.filename AS name,
                      f.byte_count AS bytes, f.format, f.sha256
               FROM upload_batches b JOIN upload_files f ON f.upload_id = b.id
               WHERE b.id = :id ORDER BY f.position"""
            ),
            {"id": upload_id},
        )
        .mappings()
        .all()
    )
    if not rows:
        raise AppError(404, "UPLOAD_NOT_FOUND", "Lote de arquivos não encontrado.")
    return UploadView(
        id=upload_id,
        totalBytes=rows[0]["total_bytes"],
        files=[FileView.model_validate(row) for row in rows],
    )


def save_upload(scope: TenantScope, files: list[AcceptedFile], key: str) -> UploadView:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        upload_id = session.execute(
            text(
                """INSERT INTO upload_batches
                   (id, tenant_id, workspace_id, created_by, session_id, idempotency_key, total_bytes)
                   VALUES (:id, :tenant, :workspace, :user, :session, :key, :total)
                   ON CONFLICT (tenant_id, created_by, session_id, idempotency_key)
                   DO NOTHING RETURNING id"""
            ),
            {
                "id": uuid4(),
                "tenant": scope.tenant_id,
                "workspace": scope.workspace_id,
                "user": scope.user_id,
                "session": scope.session_id,
                "key": key,
                "total": sum(len(file.content) for file in files),
            },
        ).scalar_one_or_none()
        if upload_id is None:
            existing = session.execute(
                text("SELECT id FROM upload_batches WHERE idempotency_key = :key"),
                {"key": key},
            ).scalar_one_or_none()
            if existing is None:
                raise AppError(409, "UPLOAD_CHANGED", "O lote mudou. Repita a solicitação.")
            previous = _view(session, existing)
            if [(file.name, file.sha256) for file in previous.files] != [
                (file.filename, file.digest) for file in files
            ]:
                raise AppError(409, "IDEMPOTENCY_CONFLICT", "A chave identifica outro lote.")
            return previous
        session.execute(
            text(
                """INSERT INTO upload_files
                   (id, upload_id, position, filename, format, sha256, content)
                   VALUES (:id, :upload, :position, :name, :format, :digest, :content)"""
            ),
            [
                {
                    "id": uuid4(),
                    "upload": upload_id,
                    "position": position,
                    "name": file.filename,
                    "format": file.format,
                    "digest": file.digest,
                    "content": file.content,
                }
                for position, file in enumerate(files)
            ],
        )
        return _view(session, upload_id)


def get_upload(scope: TenantScope, upload_id: UUID) -> UploadView:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        return _view(session, upload_id)


def read_upload_file(scope: TenantScope, upload_id: UUID, file_id: UUID) -> tuple[FileView, bytes]:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        row = (
            session.execute(
                text(
                    """SELECT id, filename AS name, byte_count AS bytes, format, sha256, content
                   FROM upload_files WHERE upload_id = :upload AND id = :file"""
                ),
                {"upload": upload_id, "file": file_id},
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise AppError(404, "UPLOAD_FILE_NOT_FOUND", "Arquivo do lote não encontrado.")
    return FileView.model_validate(row), bytes(row["content"])


def delete_upload(scope: TenantScope, upload_id: UUID) -> None:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        deleted = session.execute(
            text("DELETE FROM upload_batches WHERE id = :id RETURNING id"), {"id": upload_id}
        ).scalar_one_or_none()
        if deleted is None:
            raise AppError(404, "UPLOAD_NOT_FOUND", "Lote de arquivos não encontrado.")
