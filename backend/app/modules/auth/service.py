from functools import lru_cache
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Cookie, Depends
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from app.contracts import TenantScope
from app.core.config import get_settings
from app.core.database import tenant_session
from app.core.errors import AppError
from app.integrations.mock import MOCK_ISSUER, MockIdentityProvider
from app.modules.auth.profiles import PROFILES

COOKIE_NAME = "di_demo_session"
DemoSubject = Literal["empresa-a", "empresa-b"]


class Principal(BaseModel):
    id: UUID
    name: str
    email: str
    tenantId: UUID
    workspaceId: UUID
    role: str
    plan: Literal["basic"] = "basic"
    synthetic: Literal[True] = True


class SessionClaims(BaseModel):
    subject: DemoSubject
    sid: UUID


@lru_cache
def _serializer() -> URLSafeTimedSerializer:
    secret = get_settings().dev_session_secret
    key = secret.get_secret_value() if secret else token_urlsafe(48)
    return URLSafeTimedSerializer(key, salt="data-intelligence-demo-v1")


def _scope(claims: SessionClaims) -> TenantScope:
    profile = PROFILES[claims.subject]
    return TenantScope(profile.tenant_id, profile.user_id, profile.workspace_id, claims.sid)


def principal(scope: TenantScope) -> Principal:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        found = (
            session.execute(
                text(
                    """
                SELECT users.id, users.name, users.email,
                    memberships.tenant_id AS "tenantId",
                    workspaces.id AS "workspaceId", roles.code AS role
                FROM tenant_memberships AS memberships
                JOIN users ON users.id = memberships.user_id
                JOIN roles ON roles.id = memberships.role_id
                JOIN workspaces ON workspaces.tenant_id = memberships.tenant_id
                WHERE memberships.tenant_id = :tenant AND memberships.user_id = :user_id
                  AND workspaces.id = :workspace
                """
                ),
                {
                    "tenant": scope.tenant_id,
                    "user_id": scope.user_id,
                    "workspace": scope.workspace_id,
                },
            )
            .mappings()
            .one_or_none()
        )
    if found is None:
        raise AppError(401, "SESSION_EXPIRED", "A sessão demonstrativa expirou.")
    return Principal.model_validate(dict(found))


def start_session(subject: DemoSubject) -> tuple[str, Principal]:
    identity = MockIdentityProvider().resolve(subject)
    if identity.issuer != MOCK_ISSUER or identity.subject != subject:
        raise AppError(401, "INVALID_IDENTITY", "Identidade demonstrativa inválida.")
    claims = SessionClaims(subject=subject, sid=uuid4())
    scope = _scope(claims)
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        identity_id = session.execute(
            text(
                "SELECT id FROM external_identities WHERE issuer = :issuer AND subject = :subject"
            ),
            {"issuer": identity.issuer, "subject": identity.subject},
        ).scalar_one_or_none()
    if identity_id is None:
        raise AppError(401, "INVALID_IDENTITY", "Identidade demonstrativa indisponível.")
    profile = principal(scope)
    return _serializer().dumps(claims.model_dump(mode="json")), profile


def current_scope(
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
) -> TenantScope:
    try:
        if not token:
            raise BadSignature("missing")
        claims = SessionClaims.model_validate(
            _serializer().loads(token, max_age=get_settings().dev_session_seconds)
        )
    except (BadSignature, ValidationError):
        raise AppError(401, "SESSION_EXPIRED", "A sessão demonstrativa expirou.") from None
    scope = _scope(claims)
    principal(scope)
    return scope


CurrentScope = Annotated[TenantScope, Depends(current_scope)]
