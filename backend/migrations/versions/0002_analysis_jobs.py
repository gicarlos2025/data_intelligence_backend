"""Execuções demonstrativas, idempotência por sessão e RLS operacional."""

from alembic import op

revision = "0002_analysis_jobs"
down_revision = "0001_identity"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('di.tenant_id', true), '')::uuid"
USER = "created_by = nullif(current_setting('di.user_id', true), '')::uuid"
SESSION = "session_id = nullif(current_setting('di.session_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(
        """CREATE TABLE analysis_jobs (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL,
            workspace_id uuid NOT NULL,
            created_by uuid NOT NULL,
            session_id uuid NOT NULL,
            idempotency_key varchar(128) NOT NULL,
            procedure_id varchar(64) NOT NULL,
            procedure_version varchar(32) NOT NULL,
            fixture_key varchar(64) NOT NULL,
            status varchar(20) NOT NULL DEFAULT 'queued',
            created_at timestamptz NOT NULL DEFAULT now(),
            started_at timestamptz,
            finished_at timestamptz,
            duration_ms bigint CHECK (duration_ms >= 0),
            error_code varchar(64),
            result jsonb,
            FOREIGN KEY (tenant_id, workspace_id) REFERENCES workspaces(tenant_id, id),
            FOREIGN KEY (tenant_id, created_by) REFERENCES tenant_memberships(tenant_id, user_id),
            CONSTRAINT uq_analysis_idempotency UNIQUE
                (tenant_id, created_by, session_id, idempotency_key),
            CONSTRAINT ck_analysis_status CHECK
                (status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')),
            CONSTRAINT ck_analysis_result CHECK ((status = 'completed') = (result IS NOT NULL)),
            CONSTRAINT ck_analysis_finished CHECK
                ((status IN ('completed', 'failed', 'cancelled')) = (finished_at IS NOT NULL))
        )"""
    )
    op.execute("CREATE INDEX ix_analysis_tenant_created ON analysis_jobs (tenant_id, created_at)")
    op.execute("ALTER TABLE analysis_jobs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE analysis_jobs FORCE ROW LEVEL SECURITY")
    api_scope = f"{TENANT} AND {USER} AND {SESSION}"
    op.execute(
        f"CREATE POLICY analysis_api ON analysis_jobs TO di_api USING ({api_scope}) "
        f"WITH CHECK ({api_scope})"
    )
    op.execute(
        f"CREATE POLICY analysis_worker ON analysis_jobs TO di_worker USING ({TENANT}) "
        f"WITH CHECK ({TENANT})"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE(status, finished_at) ON analysis_jobs TO di_api")
    op.execute(
        "GRANT SELECT, UPDATE(status, started_at, finished_at, duration_ms, error_code, result)"
        " ON analysis_jobs TO di_worker"
    )


def downgrade() -> None:
    op.drop_table("analysis_jobs")
