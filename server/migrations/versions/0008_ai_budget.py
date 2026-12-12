"""Durable authorized test budget shared by API and workers."""
from alembic import op
import sqlalchemy as sa
revision='0008_ai_budget'
down_revision='0007_patient_artifacts'
branch_labels=depends_on=None
def upgrade():
    op.create_table('vitaai_ai_budgets',sa.Column('id',sa.String(100),primary_key=True),
        sa.Column('limit_micro',sa.BigInteger(),nullable=False),
        sa.Column('reserved_micro',sa.BigInteger(),nullable=False),
        sa.Column('calls',sa.Integer(),nullable=False))
def downgrade():
    op.drop_table('vitaai_ai_budgets')
