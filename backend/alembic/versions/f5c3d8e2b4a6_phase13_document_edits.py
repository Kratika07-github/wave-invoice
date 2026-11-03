"""phase13 billing details: the user's corrections to what the AI read from a
document (kept when the document is read again)

Revision ID: f5c3d8e2b4a6
Revises: e4b2c7d9a1f3
Create Date: 2026-10-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "f5c3d8e2b4a6"
down_revision: Union[str, Sequence[str], None] = "e4b2c7d9a1f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customer_documents", sa.Column("user_edits", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_documents", "user_edits")
