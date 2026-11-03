"""phase16 connect the timesheet mailbox in the app (email + encrypted app
password) instead of the backend .env

Revision ID: c1d4e8f2a7b3
Revises: b9e5f7a3c1d2
Create Date: 2026-10-30
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "c1d4e8f2a7b3"
down_revision: Union[str, Sequence[str], None] = "b9e5f7a3c1d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_intakes", sa.Column("imap_host", sa.String(255), nullable=True))
    op.add_column("email_intakes", sa.Column("imap_port", sa.Integer(), nullable=True))
    op.add_column("email_intakes", sa.Column("imap_user", sa.String(320), nullable=True))
    op.add_column("email_intakes", sa.Column("imap_password_enc", sa.Text(), nullable=True))
    op.add_column("email_intakes", sa.Column("imap_folder", sa.String(255), nullable=True))
    op.add_column("email_intakes", sa.Column("connected_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for col in ("connected_at", "imap_folder", "imap_password_enc", "imap_user", "imap_port", "imap_host"):
        op.drop_column("email_intakes", col)
