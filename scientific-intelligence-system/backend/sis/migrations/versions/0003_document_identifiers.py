"""document_identifiers: every identifier of a document (DOI, PMID, PMCID)

Lets a work be recognised through any of its identifiers, so the same paper retrieved
from Crossref (DOI) and from PubMed (PMID) is stored once. Existing documents are
backfilled from ``documents.identifier_key``, which stays as the primary identity.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_identifiers",
        sa.Column("key", sa.String(400), primary_key=True),
        sa.Column(
            "document_id",
            sa.String(32),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_document_identifiers_document_id", "document_identifiers", ["document_id"]
    )
    op.execute(
        "INSERT INTO document_identifiers (key, document_id) "
        "SELECT identifier_key, id FROM documents"
    )
    # Secondary identifiers of rows saved before this migration (none are expected:
    # until now every stored record came from Crossref and carried a DOI only).
    op.execute(
        "INSERT INTO document_identifiers (key, document_id) "
        "SELECT 'pmid:' || pmid, id FROM documents WHERE pmid IS NOT NULL "
        "ON CONFLICT (key) DO NOTHING"
    )
    op.execute(
        "INSERT INTO document_identifiers (key, document_id) "
        "SELECT 'pmcid:' || upper(pmcid), id FROM documents WHERE pmcid IS NOT NULL "
        "ON CONFLICT (key) DO NOTHING"
    )


def downgrade() -> None:
    op.drop_index("ix_document_identifiers_document_id", table_name="document_identifiers")
    op.drop_table("document_identifiers")
