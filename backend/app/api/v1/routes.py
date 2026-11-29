from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Response, status
from pydantic import BaseModel, ConfigDict

from app.analytics.fixtures import FIXTURES
from app.analytics.structural_profile import PROCEDURE_ID, PROCEDURE_VERSION, ProfileResult
from app.core.config import get_settings
from app.core.errors import AppError, ErrorResponse
from app.modules.analyses.model import AnalysisJob
from app.modules.analyses.service import cancel_queued, get_job, submit
from app.modules.auth.service import (
    COOKIE_NAME,
    CurrentScope,
    DemoSubject,
    Principal,
    principal,
    start_session,
)
from app.modules.plans.registry import Plan, get_plans

router = APIRouter(
    prefix="/api/v1",
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
FixtureKey = Literal["regular", "displaced", "regional"]
JobStatus = Literal["queued", "processing", "completed", "failed", "cancelled"]


class ServiceStatus(BaseModel):
    service: Literal["data-intelligence"] = "data-intelligence"
    version: str = "0.1.0"
    phase: Literal[0] = 0
    environment: Literal["development", "test"]
    planConfigVersion: str


class DemoSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: DemoSubject


class LogoutResponse(BaseModel):
    ok: Literal[True] = True


class FixtureOption(BaseModel):
    key: FixtureKey
    label: str


class ProcedureDefinition(BaseModel):
    id: Literal["structural-profile"] = PROCEDURE_ID
    version: str = PROCEDURE_VERSION
    title: str = "Reconhecimento estrutural e estatística básica"
    description: str = (
        "Identifica uma região tabular e calcula medidas a partir de uma amostra sintética."
    )
    synthetic: Literal[True] = True
    fixtures: list[FixtureOption]


class StartAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    procedureId: Literal["structural-profile"]
    fixtureKey: FixtureKey


class JobView(BaseModel):
    id: UUID
    procedureId: str
    procedureVersion: str
    fixtureKey: FixtureKey
    status: JobStatus
    createdAt: datetime
    startedAt: datetime | None
    finishedAt: datetime | None
    durationMs: int | None
    resultId: UUID | None
    cancelAllowed: bool
    errorCode: str | None

    @classmethod
    def from_job(cls, job: AnalysisJob) -> "JobView":
        return cls.model_validate(
            {
                "id": job.id,
                "procedureId": job.procedure_id,
                "procedureVersion": job.procedure_version,
                "fixtureKey": job.fixture_key,
                "status": job.status,
                "createdAt": job.created_at,
                "startedAt": job.started_at,
                "finishedAt": job.finished_at,
                "durationMs": job.duration_ms,
                "resultId": job.id if job.status == "completed" else None,
                "cancelAllowed": job.status == "queued",
                "errorCode": job.error_code,
            }
        )


def procedure_definition() -> ProcedureDefinition:
    return ProcedureDefinition(
        fixtures=[
            FixtureOption.model_validate({"key": key, "label": fixture.title})
            for key, fixture in FIXTURES.items()
        ]
    )


@router.get("/status", tags=["Operação"])
def service_status() -> ServiceStatus:
    return ServiceStatus(environment=get_settings().app_env, planConfigVersion=get_plans().version)


@router.get("/plans", tags=["Planos"])
def plans() -> list[Plan]:
    return get_plans().plans


@router.post("/dev/session", tags=["Identidade simulada"])
def demo_session(payload: DemoSessionRequest, response: Response) -> Principal:
    token, profile = start_session(payload.profile)
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.dev_session_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    return profile


@router.get("/me", tags=["Identidade simulada"])
def me(scope: CurrentScope) -> Principal:
    return principal(scope)


@router.post("/auth/logout", tags=["Identidade simulada"])
def logout(response: Response) -> LogoutResponse:
    response.delete_cookie(
        COOKIE_NAME, httponly=True, secure=get_settings().cookie_secure, samesite="strict"
    )
    return LogoutResponse()


@router.get("/procedures", tags=["Procedimentos"])
def procedures() -> list[ProcedureDefinition]:
    return [procedure_definition()]


@router.get("/procedures/{procedure_id}", tags=["Procedimentos"])
def procedure_metadata(procedure_id: str) -> ProcedureDefinition:
    if procedure_id != PROCEDURE_ID:
        raise AppError(404, "PROCEDURE_NOT_FOUND", "Procedimento desconhecido.")
    return procedure_definition()


@router.get("/procedures/{procedure_id}/schema", tags=["Procedimentos"])
def procedure_schema(procedure_id: str) -> dict[str, object]:
    if procedure_id != PROCEDURE_ID:
        raise AppError(404, "PROCEDURE_NOT_FOUND", "Procedimento desconhecido.")
    return StartAnalysisRequest.model_json_schema()


@router.post("/analyses", status_code=status.HTTP_202_ACCEPTED, tags=["Análises"])
def start_analysis(
    payload: StartAnalysisRequest,
    scope: CurrentScope,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9._-]{1,128}$")
    ],
    response: Response,
) -> JobView:
    job_id = submit(scope, payload.procedureId, payload.fixtureKey, idempotency_key)
    response.headers["Location"] = f"/api/v1/analyses/{job_id}"
    return JobView.from_job(get_job(scope, job_id))


@router.get("/analyses/{analysis_id}", tags=["Análises"])
def analysis_state(analysis_id: UUID, scope: CurrentScope) -> JobView:
    return JobView.from_job(get_job(scope, analysis_id))


@router.post("/analyses/{analysis_id}/cancel", tags=["Análises"])
def cancel_analysis(analysis_id: UUID, scope: CurrentScope) -> JobView:
    cancel_queued(scope, analysis_id)
    return JobView.from_job(get_job(scope, analysis_id))


@router.get("/analyses/{analysis_id}/results", tags=["Análises"])
def analysis_result(analysis_id: UUID, scope: CurrentScope) -> ProfileResult:
    job = get_job(scope, analysis_id)
    if job.result is None:
        raise AppError(409, "RESULT_UNAVAILABLE", "Resultado ainda indisponível.")
    return ProfileResult.model_validate(job.result)
