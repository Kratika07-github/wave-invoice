"""phase15 timesheets by email: the switch and allowed senders, a log of
the emails read, and where a document came from

Revision ID: b9e5f7a3c1d2
Revises: a8d4e6f1c2b9
Create Date: 2026-10-30
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b9e5f7a3c1d2"
down_revision: Union[str, Sequence[str], None] = "a8d4e6f1c2b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customer_documents", sa.Column("source_detail", postgresql.JSONB(), nullable=True))
    op.create_table(
        "email_intakes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("allowed_senders", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("include_documents", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("mailbox", sa.String(255), nullable=True),
        sa.Column("uid_validity", sa.BigInteger(), nullable=True),
        sa.Column("last_uid", sa.BigInteger(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
    )
    op.create_table(
        "email_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("message_id", sa.String(500), nullable=False),
        sa.Column("sender", sa.String(320), nullable=True),
        sa.Column("subject", sa.String(500), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("files", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("business_id", "message_id", name="uq_email_messages_business_message"),
    )
    op.create_index("ix_email_messages_business_id", "email_messages", ["business_id"])


def downgrade() -> None:
    op.drop_index("ix_email_messages_business_id", table_name="email_messages")
    op.drop_table("email_messages")
    op.drop_table("email_intakes")
    op.drop_column("customer_documents", "source_detail")
