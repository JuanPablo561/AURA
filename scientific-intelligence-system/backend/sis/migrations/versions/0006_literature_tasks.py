"""Store background literature collection status and results.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "literature_tasks",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "project_id", sa.String(32),
            sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("worker_id", sa.BigInteger(), nullable=False),
        sa.Column("snapshot", JSONB(), nullable=False),
    )
    op.create_index("ix_literature_tasks_project_id", "literature_tasks", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_literature_tasks_project_id", table_name="literature_tasks")
    op.drop_table("literature_tasks")
