from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class DemoProfile:
    subject: str
    user_id: UUID
    tenant_id: UUID
    workspace_id: UUID
    name: str
    email: str


def _profile(letter: str, suffix: int) -> DemoProfile:
    return DemoProfile(
        subject=f"empresa-{letter.lower()}",
        user_id=UUID(int=10_000 + suffix),
        tenant_id=UUID(int=20_000 + suffix),
        workspace_id=UUID(int=30_000 + suffix),
        name=f"Conta sintética {letter}",
        email=f"empresa-{letter.lower()}@example.test",
    )


PROFILES = {profile.subject: profile for profile in (_profile("A", 1), _profile("B", 2))}
OWNER_ROLE_ID = UUID(int=40_001)
