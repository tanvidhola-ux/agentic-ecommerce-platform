"""drop checkout preview records

Revision ID: 0f2d3b9a7c61
Revises: e934f7b813cd
Create Date: 2026-12-21

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0f2d3b9a7c61"
down_revision: Union[str, Sequence[str], None] = "e934f7b813cd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_checkout_preview_records_user_id", table_name="checkout_preview_records")
    op.drop_index("ix_checkout_preview_records_id", table_name="checkout_preview_records")
    op.drop_table("checkout_preview_records")


def downgrade() -> None:
    op.create_table(
        "checkout_preview_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(length=100), nullable=False),
        sa.Column("address_id", sa.Integer(), nullable=False),
        sa.Column("payment_method", sa.String(length=50), nullable=False),
        sa.Column("coupon_code", sa.String(length=100), nullable=True),
        sa.Column("discount_code", sa.String(length=100), nullable=True),
        sa.Column("subtotal", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("discount_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("final_total", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("items_count", sa.Integer(), nullable=False),
        sa.Column("cart_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("address_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_by_key", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["address_id"], ["user_addresses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference", name="uq_checkout_preview_reference"),
    )
    op.create_index(
        "ix_checkout_preview_records_id", "checkout_preview_records", ["id"], unique=False
    )
    op.create_index(
        "ix_checkout_preview_records_user_id",
        "checkout_preview_records",
        ["user_id"],
        unique=False,
    )