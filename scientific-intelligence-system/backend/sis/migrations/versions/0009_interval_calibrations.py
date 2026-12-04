"""Store the history of approved interval factors per dataset.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "interval_calibrations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("dataset_id", sa.String(32), sa.ForeignKey("datasets.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
    )
    op.create_index(
        "ix_interval_calibrations_project_id", "interval_calibrations", ["project_id"]
    )
    op.create_index(
        "ix_interval_calibrations_dataset_id", "interval_calibrations", ["dataset_id"]
    )


def downgrade() -> None:
    op.drop_table("interval_calibrations")
