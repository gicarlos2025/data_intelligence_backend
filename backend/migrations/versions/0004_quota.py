"""Reserva de franquia por análise, com estado derivado do ciclo de vida do job."""

from alembic import op

revision = "0004_quota"
down_revision = "0003_sessions_audit"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('di.tenant_id', true), '')::uuid"


def upgrade() -> None:
    statements = (
        """CREATE TABLE quota_reservations (
            job_id uuid PRIMARY KEY REFERENCES analysis_jobs(id),
            tenant_id uuid NOT NULL REFERENCES tenants(id),
            plan_id text NOT NULL CHECK (plan_id IN ('basic', 'plus')),
            status text NOT NULL DEFAULT 'reserved'
                CHECK (status IN ('reserved', 'consumed', 'released')),
            created_at timestamptz NOT NULL DEFAULT now(),
            finalized_at timestamptz,
            CHECK ((status = 'reserved') = (finalized_at IS NULL))
        )""",
        """CREATE INDEX ix_quota_active ON quota_reservations (tenant_id, created_at)
            WHERE status IN ('reserved', 'consumed')""",
        # Execuções anteriores à fase: concluídas consomem, as demais já terminaram sem custo.
        """INSERT INTO quota_reservations
            (job_id, tenant_id, plan_id, status, created_at, finalized_at)
            SELECT j.id, j.tenant_id, coalesce(p.plan_id, 'basic'),
                CASE j.status WHEN 'completed' THEN 'consumed'
                    WHEN 'failed' THEN 'released' WHEN 'cancelled' THEN 'released'
                    ELSE 'reserved' END,
                j.created_at,
                CASE WHEN j.status IN ('queued', 'processing') THEN NULL
                    ELSE coalesce(j.finished_at, j.created_at) END
            FROM analysis_jobs j LEFT JOIN tenant_plans p ON p.tenant_id = j.tenant_id""",
        "ALTER TABLE quota_reservations ENABLE ROW LEVEL SECURITY",
        "GRANT SELECT, INSERT ON quota_reservations TO di_api",
        f"""CREATE POLICY quota_api_select ON quota_reservations FOR SELECT TO di_api
            USING ({TENANT})""",
        f"""CREATE POLICY quota_api_insert ON quota_reservations FOR INSERT TO di_api
            WITH CHECK ({TENANT} AND status = 'reserved')""",
        """CREATE FUNCTION quota_follow_job() RETURNS trigger
            LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
            BEGIN
                UPDATE quota_reservations SET
                    status = CASE WHEN NEW.status = 'completed' THEN 'consumed' ELSE 'released' END,
                    finalized_at = now()
                WHERE job_id = NEW.id AND status = 'reserved';
                RETURN NULL;
            END $$""",
        """CREATE TRIGGER analysis_quota_follow AFTER UPDATE OF status ON analysis_jobs
            FOR EACH ROW WHEN (NEW.status IN ('completed', 'failed', 'cancelled')
                AND OLD.status IS DISTINCT FROM NEW.status)
            EXECUTE FUNCTION quota_follow_job()""",
    )
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TRIGGER analysis_quota_follow ON analysis_jobs")
    op.execute("DROP FUNCTION quota_follow_job()")
    op.drop_table("quota_reservations")
