"""Read-only sample profile access and browser-isolated demo conversations."""
from alembic import op
import sqlalchemy as sa

revision = '0013_demo_sessions'
down_revision = '0012_profile_provenance'
branch_labels = depends_on = None


def upgrade():
    with op.batch_alter_table('vitaai_browser_sessions') as batch:
        batch.add_column(sa.Column('demo_profile_id', sa.Uuid()))
        batch.create_foreign_key('fk_browser_demo_profile', 'vitaai_patient_profiles',
                                 ['demo_profile_id'], ['id'], ondelete='CASCADE')
    with op.batch_alter_table('vitaai_conversations') as batch:
        batch.add_column(sa.Column('demo_session_digest', sa.String(64)))
        batch.create_foreign_key('fk_conversation_demo_session', 'vitaai_browser_sessions',
                                 ['demo_session_digest'], ['digest'], ondelete='CASCADE')
        batch.create_index('ix_vitaai_conversations_demo_session_digest', ['demo_session_digest'])


def downgrade():
    with op.batch_alter_table('vitaai_conversations') as batch:
        batch.drop_index('ix_vitaai_conversations_demo_session_digest')
        batch.drop_constraint('fk_conversation_demo_session', type_='foreignkey')
        batch.drop_column('demo_session_digest')
    with op.batch_alter_table('vitaai_browser_sessions') as batch:
        batch.drop_constraint('fk_browser_demo_profile', type_='foreignkey')
        batch.drop_column('demo_profile_id')
