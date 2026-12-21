"""add user-scoped checkout idempotency claims

Revision ID: c3912be1f7ad
Revises: a6b2149c53de
Create Date: 2026-12-21

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3912be1f7ad"
down_revision: Union[str, Sequence[str], None] = "a6b2149c53de"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_orders_idempotency_id", table_name="orders")
    op.create_index("ix_orders_idempotency_id", "orders", ["idempotency_id"], unique=False)

    op.create_table(
        "checkout_idempotency_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="processing", nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("failure_status", sa.Integer(), nullable=True),
        sa.Column("failure_message", sa.String(length=500), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False,
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name="uq_checkout_idempotency_user_key"
        ),
    )
    op.create_index(
        "ix_checkout_idempotency_records_id", "checkout_idempotency_records", ["id"], unique=False
    )
    op.execute(
        "INSERT INTO checkout_idempotency_records "
        "(user_id, idempotency_key, request_fingerprint, status, order_id) "
        "SELECT user_id, idempotency_id, NULL, 'completed', id FROM orders "
        "WHERE idempotency_id IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_checkout_idempotency_records_id", table_name="checkout_idempotency_records")
    op.drop_table("checkout_idempotency_records")
    op.drop_index("ix_orders_idempotency_id", table_name="orders")
    op.create_index("ix_orders_idempotency_id", "orders", ["idempotency_id"], unique=True)