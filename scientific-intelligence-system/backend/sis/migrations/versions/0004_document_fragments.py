"""document_fragments: full-text passages of ingested open-access documents

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_fragments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "document_id",
            sa.String(32),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("schema_version", sa.String(8), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("identifier", sa.String(400), nullable=False),
        sa.Column("excerpt", sa.Text, nullable=False),
        sa.Column("location", sa.Text, nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("relevance_score", sa.Float, nullable=True),
        sa.Column("quality_notes", JSONB, nullable=False),
        sa.Column("provenance", JSONB, nullable=False),
        sa.UniqueConstraint(
            "document_id", "position", name="document_fragments_document_id_position_key"
        ),
    )


def downgrade() -> None:
    op.drop_table("document_fragments")
