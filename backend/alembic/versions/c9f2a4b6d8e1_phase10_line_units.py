"""phase10 per-line billing unit: each invoice / estimate line can be billed
per hour, day, week, month or as a fixed amount

Revision ID: c9f2a4b6d8e1
Revises: b8e1f6a2c3d4
Create Date: 2026-10-28
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "c9f2a4b6d8e1"
down_revision: Union[str, Sequence[str], None] = "b8e1f6a2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoice_line_items", sa.Column("unit", sa.String(10), nullable=True))
    op.add_column("estimate_line_items", sa.Column("unit", sa.String(10), nullable=True))


def downgrade() -> None:
    op.drop_column("estimate_line_items", "unit")
    op.drop_column("invoice_line_items", "unit")
