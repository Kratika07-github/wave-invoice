"""phase18 several timesheet mailboxes per business (the one connected so far
is moved over), and which mailbox each logged email came to

Revision ID: e3a7b4c6d8f2
Revises: d2f6a9b3c5e1
Create Date: 2026-10-30
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e3a7b4c6d8f2"
down_revision: Union[str, Sequence[str], None] = "d2f6a9b3c5e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_mailboxes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("address", sa.String(320), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False, server_default="993"),
        sa.Column("password_enc", sa.Text(), nullable=False),
        sa.Column("folder", sa.String(255), nullable=False, server_default="Timesheets"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("mailbox", sa.String(255), nullable=True),
        sa.Column("uid_validity", sa.BigInteger(), nullable=True),
        sa.Column("last_uid", sa.BigInteger(), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("business_id", "address", name="uq_email_mailboxes_business_address"),
    )
    op.create_index("ix_email_mailboxes_business_id", "email_mailboxes", ["business_id"])
    op.add_column("email_messages", sa.Column("mailbox", sa.String(320), nullable=True))
    # The mailbox connected so far becomes the first one in the list, read from where it stopped.
    op.execute("""
        INSERT INTO email_mailboxes (id, business_id, address, host, port, password_enc, folder, enabled,
                                     mailbox, uid_validity, last_uid, last_checked_at, connected_at, created_at)
        SELECT md5(random()::text || clock_timestamp()::text || business_id::text)::uuid, business_id,
               lower(imap_user), imap_host, COALESCE(imap_port, 993), imap_password_enc,
               COALESCE(imap_folder, 'Timesheets'), true, mailbox, uid_validity, last_uid, last_checked_at,
               COALESCE(connected_at, now()), now()
        FROM email_intakes
        WHERE imap_user IS NOT NULL AND imap_password_enc IS NOT NULL AND imap_host IS NOT NULL
    """)
    op.execute("""
        UPDATE email_intakes SET imap_host = NULL, imap_port = NULL, imap_user = NULL, imap_password_enc = NULL,
                                 imap_folder = NULL, mailbox = NULL, uid_validity = NULL, last_uid = NULL
        WHERE imap_user IS NOT NULL AND imap_password_enc IS NOT NULL AND imap_host IS NOT NULL
    """)


def downgrade() -> None:
    op.drop_column("email_messages", "mailbox")
    op.drop_index("ix_email_mailboxes_business_id", table_name="email_mailboxes")
    op.drop_table("email_mailboxes")
