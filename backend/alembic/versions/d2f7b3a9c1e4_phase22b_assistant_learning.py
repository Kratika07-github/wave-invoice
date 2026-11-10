"""phase22b assistant: remember each question's wording and the "Did you mean"
button picked after it, so the assistant can learn by itself

Revision ID: d2f7b3a9c1e4
Revises: c4e8a1f6b9d2
Create Date: 2026-11-04
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d2f7b3a9c1e4"
down_revision: Union[str, Sequence[str], None] = "c4e8a1f6b9d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("assistant_question_log", sa.Column("norm_text", sa.String(500), nullable=True))
    op.add_column("assistant_question_log", sa.Column("chosen_intent", sa.String(80), nullable=True))
    op.create_index("ix_assistant_question_log_norm_text", "assistant_question_log", ["business_id", "norm_text"])


def downgrade() -> None:
    op.drop_index("ix_assistant_question_log_norm_text", table_name="assistant_question_log")
    op.drop_column("assistant_question_log", "chosen_intent")
    op.drop_column("assistant_question_log", "norm_text")
