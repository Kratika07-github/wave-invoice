"""email invoices from a connected mailbox: a record of each send, and which mailbox sends

Revision ID: c9f2a6e4b8d3
Revises: b4e8c1d6f2a9
Create Date: 2026-11-10
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c9f2a6e4b8d3"
down_revision: Union[str, Sequence[str], None] = "b4e8c1d6f2a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invoice_emails",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("invoice_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("invoices.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("from_address", sa.String(320), nullable=False),
        sa.Column("to", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("cc", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("sent_by", sa.String(320), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_invoice_emails_business_id", "invoice_emails", ["business_id"])
    op.create_index("ix_invoice_emails_invoice_id", "invoice_emails", ["invoice_id"])
    # the mailbox invoices were last sent from (an email_mailboxes id, or "env"): picked again next time
    op.add_column("businesses", sa.Column("invoice_email_from", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("businesses", "invoice_email_from")
    op.drop_index("ix_invoice_emails_invoice_id", table_name="invoice_emails")
    op.drop_index("ix_invoice_emails_business_id", table_name="invoice_emails")
    op.drop_table("invoice_emails")
