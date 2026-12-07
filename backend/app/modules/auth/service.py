import hashlib
import hmac
from functools import lru_cache
from json import dumps
from secrets import token_urlsafe
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Cookie, Depends, Header, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import text

from app.contracts import TenantScope
from app.core.config import get_settings
from app.core.database import get_engine, tenant_session
from app.core.errors import AppError
from app.integrations.mock import MOCK_ISSUER, MockIdentityProvider
from app.integrations.oidc import GoogleOidcProvider, OidcClaims, OidcProvider, new_pkce
from app.modules.auth.profiles import PROFILES

COOKIE_NAME = "di_session"
CSRF_COOKIE = "di_csrf"
OAUTH_COOKIE = "di_oauth"
CSRF_HEADER = "X-CSRF-Token"
OAUTH_STATE_SECONDS = 600
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
DemoSubject = Literal["empresa-a", "empresa-b"]


class Principal(BaseModel):
    id: UUID
    name: str
    email: str
    tenantId: UUID
    workspaceId: UUID
    role: str
    plan: Literal["basic", "plus"]
    synthetic: bool


class NewSession(BaseModel):
    token: str
    csrf: str
    max_age: int


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


@lru_cache
def _state_serializer() -> URLSafeTimedSerializer:
    secret = get_settings().dev_session_secret
    key = secret.get_secret_value() if secret else token_urlsafe(48)
    return URLSafeTimedSerializer(key, salt="data-intelligence-oidc-state-v1")


@lru_cache
def get_oidc_provider() -> OidcProvider:
    return GoogleOidcProvider(get_settings())


def audit(
    action: str,
    outcome: Literal["success", "failure"],
    scope: TenantScope | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    with get_engine().begin() as connection:
        connection.execute(
            text(
                "SELECT auth_audit(:tenant, :user, :session, :action, :outcome, CAST(:d AS jsonb))"
            ),
            {
                "tenant": scope.tenant_id if scope else None,
                "user": scope.user_id if scope else None,
                "session": scope.session_id if scope else None,
                "action": action,
                "outcome": outcome,
                "d": dumps(detail or {}),
            },
        )


def principal(scope: TenantScope) -> Principal:
    with tenant_session(scope.tenant_id, scope.user_id, scope.session_id) as session:
        found = (
            session.execute(
                text(
                    """
                SELECT users.id, users.name, users.email,
                    memberships.tenant_id AS "tenantId",
                    workspaces.id AS "workspaceId", roles.code AS role,
                    tenant_plans.plan_id AS plan,
                    external_identities.issuer = :mock AS synthetic
                FROM tenant_memberships AS memberships
                JOIN users ON users.id = memberships.user_id
                JOIN roles ON roles.id = memberships.role_id
                JOIN workspaces ON workspaces.tenant_id = memberships.tenant_id
                JOIN tenant_plans ON tenant_plans.tenant_id = memberships.tenant_id
                JOIN external_identities ON external_identities.user_id = users.id
                WHERE memberships.tenant_id = :tenant AND memberships.user_id = :user_id
                  AND workspaces.id = :workspace
                ORDER BY external_identities.id LIMIT 1
                """
                ),
                {
                    "tenant": scope.tenant_id,
                    "user_id": scope.user_id,
                    "workspace": scope.workspace_id,
                    "mock": MOCK_ISSUER,
                },
            )
            .mappings()
            .one_or_none()
        )
    if found is None:
        raise AppError(401, "SESSION_EXPIRED", "A sessão expirou.")
    return Principal.model_validate(dict(found))


def establish_session(claims: OidcClaims) -> tuple[NewSession, Principal]:
    """Provisiona (de forma idempotente) a conta e abre uma sessão revogável."""
    token, csrf = token_urlsafe(48), token_urlsafe(32)
    max_age = get_settings().session_seconds
    with get_engine().begin() as connection:
        user_id, tenant_id, workspace_id = connection.execute(
            text("SELECT * FROM auth_provision(:issuer, :subject, :email, :name)"),
            {
                "issuer": claims.issuer,
                "subject": claims.subject,
                "email": claims.email,
                "name": claims.name,
            },
        ).one()
        session_id = connection.execute(
            text("SELECT auth_create_session(:user, :tenant, :workspace, :token, :csrf, :ttl)"),
            {
                "user": user_id,
                "tenant": tenant_id,
                "workspace": workspace_id,
                "token": _digest(token),
                "csrf": _digest(csrf),
                "ttl": max_age,
            },
        ).scalar_one()
    scope = TenantScope(tenant_id, user_id, workspace_id, session_id)
    profile = principal(scope)
    audit("auth.login", "success", scope, {"issuer": claims.issuer})
    return NewSession(token=token, csrf=csrf, max_age=max_age), profile


def start_session(subject: DemoSubject) -> tuple[NewSession, Principal]:
    identity = MockIdentityProvider().resolve(subject)
    profile = PROFILES[subject]
    return establish_session(
        OidcClaims(identity.issuer, identity.subject, profile.email, profile.name)
    )


def begin_login(provider: OidcProvider) -> tuple[str, str]:
    """Devolve a URL de autorização e o cookie assinado com state, nonce e verifier PKCE."""
    state, nonce = token_urlsafe(32), token_urlsafe(32)
    verifier, challenge = new_pkce()
    url = provider.authorization_url(state, nonce, challenge)
    cookie = _state_serializer().dumps({"s": state, "n": nonce, "v": verifier})
    return url, cookie


def finish_login(
    provider: OidcProvider, code: str, state: str, state_cookie: str | None
) -> tuple[NewSession, Principal]:
    try:
        saved = _state_serializer().loads(state_cookie or "", max_age=OAUTH_STATE_SECONDS)
        if not hmac.compare_digest(str(saved["s"]).encode(), state.encode()):
            raise BadSignature("state")
        nonce, verifier = str(saved["n"]), str(saved["v"])
    except (BadSignature, KeyError, TypeError):
        audit("auth.login", "failure", detail={"reason": "invalid_state"})
        raise AppError(401, "INVALID_STATE", "Login inválido ou expirado.") from None
    try:
        claims = provider.exchange(code, verifier, nonce)
    except AppError as error:
        audit("auth.login", "failure", detail={"reason": error.code})
        raise
    return establish_session(claims)


def revoke(token: str | None, scope: TenantScope | None) -> None:
    if not token:
        return
    with get_engine().begin() as connection:
        revoked = connection.execute(
            text("SELECT auth_revoke_session(:token, 'logout')"), {"token": _digest(token)}
        ).scalar_one()
    if revoked:
        audit("auth.logout", "success", scope)


def _resolve(token: str | None) -> tuple[TenantScope, bytes] | None:
    if not token:
        return None
    with get_engine().begin() as connection:
        row = connection.execute(
            text("SELECT * FROM auth_resolve_session(:token)"), {"token": _digest(token)}
        ).one_or_none()
    if row is None:
        return None
    session_id, user_id, tenant_id, workspace_id, csrf_hash = row
    return TenantScope(tenant_id, user_id, workspace_id, session_id), bytes(csrf_hash)


def _check_csrf(request: Request, expected: bytes, supplied: str | None) -> None:
    if request.method in SAFE_METHODS:
        return
    if not supplied or not hmac.compare_digest(_digest(supplied), expected):
        raise AppError(403, "CSRF_REJECTED", "Token CSRF ausente ou inválido.")


def current_scope(
    request: Request,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> TenantScope:
    resolved = _resolve(token)
    if resolved is None:
        raise AppError(401, "SESSION_EXPIRED", "A sessão expirou.")
    scope, csrf_hash = resolved
    _check_csrf(request, csrf_hash, csrf)
    principal(scope)
    return scope


def optional_session(
    request: Request,
    token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None,
    csrf: Annotated[str | None, Header(alias=CSRF_HEADER)] = None,
) -> tuple[str | None, TenantScope | None]:
    """Para o logout: sem sessão válida é um no-op; com sessão, exige CSRF."""
    resolved = _resolve(token)
    if resolved is None:
        return token, None
    _check_csrf(request, resolved[1], csrf)
    return token, resolved[0]


CurrentScope = Annotated[TenantScope, Depends(current_scope)]
OptionalSession = Annotated[tuple[str | None, TenantScope | None], Depends(optional_session)]
