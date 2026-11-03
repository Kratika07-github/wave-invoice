"""phase8 customer documents: MSA / SOW / PO / timesheet uploads per customer,
with the text read from each file (AI extraction fields come in phase 8b)

Revision ID: e5b8c2d4f7a1
Revises: c4a9e7d2b6f1
Create Date: 2026-10-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e5b8c2d4f7a1"
down_revision: Union[str, Sequence[str], None] = "c4a9e7d2b6f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "customer_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("businesses.id"), nullable=False),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("doc_type", sa.String(20), nullable=False, server_default="other"),
        sa.Column("status", sa.String(20), nullable=False, server_default="processing"),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("file_path", sa.String(1000), nullable=False),
        sa.Column("original_filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("text_content", sa.Text(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("extracted_data", postgresql.JSONB(), nullable=True),
        sa.Column("field_confidence", postgresql.JSONB(), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_documents_business_id", "customer_documents", ["business_id"])
    op.create_index("ix_customer_documents_customer_id", "customer_documents", ["customer_id"])


def downgrade() -> None:
    op.drop_index("ix_customer_documents_customer_id", table_name="customer_documents")
    op.drop_index("ix_customer_documents_business_id", table_name="customer_documents")
    op.drop_table("customer_documents")
