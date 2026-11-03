"""phase21 restored invoices: remember when an invoice came back from the
Archive (for the "Restored" tab)

Revision ID: b7d3f0a2c8e5
Revises: a6c2e9f1d4b7
Create Date: 2026-11-03
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b7d3f0a2c8e5"
down_revision: Union[str, Sequence[str], None] = "a6c2e9f1d4b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("restored_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "restored_at")
