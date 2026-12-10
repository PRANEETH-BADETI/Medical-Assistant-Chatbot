"""Multiple isolated patient profiles; preserve all existing account data."""
from alembic import op
import sqlalchemy as sa

revision = '0010_patient_profiles'
down_revision = '0009_browser_sessions'
branch_labels = depends_on = None


def upgrade():
    with op.batch_alter_table('vitaai_patient_profiles') as batch:
        batch.add_column(sa.Column('display_name', sa.String(80), nullable=False, server_default='My health'))
        batch.add_column(sa.Column('created_at', sa.BigInteger(), nullable=False, server_default='0'))
        batch.add_column(sa.Column('archived_at', sa.BigInteger()))
        # The original unnamed unique constraint is named through reflection on SQLite.
        if op.get_bind().dialect.name != 'sqlite':
            batch.drop_constraint('vitaai_patient_profiles_account_id_key', type_='unique')
    if op.get_bind().dialect.name == 'sqlite':
        with op.batch_alter_table('vitaai_patient_profiles', naming_convention={'uq':'uq_%(table_name)s_%(column_0_name)s'}) as batch:
            batch.drop_constraint('uq_vitaai_patient_profiles_account_id', type_='unique')
    for table in ('vitaai_conversations', 'vitaai_patient_artifacts'):
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column('patient_id', sa.Uuid()))
            batch.create_foreign_key('fk_'+table+'_patient', 'vitaai_patient_profiles', ['patient_id'], ['id'], ondelete='CASCADE')
            batch.create_index('ix_'+table+'_patient_id', ['patient_id'])
        op.execute(sa.text(f'UPDATE {table} SET patient_id = (SELECT id FROM vitaai_patient_profiles p WHERE p.account_id = {table}.account_id)'))


def downgrade():
    # Downgrade is safe only after extra profiles have been removed.
    for table in ('vitaai_conversations', 'vitaai_patient_artifacts'):
        with op.batch_alter_table(table) as batch:
            batch.drop_index('ix_'+table+'_patient_id')
            batch.drop_constraint('fk_'+table+'_patient', type_='foreignkey')
            batch.drop_column('patient_id')
    with op.batch_alter_table('vitaai_patient_profiles') as batch:
        batch.drop_column('archived_at')
        batch.drop_column('created_at')
        batch.drop_column('display_name')
        batch.create_unique_constraint('vitaai_patient_profiles_account_id_key', ['account_id'])
