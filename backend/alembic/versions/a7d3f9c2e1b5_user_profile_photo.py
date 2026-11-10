"""user profile photo (account button in the top bar)

Revision ID: a7d3f9c2e1b5
Revises: e8a4c7b2d5f1
Create Date: 2026-11-05
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a7d3f9c2e1b5"
down_revision: Union[str, Sequence[str], None] = "e8a4c7b2d5f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("photo", sa.LargeBinary(), nullable=True))
    op.add_column("users", sa.Column("photo_type", sa.String(40), nullable=True))
    op.add_column("users", sa.Column("photo_updated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "photo_updated_at")
    op.drop_column("users", "photo_type")
    op.drop_column("users", "photo")
