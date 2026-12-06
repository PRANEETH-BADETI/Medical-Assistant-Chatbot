"""Record upload time for new reports. Earlier uploads have unknown timestamps."""

import sqlalchemy as sa
from alembic import op


revision = "0004_record_recency"
down_revision = "0003_assistant"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("vitaai_documents", sa.Column("uploaded_at", sa.BigInteger()))


def downgrade():
    op.drop_column("vitaai_documents", "uploaded_at")
