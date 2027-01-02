"""Protect a persistent conversation thread against concurrent writers."""
from alembic import op
import sqlalchemy as sa

revision = "c21f5e6dbe42"
down_revision = "b20d2eab77f1"
branch_labels = None
depends_on = None


def upgrade():
    # Earlier approvals reference a per-turn thread and lack the new state fields.
    # Resolve them in the old version rather than risking an action replay.
    count = op.get_bind().execute(sa.text("SELECT COUNT(*) FROM ai_pending_approvals")).scalar()
    if count:
        raise RuntimeError("Resolve all pending/claimed agent approvals before upgrading.")
    op.add_column("ai_conversations", sa.Column("active_run_id", sa.String(36), nullable=True))


def downgrade():
    raise RuntimeError("Restore the pre-upgrade database backup to roll back checkpoint history safely.")
