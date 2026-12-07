"""Franquia por tenant: janela móvel, reserva atômica e devolução em falha ou cancelamento.

A regra de janela é provisória (docs/product/DECISOES_PENDENTES.md).
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.contracts import TenantScope
from app.core.database import tenant_session
from app.core.errors import AppError
from app.modules.plans.registry import Plan, get_plans

CYCLE_DAYS = {"week": 7, "month": 30}


class Usage(BaseModel):
    total: int
    used: int
    remaining: int
    maxBytes: int
    nextRelease: datetime | None
    allowed: bool


def _plan(session: Session, tenant_id: UUID) -> Plan:
    plan_id = session.execute(text("SELECT plan_id FROM tenant_plans")).scalar_one_or_none()
    plan = next((p for p in get_plans().plans if p.id == plan_id), None)
    if plan is None or not plan.available:
        raise AppError(403, "PLAN_UNAVAILABLE", "O plano da conta não está disponível.")
    return plan


def _measure(session: Session, tenant_id: UUID, plan: Plan) -> Usage:
    row = (
        session.execute(
            text(
                """
            SELECT count(*) AS used,
                min(created_at) + make_interval(days => :days) AS release
            FROM quota_reservations
            WHERE tenant_id = :tenant AND status IN ('reserved', 'consumed')
              AND created_at > now() - make_interval(days => :days)
            """
            ),
            {"tenant": tenant_id, "days": CYCLE_DAYS[plan.cycle]},
        )
        .mappings()
        .one()
    )
    used = int(row["used"])
    exhausted = used >= plan.analyses
    return Usage(
        total=plan.analyses,
        used=used,
        remaining=max(plan.analyses - used, 0),
        maxBytes=plan.maxBytes,
        nextRelease=row["release"] if exhausted else None,
        allowed=not exhausted,
    )


def usage(scope: TenantScope) -> Usage:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        return _measure(session, scope.tenant_id, _plan(session, scope.tenant_id))


def reserve(session: Session, scope: TenantScope, job_id: UUID) -> None:
    """Reserva uma unidade dentro da transação que cria o job.

    O advisory lock por tenant serializa solicitações concorrentes, sem exigir UPDATE em tenant_plans.
    """
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended('quota:' || CAST(:t AS text), 0))"),
        {"t": scope.tenant_id},
    )
    plan = _plan(session, scope.tenant_id)
    current = _measure(session, scope.tenant_id, plan)
    if not current.allowed:
        raise AppError(
            429,
            "QUOTA_EXCEEDED",
            "Franquia esgotada para o período.",
            {"nextRelease": current.model_dump(mode="json")["nextRelease"]},
        )
    session.execute(
        text(
            "INSERT INTO quota_reservations (job_id, tenant_id, plan_id)"
            " VALUES (:job, :tenant, :plan)"
        ),
        {"job": job_id, "tenant": scope.tenant_id, "plan": plan.id},
    )
