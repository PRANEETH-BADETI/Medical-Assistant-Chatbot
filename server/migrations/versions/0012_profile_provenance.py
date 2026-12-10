"""Keep imported demo provenance independent of an editable profile name."""
from alembic import op
import sqlalchemy as sa

revision = '0012_profile_provenance'
down_revision = '0011_google_embeddings'
branch_labels = depends_on = None


def upgrade():
    op.add_column('vitaai_patient_profiles',sa.Column('data_source',sa.String(80)))


def downgrade():
    op.drop_column('vitaai_patient_profiles','data_source')
