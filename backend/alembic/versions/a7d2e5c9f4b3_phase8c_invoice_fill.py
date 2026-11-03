"""phase8c fill invoice from documents: per-invoice "Review it once" fields and
what was filled from which documents

Revision ID: a7d2e5c9f4b3
Revises: f3c6a9d1b2e8
Create Date: 2026-10-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a7d2e5c9f4b3"
down_revision: Union[str, Sequence[str], None] = "f3c6a9d1b2e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("review_fields", postgresql.JSONB(), nullable=True))
    op.add_column("invoices", sa.Column("fill_source", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "fill_source")
    op.drop_column("invoices", "review_fields")
