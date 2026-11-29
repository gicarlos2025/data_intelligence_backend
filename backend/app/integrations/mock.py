from typing import Literal

from pydantic import JsonValue

from app.contracts import Identity, TenantScope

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
