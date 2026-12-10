"""Keep model-tagged vectors with provider-specific dimensions during reindexing."""
from alembic import op

revision = '0011_google_embeddings'
down_revision = '0010_patient_profiles'
branch_labels = depends_on = None


def upgrade():
    if op.get_bind().dialect.name == 'postgresql':
        for table in ('vitaai_document_chunks','vitaai_knowledge_passages'):
            op.execute(f'ALTER TABLE {table} ALTER COLUMN semantic_embedding TYPE vector USING semantic_embedding::vector')


def downgrade():
    if op.get_bind().dialect.name == 'postgresql':
        for table in ('vitaai_document_chunks','vitaai_knowledge_passages'):
            op.execute(f'UPDATE {table} SET semantic_embedding=NULL, semantic_model=NULL WHERE vector_dims(semantic_embedding) != 384')
            op.execute(f'ALTER TABLE {table} ALTER COLUMN semantic_embedding TYPE vector(384) USING semantic_embedding::vector(384)')
