"""Schema de identidade, vínculos e workspaces com RLS."""

from alembic import op

revision = "0001_identity"
down_revision = None
branch_labels = None
depends_on = None

TENANT_ID = "nullif(current_setting('di.tenant_id', true), '')::uuid"
USER_ID = "nullif(current_setting('di.user_id', true), '')::uuid"


def upgrade() -> None:
    statements = (
        """CREATE TABLE users (
            id uuid PRIMARY KEY,
            name text NOT NULL,
            email text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""",
        """CREATE TABLE external_identities (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id),
            issuer text NOT NULL, subject text NOT NULL,
            UNIQUE (issuer, subject)
        )""",
        """CREATE TABLE roles (
            id uuid PRIMARY KEY, code text NOT NULL UNIQUE
        )""",
        """CREATE TABLE tenants (
            id uuid PRIMARY KEY, name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        )""",
        """CREATE TABLE tenant_memberships (
            tenant_id uuid NOT NULL REFERENCES tenants(id),
            user_id uuid NOT NULL REFERENCES users(id),
            role_id uuid NOT NULL REFERENCES roles(id),
            PRIMARY KEY (tenant_id, user_id)
        )""",
        """CREATE TABLE workspaces (
            id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES tenants(id),
            name text NOT NULL, UNIQUE (tenant_id, id)
        )""",
        "CREATE INDEX ix_external_identities_user ON external_identities (user_id)",
        "CREATE INDEX ix_memberships_user ON tenant_memberships (user_id)",
        "GRANT SELECT ON users, external_identities, roles, tenants, tenant_memberships, workspaces TO di_api",
    )
    for statement in statements:
        op.execute(statement)
    predicates = {
        "users": f"id = {USER_ID}",
        "external_identities": f"user_id = {USER_ID}",
        "tenants": f"id = {TENANT_ID}",
        "tenant_memberships": f"tenant_id = {TENANT_ID} AND user_id = {USER_ID}",
        "workspaces": f"tenant_id = {TENANT_ID}",
    }
    for table, predicate in predicates.items():
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY scope_{table} ON {table} FOR SELECT TO di_api USING ({predicate})"
        )


def downgrade() -> None:
    for table in (
        "workspaces",
        "tenant_memberships",
        "tenants",
        "roles",
        "external_identities",
        "users",
    ):
        op.drop_table(table)
