"""phase7 invoice editor: taxes, currencies, title/summary/PO, footer, tags,
column settings, % discounts, item names, attachments, business logo/currency

Revision ID: b7e3d1f2a9c4
Revises: 9c2f4a7e1d8b
Create Date: 2026-10-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b7e3d1f2a9c4"
down_revision: Union[str, Sequence[str], None] = "9c2f4a7e1d8b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- businesses -------------------------------------------------------
    op.add_column("businesses", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))

    # --- sales taxes ------------------------------------------------------
    op.create_table(
        "sales_taxes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("abbreviation", sa.String(20), nullable=False),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("tax_number", sa.String(50), nullable=True),
        sa.Column("show_tax_number", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rate", sa.Numeric(7, 4), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_sales_taxes_business_id", "sales_taxes", ["business_id"])

    # --- invoices ---------------------------------------------------------
    op.add_column("invoices", sa.Column("title", sa.String(100), nullable=True))
    op.add_column("invoices", sa.Column("summary", sa.String(255), nullable=True))
    op.add_column("invoices", sa.Column("po_number", sa.String(100), nullable=True))
    op.add_column("invoices", sa.Column("payment_terms", sa.String(20), nullable=True))
    op.add_column("invoices", sa.Column("footer", sa.Text(), nullable=True))
    op.add_column("invoices", sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))
    op.add_column("invoices", sa.Column("exchange_rate", sa.Numeric(18, 6), nullable=False, server_default="1"))
    op.add_column("invoices", sa.Column("discount_type", sa.String(10), nullable=True))
    op.add_column("invoices", sa.Column("discount_value", sa.Numeric(12, 4), nullable=False, server_default="0"))
    op.add_column("invoices", sa.Column("tax_total", sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column(
        "invoices",
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column("invoices", sa.Column("column_settings", postgresql.JSONB(), nullable=True))
    # Existing invoices: keep their fixed-amount discount editable, and title them "Invoice".
    op.execute(
        "UPDATE invoices SET discount_type = 'amount', discount_value = discount_amount WHERE discount_amount > 0"
    )
    op.execute("UPDATE invoices SET title = 'Invoice' WHERE title IS NULL")

    # --- invoice line items ----------------------------------------------
    op.add_column("invoice_line_items", sa.Column("name", sa.String(255), nullable=True))
    op.alter_column("invoice_line_items", "description", type_=sa.Text(), existing_type=sa.String(500))

    op.create_table(
        "invoice_line_item_taxes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "line_item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoice_line_items.id", ondelete="CASCADE"),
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
    op.create_index("ix_invoice_line_item_taxes_line_item_id", "invoice_line_item_taxes", ["line_item_id"])

    # --- invoice attachments ---------------------------------------------
    op.create_table(
        "invoice_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column(
            "invoice_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("invoices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("file_path", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_invoice_attachments_business_id", "invoice_attachments", ["business_id"])
    op.create_index("ix_invoice_attachments_invoice_id", "invoice_attachments", ["invoice_id"])


def downgrade() -> None:
    op.drop_index("ix_invoice_attachments_invoice_id", table_name="invoice_attachments")
    op.drop_index("ix_invoice_attachments_business_id", table_name="invoice_attachments")
    op.drop_table("invoice_attachments")
    op.drop_index("ix_invoice_line_item_taxes_line_item_id", table_name="invoice_line_item_taxes")
    op.drop_table("invoice_line_item_taxes")
    op.alter_column("invoice_line_items", "description", type_=sa.String(500), existing_type=sa.Text())
    op.drop_column("invoice_line_items", "name")
    for col in (
        "column_settings", "tags", "tax_total", "discount_value", "discount_type", "exchange_rate",
        "currency", "footer", "payment_terms", "po_number", "summary", "title",
    ):
        op.drop_column("invoices", col)
    op.drop_index("ix_sales_taxes_business_id", table_name="sales_taxes")
    op.drop_table("sales_taxes")
    op.drop_column("businesses", "currency")
