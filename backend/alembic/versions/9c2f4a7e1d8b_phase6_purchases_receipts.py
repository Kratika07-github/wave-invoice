"""phase6_purchases_receipts

Revision ID: 9c2f4a7e1d8b
Revises: 7a1c9e2b5f3d
Create Date: 2026-09-16 14:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = '9c2f4a7e1d8b'
down_revision: Union[str, Sequence[str], None] = '7a1c9e2b5f3d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('vendors',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('company', sa.String(length=255), nullable=True),
        sa.Column('email', sa.String(length=255), nullable=True),
        sa.Column('phone', sa.String(length=50), nullable=True),
        sa.Column('billing_address', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_vendors_business_id'), 'vendors', ['business_id'], unique=False)

    op.create_table('bills',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_id', sa.UUID(), nullable=False),
        sa.Column('vendor_id', sa.UUID(), nullable=False),
        sa.Column('bill_number', sa.String(length=50), nullable=False),
        sa.Column('status', sa.Enum('DRAFT', 'UNPAID', 'PARTIALLY_PAID', 'PAID', 'OVERDUE', 'CANCELLED', name='bill_status'), nullable=False),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('subtotal', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('discount_amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('total', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('amount_paid', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
        sa.ForeignKeyConstraint(['vendor_id'], ['vendors.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_bills_business_id'), 'bills', ['business_id'], unique=False)

    op.create_table('bill_line_items',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('bill_id', sa.UUID(), nullable=False),
        sa.Column('description', sa.String(length=500), nullable=False),
        sa.Column('quantity', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('unit_price', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('line_total', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_bill_line_items_bill_id'), 'bill_line_items', ['bill_id'], unique=False)

    # Reuses the 'payment_method' enum type created in Phase 5 — same values
    # (cash/bank_transfer/card/upi/other) apply to money going out too, so we
    # don't create a duplicate type. Pass create_type=False.
    bill_payment_method = postgresql.ENUM(
        'CASH', 'BANK_TRANSFER', 'CARD', 'UPI', 'OTHER', name='payment_method', create_type=False
    )
    op.create_table('bill_payments',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_id', sa.UUID(), nullable=False),
        sa.Column('bill_id', sa.UUID(), nullable=False),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('payment_date', sa.Date(), nullable=False),
        sa.Column('method', bill_payment_method, nullable=False),
        sa.Column('reference', sa.String(length=255), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_bill_payments_business_id'), 'bill_payments', ['business_id'], unique=False)
    op.create_index(op.f('ix_bill_payments_bill_id'), 'bill_payments', ['bill_id'], unique=False)

    op.create_table('receipts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_id', sa.UUID(), nullable=False),
        sa.Column('bill_id', sa.UUID(), nullable=True),
        sa.Column('file_path', sa.String(length=1000), nullable=False),
        sa.Column('original_filename', sa.String(length=255), nullable=False),
        sa.Column('content_type', sa.String(length=100), nullable=True),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('vendor_name', sa.String(length=255), nullable=True),
        sa.Column('amount', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('receipt_date', sa.Date(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_receipts_business_id'), 'receipts', ['business_id'], unique=False)
    op.create_index(op.f('ix_receipts_bill_id'), 'receipts', ['bill_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_receipts_bill_id'), table_name='receipts')
    op.drop_index(op.f('ix_receipts_business_id'), table_name='receipts')
    op.drop_table('receipts')
    op.drop_index(op.f('ix_bill_payments_bill_id'), table_name='bill_payments')
    op.drop_index(op.f('ix_bill_payments_business_id'), table_name='bill_payments')
    op.drop_table('bill_payments')
    op.drop_index(op.f('ix_bill_line_items_bill_id'), table_name='bill_line_items')
    op.drop_table('bill_line_items')
    op.drop_index(op.f('ix_bills_business_id'), table_name='bills')
    op.drop_table('bills')
    op.drop_index(op.f('ix_vendors_business_id'), table_name='vendors')
    op.drop_table('vendors')
    # bill_status enum type is dropped automatically with the bills table
    # since it wasn't shared with anything else (unlike payment_method).