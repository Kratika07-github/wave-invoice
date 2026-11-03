"""phase19 reading a whole inbox: where each logged email is in its mailbox,
so a file not taken can be fetched again ("Take this file")

Revision ID: f4b8c1d9e2a3
Revises: e3a7b4c6d8f2
Create Date: 2026-11-02
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "f4b8c1d9e2a3"
down_revision: Union[str, Sequence[str], None] = "e3a7b4c6d8f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("email_messages", sa.Column("source_mailbox", sa.String(64), nullable=True))
    op.add_column("email_messages", sa.Column("uid", sa.BigInteger(), nullable=True))
    op.add_column("email_messages", sa.Column("uid_validity", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("email_messages", "uid_validity")
    op.drop_column("email_messages", "uid")
    op.drop_column("email_messages", "source_mailbox")
