"""void invoices: a sent invoice is voided (with a reason) instead of deleted; it stays in the Archive for the records

Revision ID: e2a8c4f6b1d9
Revises: d5b1e7c3a9f4
Create Date: 2026-11-11
"""
import sqlalchemy as sa
from alembic import op

revision = "e2a8c4f6b1d9"
down_revision = "d5b1e7c3a9f4"
branch_labels = None
depends_on = None


# (the status column stores the enum NAMES: 'DRAFT', 'CANCELLED', ...)


def upgrade() -> None:
    # a new value can't be used in the same transaction it's added in
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE invoice_status ADD VALUE IF NOT EXISTS 'VOID'")
    op.add_column("invoices", sa.Column("void_reason", sa.String(40), nullable=True))
    op.add_column("invoices", sa.Column("void_note", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("invoices", sa.Column("voided_by", sa.String(255), nullable=True))
    # Cancelled invoices become void and move to the Archive.
    op.execute("""UPDATE invoices SET status = 'VOID', void_reason = 'cancelled_before',
                  voided_at = COALESCE(updated_at, now()), deleted_at = COALESCE(deleted_at, now()), restored_at = NULL
                  WHERE status = 'CANCELLED'""")
    # Sent invoices that were deleted (in the Archive) become void: they were issued, so they're kept.
    op.execute("""UPDATE invoices SET status = 'VOID', void_reason = 'deleted_before', voided_at = deleted_at
                  WHERE deleted_at IS NOT NULL AND status NOT IN ('DRAFT', 'VOID')""")


def downgrade() -> None:
    op.execute("UPDATE invoices SET status = 'CANCELLED' WHERE status = 'VOID'")
    op.drop_column("invoices", "voided_by")
    op.drop_column("invoices", "voided_at")
    op.drop_column("invoices", "void_note")
    op.drop_column("invoices", "void_reason")
