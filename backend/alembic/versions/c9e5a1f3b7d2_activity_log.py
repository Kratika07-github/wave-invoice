"""activity log: everything done in a business (Notifications -> All Activity)

Revision ID: c9e5a1f3b7d2
Revises: a7c3e9d1f5b2
Create Date: 2026-11-13
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "c9e5a1f3b7d2"
down_revision = "a7c3e9d1f5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_log",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(20), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("area", sa.String(20), nullable=False),
        sa.Column("entity", sa.String(30), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("label", sa.String(255), nullable=True),
        sa.Column("link", sa.String(300), nullable=True),
        sa.Column("changes", postgresql.JSONB(), nullable=True),
    )
    op.create_index("ix_activity_log_business_at", "activity_log", ["business_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_activity_log_business_at", table_name="activity_log")
    op.drop_table("activity_log")
