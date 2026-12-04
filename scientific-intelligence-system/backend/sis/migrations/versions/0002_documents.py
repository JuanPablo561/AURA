"""documents and project_documents (project libraries)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("identifier_key", sa.String(400), nullable=False),
        sa.Column("schema_version", sa.String(8), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("authors", JSONB, nullable=False),
        sa.Column("year", sa.Integer, nullable=True),
        sa.Column("journal", sa.Text, nullable=True),
        sa.Column("doi", sa.String(300), nullable=True),
        sa.Column("pmid", sa.String(32), nullable=True),
        sa.Column("pmcid", sa.String(32), nullable=True),
        sa.Column("source_connector", sa.String(64), nullable=False),
        sa.Column("publication_type", sa.String(32), nullable=False),
        sa.Column("abstract", sa.Text, nullable=True),
        sa.Column("license", sa.Text, nullable=True),
        sa.Column("provenance", JSONB, nullable=False),
        sa.UniqueConstraint("identifier_key", name="documents_identifier_key_key"),
    )
    op.create_table(
        "project_documents",
        sa.Column(
            "project_id",
            sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "document_id",
            sa.String(32),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("added_by", sa.String(200), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_project_documents_document_id", "project_documents", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_project_documents_document_id", table_name="project_documents")
    op.drop_table("project_documents")
    op.drop_table("documents")
