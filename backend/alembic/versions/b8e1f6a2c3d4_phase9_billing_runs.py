"""phase9 bill from timesheets: a timesheet can be uploaded before its
customer is known (customer_documents.customer_id becomes nullable)

Revision ID: b8e1f6a2c3d4
Revises: a7d2e5c9f4b3
Create Date: 2026-10-28
"""

from typing import Sequence, Union

from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b8e1f6a2c3d4"
down_revision: Union[str, Sequence[str], None] = "a7d2e5c9f4b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("customer_documents", "customer_id", existing_type=postgresql.UUID(), nullable=True)


def downgrade() -> None:
    # Unassigned timesheets can't satisfy NOT NULL; remove them first.
    op.execute("DELETE FROM customer_documents WHERE customer_id IS NULL")
    op.alter_column("customer_documents", "customer_id", existing_type=postgresql.UUID(), nullable=False)
