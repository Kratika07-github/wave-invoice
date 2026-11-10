"""notification bell: read / unread, links, no duplicates, more kinds; daily checks

Revision ID: b4e8c1d6f2a9
Revises: a7d3f9c2e1b5
Create Date: 2026-11-10
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b4e8c1d6f2a9"
down_revision: Union[str, Sequence[str], None] = "a7d3f9c2e1b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_KINDS = ("INVOICE_VIEWED", "INVOICE_PAID", "INVOICE_PARTIALLY_PAID", "INVOICE_OVERDUE", "REMINDER_SENT")


def upgrade() -> None:
    # the kind becomes plain text, so new kinds need no database change
    op.alter_column("notifications", "event", type_=sa.String(40), postgresql_using="event::text",
                    existing_nullable=False)
    op.execute("DROP TYPE IF EXISTS notification_event")
    op.add_column("notifications", sa.Column("link", sa.String(300), nullable=True))
    op.add_column("notifications", sa.Column("key", sa.String(200), nullable=True))
    op.add_column("notifications", sa.Column("read_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ux_notifications_business_key", "notifications", ["business_id", "key"], unique=True,
                    postgresql_where=sa.text("key IS NOT NULL"))
    op.create_index("ix_notifications_business_created", "notifications", ["business_id", "created_at"])
    # what was there before counts as read: the bell starts at 0
    op.execute("UPDATE notifications SET read_at = created_at WHERE read_at IS NULL")
    op.add_column("businesses", sa.Column("notifications_checked_on", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("businesses", "notifications_checked_on")
    op.drop_index("ix_notifications_business_created", table_name="notifications")
    op.drop_index("ux_notifications_business_key", table_name="notifications")
    op.drop_column("notifications", "read_at")
    op.drop_column("notifications", "key")
    op.drop_column("notifications", "link")
    op.execute(f"DELETE FROM notifications WHERE event NOT IN {OLD_KINDS!r}")
    kinds = ", ".join(f"'{k}'" for k in OLD_KINDS)
    op.execute(f"CREATE TYPE notification_event AS ENUM ({kinds})")
    op.alter_column("notifications", "event", type_=sa.Enum(*OLD_KINDS, name="notification_event"),
                    postgresql_using="event::notification_event", existing_nullable=False)
