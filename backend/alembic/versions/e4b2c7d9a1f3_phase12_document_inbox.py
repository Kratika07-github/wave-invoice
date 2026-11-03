"""phase12 documents section: upload MSA / SOW / PO for every customer in one
place; each is filed under its customer automatically

Revision ID: e4b2c7d9a1f3
Revises: d3a7b9c1e5f2
Create Date: 2026-10-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e4b2c7d9a1f3"
down_revision: Union[str, Sequence[str], None] = "d3a7b9c1e5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Other names the business trades under (so documents never file it as a customer).
    op.add_column("businesses", sa.Column("other_names", postgresql.JSONB(), nullable=True))
    # Other names a customer appears under in documents, learned when the user files one.
    op.add_column("customers", sa.Column("aliases", postgresql.JSONB(), nullable=True))
    # "inbox" = uploaded on the Documents page; NULL = customer tab / Bill from Timesheets.
    op.add_column("customer_documents", sa.Column("upload_source", sa.String(20), nullable=True))
    # How the Documents page filed it: state, reason, suggestions, new-customer details.
    op.add_column("customer_documents", sa.Column("assignment", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_documents", "assignment")
    op.drop_column("customer_documents", "upload_source")
    op.drop_column("customers", "aliases")
    op.drop_column("businesses", "other_names")
