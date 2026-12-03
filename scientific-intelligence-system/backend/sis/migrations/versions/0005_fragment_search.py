"""full-text search over document fragments (generated tsvector + GIN index)

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Generated column: PostgreSQL keeps it in step with ``excerpt``; existing rows are
    # filled in by this statement, so already ingested documents become searchable.
    op.add_column(
        "document_fragments",
        sa.Column(
            "excerpt_tsv",
            TSVECTOR,
            sa.Computed("to_tsvector('english'::regconfig, excerpt)", persisted=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_document_fragments_excerpt_tsv", "document_fragments", ["excerpt_tsv"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_document_fragments_excerpt_tsv", table_name="document_fragments")
    op.drop_column("document_fragments", "excerpt_tsv")
