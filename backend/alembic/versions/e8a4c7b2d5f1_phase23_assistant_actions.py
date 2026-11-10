"""phase23 assistant: actions from chat (approve, reject, record payment,
restore, check mail) are previewed, confirmed and recorded here

Revision ID: e8a4c7b2d5f1
Revises: d2f7b3a9c1e4
Create Date: 2026-11-05
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e8a4c7b2d5f1"
down_revision: Union[str, Sequence[str], None] = "d2f7b3a9c1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "assistant_action_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("params", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("question", sa.String(500), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("result", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_by", sa.String(255), nullable=True),
    )
    op.create_index("ix_assistant_action_log_business_id", "assistant_action_log", ["business_id"])
    op.create_index("ix_assistant_action_log_created_at", "assistant_action_log", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_assistant_action_log_created_at", table_name="assistant_action_log")
    op.drop_index("ix_assistant_action_log_business_id", table_name="assistant_action_log")
    op.drop_table("assistant_action_log")
