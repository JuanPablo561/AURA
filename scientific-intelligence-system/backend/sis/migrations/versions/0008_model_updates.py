"""Store candidate model updates and the version history of each dataset's model data.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_updates",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("dataset_id", sa.String(32), sa.ForeignKey("datasets.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
    )
    op.create_index("ix_model_updates_project_id", "model_updates", ["project_id"])
    op.create_index("ix_model_updates_dataset_id", "model_updates", ["dataset_id"])
    # At most one undecided candidate per dataset, enforced by the database.
    op.create_index(
        "model_updates_one_candidate_per_dataset", "model_updates", ["dataset_id"],
        unique=True, postgresql_where=sa.text("status = 'candidate'"),
    )

    op.create_table(
        "model_activations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("dataset_id", sa.String(32), sa.ForeignKey("datasets.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
    )
    op.create_index("ix_model_activations_project_id", "model_activations", ["project_id"])
    op.create_index("ix_model_activations_dataset_id", "model_activations", ["dataset_id"])


def downgrade() -> None:
    op.drop_table("model_activations")
    op.drop_table("model_updates")
