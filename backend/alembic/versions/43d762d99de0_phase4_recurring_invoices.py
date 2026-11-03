"""phase4_recurring_invoices

Revision ID: 43d762d99de0
Revises: d91771e1a461
Create Date: 2026-09-16 06:05:17.184436

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '43d762d99de0'
down_revision: Union[str, Sequence[str], None] = 'd91771e1a461'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('recurring_invoices',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('business_id', sa.UUID(), nullable=False),
    sa.Column('customer_id', sa.UUID(), nullable=False),
    sa.Column('frequency', sa.Enum('DAILY', 'WEEKLY', 'MONTHLY', 'YEARLY', name='recurring_frequency'), nullable=False),
    sa.Column('status', sa.Enum('ACTIVE', 'PAUSED', 'CANCELLED', name='recurring_invoice_status'), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=True),
    sa.Column('next_run_date', sa.Date(), nullable=False),
    sa.Column('due_days', sa.Integer(), nullable=False),
    sa.Column('discount_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_recurring_invoices_business_id'), 'recurring_invoices', ['business_id'], unique=False)
    op.create_table('recurring_invoice_line_items',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('recurring_invoice_id', sa.UUID(), nullable=False),
    sa.Column('product_service_id', sa.UUID(), nullable=True),
    sa.Column('description', sa.String(length=500), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('unit_price', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['product_service_id'], ['products_services.id'], ),
    sa.ForeignKeyConstraint(['recurring_invoice_id'], ['recurring_invoices.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_recurring_invoice_line_items_recurring_invoice_id'), 'recurring_invoice_line_items', ['recurring_invoice_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_recurring_invoice_line_items_recurring_invoice_id'), table_name='recurring_invoice_line_items')
    op.drop_table('recurring_invoice_line_items')
    op.drop_index(op.f('ix_recurring_invoices_business_id'), table_name='recurring_invoices')
    op.drop_table('recurring_invoices')