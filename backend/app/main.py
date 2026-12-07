from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from time import perf_counter_ns
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api.health import router as health_router
from app.api.v1.routes import router as v1_router
from app.api.v1.uploads import router as uploads_router
from app.core.config import get_settings
from app.core.errors import AppError, ErrorResponse
from app.core.logging import configure_logging, event
from app.modules.plans.registry import get_plans


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    get_plans()
    yield


app = FastAPI(
    title="Data Intelligence SaaS",
    summary="Fundação da API REST, identidade (Fase 01) e procedimento sintético.",
    version="0.1.0",
    lifespan=lifespan,
)
settings = get_settings()
if settings.allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-CSRF-Token"],
    )


def error_response(
    request: Request, status: int, code: str, message: str, details: dict[str, Any] | None = None
) -> JSONResponse:
    body = ErrorResponse(
        code=code, message=message, requestId=request.state.request_id, details=details
    )
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status)


@app.middleware("http")
async def operational_context(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    request.state.request_id = str(uuid4())
    start = perf_counter_ns()
    origin = request.headers.get("origin")
    own_origin = f"{request.url.scheme}://{request.url.netloc}"
    if (
        origin
        and request.method not in {"GET", "HEAD", "OPTIONS"}
        and origin != own_origin
        and origin not in settings.allowed_origins
    ):
        response: Response = error_response(request, 403, "ORIGIN_DENIED", "Origem não autorizada.")
    else:
        try:
            response = await call_next(request)
        except Exception:
            response = error_response(request, 500, "INTERNAL_ERROR", "Erro interno da API.")
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    if not request.url.path.startswith("/health/") or response.status_code >= 400:
        route = request.scope.get("route")
        event(
            "http.request",
            requestId=request.state.request_id,
            method=request.method,
            route=getattr(route, "path", "unmatched"),
            status=response.status_code,
            durationMs=(perf_counter_ns() - start) // 1_000_000,
        )
    return response


@app.exception_handler(AppError)
async def on_app_error(request: Request, exc: AppError) -> JSONResponse:
    return error_response(request, exc.status, exc.code, exc.message, exc.details)


@app.exception_handler(HTTPException)
async def on_http_error(request: Request, exc: HTTPException) -> JSONResponse:
    code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
    return error_response(request, exc.status_code, code, "Requisição não disponível.")


@app.exception_handler(RequestValidationError)
async def on_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    locations = [".".join(str(part) for part in error["loc"]) for error in exc.errors()]
    return error_response(
        request, 422, "INVALID_INPUT", "Revise os parâmetros da requisição.", {"fields": locations}
    )


app.include_router(health_router)
app.include_router(v1_router)
app.include_router(uploads_router)
