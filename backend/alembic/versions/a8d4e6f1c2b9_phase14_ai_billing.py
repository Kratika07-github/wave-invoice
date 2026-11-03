"""phase14 AI billing: the switch that turns timesheets into invoices
awaiting approval, and a log of each run

Revision ID: a8d4e6f1c2b9
Revises: f5c3d8e2b4a6
Create Date: 2026-10-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a8d4e6f1c2b9"
down_revision: Union[str, Sequence[str], None] = "f5c3d8e2b4a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("ai_billing_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "ai_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("created", postgresql.JSONB(), nullable=True),
        sa.Column("attention", postgresql.JSONB(), nullable=True),
        sa.Column("skipped", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ai_runs_business_id", "ai_runs", ["business_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_runs_business_id", table_name="ai_runs")
    op.drop_table("ai_runs")
    op.drop_column("businesses", "ai_billing_enabled")
