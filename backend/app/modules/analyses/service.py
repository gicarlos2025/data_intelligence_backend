from datetime import UTC, datetime
from uuid import UUID, uuid4

from kombu.exceptions import OperationalError
from redis.exceptions import RedisError
from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.analytics.fixtures import FIXTURES
from app.analytics.structural_profile import PROCEDURE_ID, PROCEDURE_VERSION
from app.contracts import TenantScope
from app.core.database import tenant_session
from app.core.errors import AppError
from app.core.logging import event
from app.modules.analyses.model import AnalysisJob
from app.modules.quota.service import reserve
from app.workers.celery_app import TASK_NAME, celery_app


def submit(scope: TenantScope, procedure: str, fixture: str, key: str) -> UUID:
    if procedure != PROCEDURE_ID:
        raise AppError(404, "PROCEDURE_NOT_FOUND", "Procedimento desconhecido.")
    if fixture not in FIXTURES:
        raise AppError(422, "FIXTURE_NOT_FOUND", "Amostra sintética desconhecida.")
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        # A franquia só é reservada para solicitações novas: repetir a chave não consome outra.
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:k AS text), 0))"),
            {"k": f"{scope.tenant_id}:{scope.user_id}:{scope.session_id}:{key}"},
        )
        job = session.scalars(
            select(AnalysisJob).where(
                AnalysisJob.tenant_id == scope.tenant_id,
                AnalysisJob.created_by == scope.user_id,
                AnalysisJob.session_id == scope.session_id,
                AnalysisJob.idempotency_key == key,
            )
        ).one_or_none()
        if job is None:
            job_id = uuid4()
            session.execute(
                insert(AnalysisJob).values(
                    id=job_id,
                    tenant_id=scope.tenant_id,
                    created_by=scope.user_id,
                    workspace_id=scope.workspace_id,
                    session_id=scope.session_id,
                    idempotency_key=key,
                    procedure_id=procedure,
                    procedure_version=PROCEDURE_VERSION,
                    fixture_key=fixture,
                )
            )
            reserve(session, scope, job_id)
            job = session.scalars(select(AnalysisJob).where(AnalysisJob.id == job_id)).one()
        if (job.procedure_id, job.fixture_key) != (procedure, fixture):
            raise AppError(409, "IDEMPOTENCY_CONFLICT", "A chave identifica outra solicitação.")
    if job.status == "queued":
        try:
            celery_app.send_task(
                TASK_NAME,
                args=[str(scope.tenant_id), str(job.id)],
                task_id=str(job.id),
                retry=False,
            )
        except (OperationalError, RedisError, OSError):
            event("analysis.queue_unavailable", jobId=str(job.id))
            raise AppError(
                503,
                "QUEUE_UNAVAILABLE",
                "Fila indisponível. Repita a solicitação com a mesma chave de idempotência.",
            ) from None
    return job.id


def get_job(scope: TenantScope, job_id: UUID) -> AnalysisJob:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        job = session.get(AnalysisJob, job_id)
        if job is None:
            raise AppError(404, "ANALYSIS_NOT_FOUND", "Análise não encontrada.")
        return job


def cancel_queued(scope: TenantScope, job_id: UUID) -> None:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        updated = session.execute(
            update(AnalysisJob)
            .where(AnalysisJob.id == job_id, AnalysisJob.status == "queued")
            .values(status="cancelled", finished_at=datetime.now(UTC))
            .returning(AnalysisJob.id)
        ).scalar_one_or_none()
        if updated is not None:
            return
        job = session.get(AnalysisJob, job_id)
        if job is None:
            raise AppError(404, "ANALYSIS_NOT_FOUND", "Análise não encontrada.")
        if job.status != "cancelled":
            raise AppError(
                409, "ANALYSIS_NOT_CANCELLABLE", "Somente análises em fila podem ser canceladas."
            )
