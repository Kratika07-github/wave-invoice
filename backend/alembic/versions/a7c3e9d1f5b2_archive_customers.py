"""archive customers: a customer with invoices is archived (hidden from lists) instead of deleted

Revision ID: a7c3e9d1f5b2
Revises: e2a8c4f6b1d9
Create Date: 2026-11-11
"""
import sqlalchemy as sa
from alembic import op

revision = "a7c3e9d1f5b2"
down_revision = "e2a8c4f6b1d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customers", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("customers", "archived_at")
