from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from app.core.database import get_engine
from app.integrations.mock import MOCK_ISSUER
from app.modules.auth.profiles import OWNER_ROLE_ID, PROFILES


def main() -> None:
    with get_engine().begin() as connection:
        connection.execute(
            text("INSERT INTO roles (id, code) VALUES (:id, 'owner') ON CONFLICT DO NOTHING"),
            {"id": OWNER_ROLE_ID},
        )
        for profile in PROFILES.values():
            params = {
                "user_id": profile.user_id,
                "tenant_id": profile.tenant_id,
                "workspace_id": profile.workspace_id,
                "name": profile.name,
                "email": profile.email,
                "issuer": MOCK_ISSUER,
                "subject": profile.subject,
                "identity_id": uuid5(NAMESPACE_URL, MOCK_ISSUER + ":" + profile.subject),
                "role_id": OWNER_ROLE_ID,
            }
            statements = (
                "INSERT INTO users (id, name, email) VALUES (:user_id, :name, :email)",
                "INSERT INTO tenants (id, name) VALUES (:tenant_id, :subject)",
                "INSERT INTO workspaces (id, tenant_id, name) VALUES (:workspace_id, :tenant_id, :name)",
                "INSERT INTO tenant_memberships (tenant_id, user_id, role_id)"
                " VALUES (:tenant_id, :user_id, :role_id)",
                "INSERT INTO tenant_plans (tenant_id) VALUES (:tenant_id)",
                "INSERT INTO external_identities (id, user_id, issuer, subject)"
                " VALUES (:identity_id, :user_id, :issuer, :subject)",
            )
            for statement in statements:
                connection.execute(text(statement + " ON CONFLICT DO NOTHING"), params)


if __name__ == "__main__":
    main()
