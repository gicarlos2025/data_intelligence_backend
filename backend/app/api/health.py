from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.database import get_engine

router = APIRouter(prefix="/health", tags=["Operação"])


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["up", "down"]]


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url.get_secret_value(), socket_connect_timeout=1, socket_timeout=1
    )


@router.get("/live")
def live() -> Liveness:
    return Liveness()


@router.get("/ready", responses={503: {"model": Readiness}})
def ready(response: Response) -> Readiness:
    checks: dict[str, Literal["up", "down"]] = {}
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT id FROM analysis_jobs LIMIT 0"))
        checks["postgres"] = "up"
    except SQLAlchemyError:
        checks["postgres"] = "down"
    try:
        checks["redis"] = "up" if get_redis().ping() else "down"
    except RedisError:
        checks["redis"] = "down"
    if "down" in checks.values():
        response.status_code = 503
        return Readiness(status="unavailable", checks=checks)
    return Readiness(status="ok", checks=checks)
