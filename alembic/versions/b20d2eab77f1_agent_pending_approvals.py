"""Add one-use agent approval claims."""
from alembic import op
import sqlalchemy as sa

revision = "b20d2eab77f1"
down_revision = "ab17c0a6e129"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_pending_approvals",
        sa.Column("conversation_id", sa.String(36),
                  sa.ForeignKey("ai_conversations.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("approval_id", sa.String(36), nullable=False, unique=True),
        sa.Column("thread_id", sa.String(36), nullable=False, unique=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("expected_turn", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
    )


def downgrade():
    op.drop_table("ai_pending_approvals")
