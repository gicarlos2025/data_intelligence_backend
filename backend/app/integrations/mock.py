from typing import Literal

from pydantic import JsonValue

from app.contracts import Identity, TenantScope
from app.core.errors import AppError
from app.integrations.oidc import OidcClaims

MOCK_ISSUER = "urn:data-intelligence:development"


class MockIdentityProvider:
    def resolve(self, proof: str) -> Identity:
        if proof not in {"empresa-a", "empresa-b"}:
            raise ValueError("Identidade sintética desconhecida")
        return Identity(issuer=MOCK_ISSUER, subject=proof)


class MockLLMProvider:
    def summarize(self, metadata: dict[str, JsonValue]) -> str:
        return "Parecer simulado de desenvolvimento. Os resultados vêm do procedimento Python."


class MockPaymentProvider:
    def checkout(self, scope: TenantScope, plan_id: str) -> Literal["disabled"]:
        return "disabled"


class SimulatedOidcProvider:
    """Provedor OIDC local para testes: assina tokens RS256 reais com chave efêmera."""

    issuer = "https://oidc.simulated.test"
    client_id = "simulated-client"

    def __init__(self) -> None:
        import json

        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa

        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key()))
        self.keys = [{**jwk, "kid": "sim-1", "alg": "RS256", "use": "sig"}]
        self.accounts: dict[str, dict[str, object]] = {}
        self.claim_overrides: dict[str, object] = {}
        self.expected_challenge: str | None = None
        self.last_nonce = ""

    def authorization_url(self, state: str, nonce: str, challenge: str) -> str:
        self.last_nonce, self.expected_challenge = nonce, challenge
        return f"{self.issuer}/authorize?state={state}"

    def mint(self, code: str, nonce: str, key_id: str = "sim-1") -> str:
        import time

        import jwt

        now = int(time.time())
        claims: dict[str, object] = {
            "iss": self.issuer,
            "aud": self.client_id,
            "sub": code,
            "iat": now,
            "exp": now + 300,
            "nonce": nonce,
            "email": f"{code}@example.test",
            "email_verified": True,
            "name": f"Usuário {code}",
            **self.claim_overrides,
        }
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": key_id})

    def exchange(self, code: str, verifier: str, nonce: str) -> "OidcClaims":
        import base64
        import hashlib

        from app.integrations.oidc import verify_id_token

        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != self.expected_challenge:
            raise AppError(401, "INVALID_IDENTITY", "Identidade não validada.")
        return verify_id_token(
            self.mint(code, self.last_nonce),
            self.keys,
            issuer=self.issuer,
            audience=self.client_id,
            nonce=nonce,
        )
