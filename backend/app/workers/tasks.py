from datetime import UTC, datetime
from time import perf_counter_ns
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import Connection, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.analytics.structural_profile import DemoProcedureRegistry
from app.contracts import UsageMeasurement
from app.core.config import get_settings
from app.core.database import get_engine, tenant_session
from app.core.logging import event
from app.modules.analyses.model import AnalysisJob
from app.observability.metrics import OpenTelemetryUsageMetering
from app.workers.celery_app import TASK_NAME, celery_app

LOCK_KEY = "hashtextextended(CAST(:job AS text), 0)"


def execute(tenant_id: UUID, job_id: UUID) -> None:
    with get_engine().connect() as connection:
        parameters = {"job": str(job_id)}
        locked = connection.execute(
            text(f"SELECT pg_try_advisory_lock({LOCK_KEY})"), parameters
        ).scalar_one()
        connection.commit()
        if not locked:
            return
        try:
            _run_locked(connection, tenant_id, job_id)
        finally:
            try:
                connection.execute(text(f"SELECT pg_advisory_unlock({LOCK_KEY})"), parameters)
                connection.commit()
            except SQLAlchemyError:
                connection.invalidate()
                raise


def _run_locked(connection: Connection, tenant_id: UUID, job_id: UUID) -> None:
    with tenant_session(tenant_id, connection=connection) as session:
        job = session.scalars(
            select(AnalysisJob).where(AnalysisJob.id == job_id).with_for_update()
        ).one_or_none()
        if job is None or job.status not in {"queued", "processing"}:
            return
        job.status = "processing"
        if job.started_at is None:
            job.started_at = datetime.now(UTC)
    event("analysis.started", jobId=str(job_id), procedure=job.procedure_id)

    clock = perf_counter_ns()
    result: dict[str, JsonValue] | None = None
    error = None
    try:
        procedure = DemoProcedureRegistry(get_settings().fixtures_dir).get(job.procedure_id)
        if procedure.version == job.procedure_version:
            result = procedure.run(job.fixture_key)
        else:
            error = "PROCEDURE_VERSION_MISMATCH"
    except Exception:
        error = "DEMO_ANALYSIS_FAILED"
    duration = (perf_counter_ns() - clock) // 1_000_000
    outcome = "completed" if result is not None else "failed"
    with tenant_session(tenant_id, connection=connection) as session:
        active = session.get(AnalysisJob, job_id)
        if active is None:
            return
        active.status = outcome
        active.finished_at = datetime.now(UTC)
        active.duration_ms = duration
        active.error_code = error
        active.result = result
    OpenTelemetryUsageMetering().record(UsageMeasurement(job.procedure_id, outcome, duration))
    event(
        "analysis.finished",
        jobId=str(job_id),
        procedure=job.procedure_id,
        status=outcome,
        durationMs=duration,
        errorCode=error,
    )


def run_demo_analysis(tenant_id: str, job_id: str) -> None:
    execute(UUID(tenant_id), UUID(job_id))


celery_app.task(
    name=TASK_NAME,
    autoretry_for=(SQLAlchemyError,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)(run_demo_analysis)
