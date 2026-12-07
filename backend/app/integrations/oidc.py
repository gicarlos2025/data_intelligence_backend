"""OpenID Connect com PKCE. O Google real e o provedor simulado compartilham a validação."""

import base64
import hashlib
import hmac
from dataclasses import dataclass
from secrets import token_urlsafe
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWK

from app.core.config import Settings
from app.core.errors import AppError

ALGORITHMS = ["RS256"]


@dataclass(frozen=True)
class OidcClaims:
    issuer: str
    subject: str
    email: str
    name: str


class OidcProvider(Protocol):
    def authorization_url(self, state: str, nonce: str, challenge: str) -> str: ...
    def exchange(self, code: str, verifier: str, nonce: str) -> OidcClaims: ...


def new_pkce() -> tuple[str, str]:
    verifier = token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_id_token(
    token: str,
    keys: list[dict[str, Any]],
    *,
    issuer: str,
    audience: str,
    nonce: str,
) -> OidcClaims:
    """Valida assinatura, emissor, audiência, expiração, nonce e e-mail verificado."""
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        match = [key for key in keys if key.get("kid") == kid]
        if len(match) != 1:
            raise jwt.InvalidTokenError("kid")
        claims = jwt.decode(
            token,
            PyJWK.from_dict(match[0]).key,
            algorithms=ALGORITHMS,
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
        )
    except (jwt.PyJWTError, ValueError, KeyError):
        raise AppError(401, "INVALID_IDENTITY", "Identidade não validada.") from None
    email = claims.get("email")
    if (
        not hmac_equal(str(claims["nonce"]), nonce)
        or claims.get("email_verified") is not True
        or not isinstance(email, str)
        or not email
    ):
        raise AppError(401, "INVALID_IDENTITY", "Identidade não validada.")
    name = claims.get("name")
    return OidcClaims(
        issuer=str(claims["iss"]),
        subject=str(claims["sub"]),
        email=email.lower(),
        name=name if isinstance(name, str) and name else email,
    )


def hmac_equal(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode(), right.encode())


class GoogleOidcProvider:
    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        if not (settings.oidc_client_id and settings.oidc_client_secret):
            raise AppError(503, "AUTH_NOT_CONFIGURED", "Login Google indisponível.")
        self.settings = settings
        self.client = client or httpx.Client(timeout=5.0)
        self._discovery: dict[str, Any] | None = None

    def _document(self) -> dict[str, Any]:
        if self._discovery is None:
            url = self.settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
            try:
                response = self.client.get(url)
                response.raise_for_status()
                document: dict[str, Any] = response.json()
            except (httpx.HTTPError, ValueError):
                raise AppError(
                    503, "AUTH_UNAVAILABLE", "Provedor de identidade indisponível."
                ) from None
            if document.get("issuer") != self.settings.oidc_issuer:
                raise AppError(503, "AUTH_UNAVAILABLE", "Provedor de identidade indisponível.")
            self._discovery = document
        return self._discovery

    def authorization_url(self, state: str, nonce: str, challenge: str) -> str:
        query = urlencode(
            {
                "client_id": self.settings.oidc_client_id,
                "redirect_uri": self.settings.oidc_redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        return str(self._document()["authorization_endpoint"]) + "?" + query

    def exchange(self, code: str, verifier: str, nonce: str) -> OidcClaims:
        assert self.settings.oidc_client_secret is not None
        document = self._document()
        try:
            response = self.client.post(
                document["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.settings.oidc_redirect_uri,
                    "client_id": self.settings.oidc_client_id,
                    "client_secret": self.settings.oidc_client_secret.get_secret_value(),
                    "code_verifier": verifier,
                },
            )
            response.raise_for_status()
            id_token = response.json()["id_token"]
            keys = self.client.get(document["jwks_uri"]).raise_for_status().json()["keys"]
        except (httpx.HTTPError, KeyError, ValueError):
            raise AppError(401, "INVALID_IDENTITY", "Identidade não validada.") from None
        return verify_id_token(
            id_token,
            keys,
            issuer=self.settings.oidc_issuer,
            audience=str(self.settings.oidc_client_id),
            nonce=nonce,
        )
