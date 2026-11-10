"""payment reminders emailed by themselves: settings, pause per invoice, skipped reminders

Revision ID: d5b1e7c3a9f4
Revises: c9f2a6e4b8d3
Create Date: 2026-11-10
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d5b1e7c3a9f4"
down_revision: Union[str, Sequence[str], None] = "c9f2a6e4b8d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("businesses", sa.Column("reminders_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("businesses", sa.Column("reminders_from", sa.String(64), nullable=True))
    op.add_column("businesses", sa.Column("reminders_cc", sa.String(500), nullable=True))
    op.add_column("businesses", sa.Column("reminders_started_on", sa.Date(), nullable=True))
    op.add_column("businesses", sa.Column("reminders_last_run", sa.Date(), nullable=True))
    op.add_column("invoices", sa.Column("reminders_paused", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("reminder_logs", sa.Column("status", sa.String(20), nullable=False, server_default="sent"))


def downgrade() -> None:
    op.drop_column("reminder_logs", "status")
    op.drop_column("invoices", "reminders_paused")
    for c in ("reminders_last_run", "reminders_started_on", "reminders_cc", "reminders_from", "reminders_enabled"):
        op.drop_column("businesses", c)
