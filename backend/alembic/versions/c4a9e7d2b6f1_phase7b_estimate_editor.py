"""phase7b estimate editor: same fields as invoices (title, summary, customer
ref, validity terms, footer, currency, % discounts, taxes, tags, columns,
item names) plus estimate attachments

Revision ID: c4a9e7d2b6f1
Revises: b7e3d1f2a9c4
Create Date: 2026-10-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c4a9e7d2b6f1"
down_revision: Union[str, Sequence[str], None] = "b7e3d1f2a9c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("estimates", sa.Column("title", sa.String(100), nullable=True))
    op.add_column("estimates", sa.Column("summary", sa.String(255), nullable=True))
    op.add_column("estimates", sa.Column("customer_ref", sa.String(100), nullable=True))
    op.add_column("estimates", sa.Column("validity_terms", sa.String(20), nullable=True))
    op.add_column("estimates", sa.Column("footer", sa.Text(), nullable=True))
    op.add_column("estimates", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))
    op.add_column("estimates", sa.Column("exchange_rate", sa.Numeric(18, 6), nullable=False, server_default="1"))
    op.add_column("estimates", sa.Column("discount_type", sa.String(10), nullable=True))
    op.add_column("estimates", sa.Column("discount_value", sa.Numeric(12, 4), nullable=False, server_default="0"))
    op.add_column("estimates", sa.Column("tax_total", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column(
        "estimates",
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column("estimates", sa.Column("column_settings", postgresql.JSONB(), nullable=True))
    op.execute(
        "UPDATE estimates SET discount_type = 'amount', discount_value = discount_amount WHERE discount_amount > 0"
    )
    op.execute("UPDATE estimates SET title = 'Estimate' WHERE title IS NULL")
    # Estimates take the business's home currency (invoices did the same in phase 7).
    op.execute("UPDATE estimates e SET currency = b.currency FROM businesses b WHERE b.id = e.business_id")

    op.add_column("estimate_line_items", sa.Column("name", sa.String(255), nullable=True))
    op.alter_column("estimate_line_items", "description", type_=sa.Text(), existing_type=sa.String(500))

    op.create_table(
        "estimate_line_item_taxes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "line_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("estimate_line_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "sales_tax_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sales_taxes.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("abbreviation", sa.String(20), nullable=False),
        sa.Column("tax_number", sa.String(50), nullable=True),
        sa.Column("rate", sa.Numeric(7, 4), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
    )
    op.create_index("ix_estimate_line_item_taxes_line_item_id", "estimate_line_item_taxes", ["line_item_id"])

    op.create_table(
        "estimate_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column(
            "estimate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("estimates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("file_path", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_estimate_attachments_business_id", "estimate_attachments", ["business_id"])
    op.create_index("ix_estimate_attachments_estimate_id", "estimate_attachments", ["estimate_id"])


def downgrade() -> None:
    op.drop_index("ix_estimate_attachments_estimate_id", table_name="estimate_attachments")
    op.drop_index("ix_estimate_attachments_business_id", table_name="estimate_attachments")
    op.drop_table("estimate_attachments")
    op.drop_index("ix_estimate_line_item_taxes_line_item_id", table_name="estimate_line_item_taxes")
    op.drop_table("estimate_line_item_taxes")
    op.alter_column("estimate_line_items", "description", type_=sa.String(500), existing_type=sa.Text())
    op.drop_column("estimate_line_items", "name")
    for col in (
        "column_settings", "tags", "tax_total", "discount_value", "discount_type", "exchange_rate",
        "currency", "footer", "validity_terms", "customer_ref", "summary", "title",
    ):
        op.drop_column("estimates", col)
