"""add idempotency_key and numeric currency

Revision ID: 0c070ce457b4
Revises: bb3c30a6a4e6
Create Date: 2026-12-21 18:06:37.197354

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0c070ce457b4'
down_revision: Union[str, Sequence[str], None] = 'bb3c30a6a4e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('order_items') as batch_op:
        batch_op.alter_column(
            'price_at_purchase',
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=10, scale=2),
            existing_nullable=False,
        )

    with op.batch_alter_table('orders') as batch_op:
        batch_op.add_column(sa.Column('idempotency_id', sa.String(length=100), nullable=True))
        batch_op.alter_column(
            'total_price',
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=10, scale=2),
            existing_nullable=False,
        )
        batch_op.create_index(
            op.f('ix_orders_idempotency_id'), ['idempotency_id'], unique=True
        )

    with op.batch_alter_table('products') as batch_op:
        batch_op.alter_column(
            'price',
            existing_type=sa.Float(),
            type_=sa.Numeric(precision=10, scale=2),
            existing_nullable=False,
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('products') as batch_op:
        batch_op.alter_column(
            'price',
            existing_type=sa.Numeric(precision=10, scale=2),
            type_=sa.Float(),
            existing_nullable=False,
        )

    with op.batch_alter_table('orders') as batch_op:
        batch_op.drop_index(op.f('ix_orders_idempotency_id'))
        batch_op.alter_column(
            'total_price',
            existing_type=sa.Numeric(precision=10, scale=2),
            type_=sa.Float(),
            existing_nullable=False,
        )
        batch_op.drop_column('idempotency_id')

    with op.batch_alter_table('order_items') as batch_op:
        batch_op.alter_column(
            'price_at_purchase',
            existing_type=sa.Numeric(precision=10, scale=2),
            type_=sa.Float(),
            existing_nullable=False,
        )
