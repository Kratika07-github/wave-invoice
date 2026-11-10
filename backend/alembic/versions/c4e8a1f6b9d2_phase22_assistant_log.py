"""phase22 assistant: question log + taught examples (chatbot Phase 2)

Revision ID: c4e8a1f6b9d2
Revises: b7d3f0a2c8e5
Create Date: 2026-11-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4e8a1f6b9d2"
down_revision: Union[str, Sequence[str], None] = "b7d3f0a2c8e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "assistant_question_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("question", sa.String(500), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("intent", sa.String(60), nullable=True),
        sa.Column("l1_intent", sa.String(60), nullable=True),
        sa.Column("l2_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("l2_intent", sa.String(80), nullable=True),
        sa.Column("l2_error", sa.String(200), nullable=True),
        sa.Column("l2_tokens", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("taught_intent", sa.String(80), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_assistant_question_log_business_id", "assistant_question_log", ["business_id"])
    op.create_index("ix_assistant_question_log_asked_at", "assistant_question_log", ["asked_at"])
    op.create_table(
        "assistant_examples",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("text", sa.String(500), nullable=False),
        sa.Column("intent", sa.String(80), nullable=False),
        sa.Column("question_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("assistant_question_log.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_assistant_examples_business_id", "assistant_examples", ["business_id"])


def downgrade() -> None:
    op.drop_index("ix_assistant_examples_business_id", table_name="assistant_examples")
    op.drop_table("assistant_examples")
    op.drop_index("ix_assistant_question_log_asked_at", table_name="assistant_question_log")
    op.drop_index("ix_assistant_question_log_business_id", table_name="assistant_question_log")
    op.drop_table("assistant_question_log")
