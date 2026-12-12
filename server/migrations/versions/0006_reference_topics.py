"""Add source-linked public references for commonly asked lab topics."""

from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

from server.foundation.assistant_models import EMBEDDING_TYPE
from server.foundation.embeddings import vector_literal


revision = "0006_reference_topics"
down_revision = "0005_ai_evidence"
branch_labels = None
depends_on = None


REFERENCES = (
    ("crp", "C-reactive protein (CRP) test", "c-reactive-protein-crp-test",
     "A CRP blood test measures a protein the liver releases in response to inflammation. "
     "The value alone does not identify the cause or location of inflammation."),
    ("a1c", "Hemoglobin A1C test", "hemoglobin-a1c-hba1c-test",
     "A hemoglobin A1C blood test reflects average blood sugar over roughly the past two to three months. "
     "Some conditions that affect red blood cells can affect how the result is interpreted."),
    ("liver", "Liver function tests", "liver-function-tests",
     "A liver panel includes measurements such as liver enzymes, bilirubin and proteins. "
     "A result outside its range needs to be considered with the rest of the panel and relevant history."),
    ("tsh", "Thyroid-stimulating hormone test", "thyroid-stimulating-hormone-tsh-test",
     "A TSH blood test measures a hormone from the pituitary that helps regulate the thyroid. "
     "Other thyroid measurements can help put a TSH result in context."),
)
table = sa.table(
    "vitaai_knowledge_passages", sa.column("id", sa.Uuid()), sa.column("slug", sa.String()),
    sa.column("title", sa.String()), sa.column("publisher", sa.String()), sa.column("url", sa.String()),
    sa.column("version", sa.String()), sa.column("license", sa.String()), sa.column("active", sa.Boolean()),
    sa.column("text", sa.Text()), sa.column("embedding", EMBEDDING_TYPE),
)


def upgrade():
    rows = []
    for slug, title, path, text in REFERENCES:
        url = f"https://medlineplus.gov/lab-tests/{path}/"
        rows.append({
            "id": uuid5(NAMESPACE_URL, url), "slug": slug, "title": title, "url": url,
            "publisher": "MedlinePlus (NLM)", "version": "2026-12-06",
            "license": "Original summary of NLM public-domain medical test content",
            "active": True, "text": text, "embedding": vector_literal(text),
        })
    op.bulk_insert(table, rows)


def downgrade():
    op.execute(table.delete().where(table.c.slug.in_([slug for slug, *_ in REFERENCES])))
