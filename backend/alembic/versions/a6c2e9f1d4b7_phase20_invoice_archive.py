"""phase20 invoice archive: a deleted invoice moves to the Archive
(restorable) instead of being removed at once

Revision ID: a6c2e9f1d4b7
Revises: f4b8c1d9e2a3
Create Date: 2026-11-02
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a6c2e9f1d4b7"
down_revision: Union[str, Sequence[str], None] = "f4b8c1d9e2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "deleted_at")
