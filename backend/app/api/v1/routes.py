from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict

from app.analytics.fixtures import FIXTURES
from app.analytics.structural_profile import PROCEDURE_ID, PROCEDURE_VERSION, ProfileResult
from app.core.config import get_settings
from app.core.errors import AppError, ErrorResponse
from app.integrations.oidc import OidcProvider
from app.modules.analyses.model import AnalysisJob
from app.modules.analyses.service import cancel_queued, get_job, submit
from app.modules.auth.service import (
    COOKIE_NAME,
    CSRF_COOKIE,
    OAUTH_COOKIE,
    OAUTH_STATE_SECONDS,
    CurrentScope,
    DemoSubject,
    NewSession,
    OptionalSession,
    Principal,
    begin_login,
    finish_login,
    get_oidc_provider,
    principal,
    revoke,
    start_session,
)
from app.modules.plans.registry import Plan, get_plans
from app.modules.quota.service import Usage, usage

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
    phase: Literal[1] = 1
    environment: Literal["development", "test", "production"]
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


def set_session_cookies(response: Response, session: NewSession) -> None:
    secure = get_settings().cookie_secure
    response.set_cookie(
        COOKIE_NAME,
        session.token,
        max_age=session.max_age,
        httponly=True,
        secure=secure,
        samesite="strict",
    )
    # Legível pelo SPA, que o devolve no cabeçalho X-CSRF-Token (double submit).
    response.set_cookie(
        CSRF_COOKIE,
        session.csrf,
        max_age=session.max_age,
        httponly=False,
        secure=secure,
        samesite="strict",
    )


def clear_session_cookies(response: Response) -> None:
    secure = get_settings().cookie_secure
    response.delete_cookie(COOKIE_NAME, httponly=True, secure=secure, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, secure=secure, samesite="strict")


class AuthUrl(BaseModel):
    url: str


@router.get("/usage", tags=["Planos"])
def current_usage(scope: CurrentScope) -> Usage:
    return usage(scope)


class Subscription(BaseModel):
    plan: Literal["basic", "plus"]
    retentionDays: int
    checkoutAvailable: Literal[False] = False
    creditsAvailable: Literal[False] = False
    cancellationAvailable: Literal[False] = False
    credits: int | None = None


@router.get("/subscriptions/current", tags=["Planos"])
def current_subscription(scope: CurrentScope) -> Subscription:
    plan = next(item for item in get_plans().plans if item.id == principal(scope).plan)
    return Subscription(plan=plan.id, retentionDays=plan.retentionDays)


@router.post("/auth/google", tags=["Identidade"])
def google_login(
    response: Response, provider: Annotated[OidcProvider, Depends(get_oidc_provider)]
) -> AuthUrl:
    url, state_cookie = begin_login(provider)
    response.set_cookie(
        OAUTH_COOKIE,
        state_cookie,
        max_age=OAUTH_STATE_SECONDS,
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
        path="/api/v1/auth",
    )
    return AuthUrl(url=url)


@router.get(
    "/auth/callback",
    tags=["Identidade"],
    response_class=RedirectResponse,
    status_code=status.HTTP_303_SEE_OTHER,
)
def google_callback(
    code: str,
    state: str,
    provider: Annotated[OidcProvider, Depends(get_oidc_provider)],
    state_cookie: Annotated[str | None, Cookie(alias=OAUTH_COOKIE)] = None,
) -> RedirectResponse:
    frontend = get_settings().frontend_url.rstrip("/")
    try:
        session, _ = finish_login(provider, code, state, state_cookie)
    except AppError as error:
        failure = RedirectResponse(
            f"{frontend}/entrar?status=recusado&error={error.code}", status.HTTP_303_SEE_OTHER
        )
        failure.delete_cookie(OAUTH_COOKIE, path="/api/v1/auth")
        return failure
    redirect = RedirectResponse(f"{frontend}/entrar?status=concluido", status.HTTP_303_SEE_OTHER)
    set_session_cookies(redirect, session)
    redirect.delete_cookie(OAUTH_COOKIE, path="/api/v1/auth")
    return redirect


@router.post("/dev/session", tags=["Identidade simulada"])
def demo_session(payload: DemoSessionRequest, response: Response) -> Principal:
    if get_settings().app_env == "production":
        raise AppError(404, "NOT_FOUND", "Recurso indisponível.")
    session, profile = start_session(payload.profile)
    set_session_cookies(response, session)
    return profile


@router.get("/me", tags=["Identidade"])
@router.get("/auth/session", tags=["Identidade"])
def me(scope: CurrentScope) -> Principal:
    return principal(scope)


@router.post("/auth/logout", tags=["Identidade"])
def logout(response: Response, current: OptionalSession) -> LogoutResponse:
    token, scope = current
    revoke(token, scope)
    clear_session_cookies(response)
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
