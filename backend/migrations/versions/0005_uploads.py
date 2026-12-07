"""Lotes de ingestão isolados por empresa, usuário e sessão."""

from alembic import op

revision = "0005_uploads"
down_revision = "0004_quota"
branch_labels = None
depends_on = None

SCOPE = """tenant_id = nullif(current_setting('di.tenant_id', true), '')::uuid
    AND created_by = nullif(current_setting('di.user_id', true), '')::uuid
    AND session_id = nullif(current_setting('di.session_id', true), '')::uuid"""
FILE_SCOPE = "EXISTS (SELECT 1 FROM upload_batches b WHERE b.id = upload_files.upload_id)"


def upgrade() -> None:
    statements = (
        """CREATE TABLE upload_batches (
            id uuid PRIMARY KEY,
            tenant_id uuid NOT NULL,
            workspace_id uuid NOT NULL,
            created_by uuid NOT NULL,
            session_id uuid NOT NULL REFERENCES auth_sessions(id) ON DELETE CASCADE,
            idempotency_key varchar(128) NOT NULL,
            total_bytes integer NOT NULL CHECK (total_bytes > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (tenant_id, workspace_id) REFERENCES workspaces(tenant_id, id),
            FOREIGN KEY (tenant_id, created_by) REFERENCES tenant_memberships(tenant_id, user_id),
            UNIQUE (tenant_id, created_by, session_id, idempotency_key)
        )""",
        """CREATE TABLE upload_files (
            id uuid PRIMARY KEY,
            upload_id uuid NOT NULL REFERENCES upload_batches(id) ON DELETE CASCADE,
            position integer NOT NULL CHECK (position >= 0),
            filename text NOT NULL,
            format text NOT NULL CHECK (format IN ('xlsx', 'csv', 'tsv', 'txt')),
            sha256 char(64) NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
            content bytea NOT NULL CHECK (octet_length(content) > 0),
            byte_count integer GENERATED ALWAYS AS (octet_length(content)) STORED,
            UNIQUE (upload_id, position)
        )""",
        "CREATE INDEX ix_upload_batches_session ON upload_batches (session_id)",
        "ALTER TABLE upload_batches ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE upload_batches FORCE ROW LEVEL SECURITY",
        "ALTER TABLE upload_files ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE upload_files FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY upload_batch_api ON upload_batches TO di_api USING ({SCOPE}) "
        f"WITH CHECK ({SCOPE})",
        f"CREATE POLICY upload_files_read ON upload_files FOR SELECT TO di_api USING ({FILE_SCOPE})",
        f"CREATE POLICY upload_files_insert ON upload_files FOR INSERT TO di_api "
        f"WITH CHECK ({FILE_SCOPE})",
        "GRANT SELECT, INSERT, DELETE ON upload_batches TO di_api",
        "GRANT SELECT (id, upload_id, position, filename, format, sha256, byte_count), "
        "INSERT (id, upload_id, position, filename, format, sha256, content) "
        "ON upload_files TO di_api",
    )
    for statement in statements:
        op.execute(statement)


def downgrade() -> None:
    op.drop_table("upload_files")
    op.drop_table("upload_batches")
