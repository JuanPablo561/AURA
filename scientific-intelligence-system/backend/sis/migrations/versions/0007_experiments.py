"""Store datasets, frozen predictions and observed results per project.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datasets",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("data", JSONB(), nullable=False),
        sa.UniqueConstraint(
            "project_id", "content_sha256", name="datasets_project_id_content_sha256_key"
        ),
    )
    op.create_index("ix_datasets_project_id", "datasets", ["project_id"])

    op.create_table(
        "predictions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        # No ON DELETE action: a dataset that predictions were made from stays.
        sa.Column("dataset_id", sa.String(32), sa.ForeignKey("datasets.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
        sa.Column("evaluation", JSONB(), nullable=False),
    )
    op.create_index("ix_predictions_project_id", "predictions", ["project_id"])
    op.create_index("ix_predictions_dataset_id", "predictions", ["dataset_id"])

    op.create_table(
        "experimental_results",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "prediction_id", sa.String(32),
            sa.ForeignKey("predictions.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_experimental_results_project_id", "experimental_results", ["project_id"]
    )
    op.create_index(
        "ix_experimental_results_prediction_id", "experimental_results", ["prediction_id"]
    )


def downgrade() -> None:
    op.drop_table("experimental_results")
    op.drop_table("predictions")
    op.drop_table("datasets")