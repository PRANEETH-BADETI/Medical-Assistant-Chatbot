"""Revocable persistent browser sessions, separate from short-lived API tokens."""
from alembic import op
import sqlalchemy as sa

revision = '0009_browser_sessions'
down_revision = '0008_ai_budget'
branch_labels = depends_on = None


def upgrade():
    op.create_table('vitaai_browser_sessions',
        sa.Column('digest', sa.String(64), primary_key=True),
        sa.Column('account_id', sa.Uuid(), sa.ForeignKey('vitaai_accounts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.BigInteger(), nullable=False))
    op.create_index('ix_vitaai_browser_sessions_account_id', 'vitaai_browser_sessions', ['account_id'])


def downgrade():
    op.drop_table('vitaai_browser_sessions')
