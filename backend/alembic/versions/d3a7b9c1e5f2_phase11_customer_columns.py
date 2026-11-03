"""phase11 remember invoice column headings per customer

Revision ID: d3a7b9c1e5f2
Revises: c9f2a4b6d8e1
Create Date: 2026-10-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "d3a7b9c1e5f2"
down_revision: Union[str, Sequence[str], None] = "c9f2a4b6d8e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("invoice_columns", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("customers", "invoice_columns")
