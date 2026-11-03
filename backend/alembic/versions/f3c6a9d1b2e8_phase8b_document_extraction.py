"""phase8b document extraction: where the text came from (file or AI-read
scan), which model extracted the values and when

Revision ID: f3c6a9d1b2e8
Revises: e5b8c2d4f7a1
Create Date: 2026-10-28
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "f3c6a9d1b2e8"
down_revision: Union[str, Sequence[str], None] = "e5b8c2d4f7a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("customer_documents", sa.Column("text_source", sa.String(20), nullable=True))
    op.add_column("customer_documents", sa.Column("extraction_model", sa.String(100), nullable=True))
    op.add_column("customer_documents", sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=True))
    # Documents uploaded before this change were read straight from the file.
    op.execute("UPDATE customer_documents SET text_source = 'text' WHERE text_content IS NOT NULL")


def downgrade() -> None:
    op.drop_column("customer_documents", "extracted_at")
    op.drop_column("customer_documents", "extraction_model")
    op.drop_column("customer_documents", "text_source")
