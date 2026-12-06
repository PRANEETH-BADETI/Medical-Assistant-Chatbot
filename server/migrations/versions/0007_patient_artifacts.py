"""Source-versioned patient insights, proposed followups and briefs."""
from alembic import op
import sqlalchemy as sa

revision = '0007_patient_artifacts'
down_revision = '0006_reference_topics'
branch_labels = depends_on = None

def upgrade():
    op.create_table('vitaai_patient_artifacts',
        sa.Column('id',sa.Uuid(),primary_key=True),
        sa.Column('account_id',sa.Uuid(),sa.ForeignKey('vitaai_accounts.id',ondelete='CASCADE'),nullable=False),
        sa.Column('kind',sa.String(20),nullable=False),
        sa.Column('status',sa.String(20),nullable=False),
        sa.Column('payload',sa.JSON(),nullable=False),
        sa.Column('source_digest',sa.String(64)),
        sa.Column('created_at',sa.BigInteger(),nullable=False))
    op.create_index('ix_vitaai_patient_artifacts_account_id','vitaai_patient_artifacts',['account_id'])

def downgrade():
    op.drop_table('vitaai_patient_artifacts')
