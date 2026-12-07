"""Leitura operacional de uploads para reconhecimento estrutural."""

from alembic import op

revision = "0006_upload_structure"
down_revision = "0005_uploads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT SELECT (content) ON upload_files TO di_api")


def downgrade() -> None:
    op.execute("REVOKE SELECT (content) ON upload_files FROM di_api")
