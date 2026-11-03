"""phase17 how often each business's timesheet mailbox is checked

Revision ID: d2f6a9b3c5e1
Revises: c1d4e8f2a7b3
Create Date: 2026-10-30
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d2f6a9b3c5e1"
down_revision: Union[str, Sequence[str], None] = "c1d4e8f2a7b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_intakes", sa.Column("poll_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("email_intakes", "poll_minutes")
