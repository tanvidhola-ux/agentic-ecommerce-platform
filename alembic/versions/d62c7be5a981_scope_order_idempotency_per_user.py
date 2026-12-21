"""scope order idempotency uniqueness per user

Revision ID: d62c7be5a981
Revises: c3912be1f7ad
Create Date: 2026-12-21

"""
from typing import Sequence, Union

from alembic import op


revision: str = "d62c7be5a981"
down_revision: Union[str, Sequence[str], None] = "c3912be1f7ad"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.create_unique_constraint(
            "uq_orders_user_idempotency", ["user_id", "idempotency_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_constraint("uq_orders_user_idempotency", type_="unique")