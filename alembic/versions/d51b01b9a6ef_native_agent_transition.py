"""Guard the transition from hand-built agent checkpoints to create_agent."""
from alembic import op
import sqlalchemy as sa

revision = "d51b01b9a6ef"
down_revision = "c21f5e6dbe42"
branch_labels = None
depends_on = None


def upgrade():
    # The native tool interrupt cannot resume an old approval-node checkpoint.
    bind = op.get_bind()
    if (bind.execute(sa.text("SELECT COUNT(*) FROM ai_pending_approvals")).scalar()
            or bind.execute(sa.text("SELECT COUNT(*) FROM ai_conversations WHERE active_run_id IS NOT NULL")).scalar()):
        raise RuntimeError("Resolve pending/claimed approvals and active agent runs before upgrading.")


def downgrade():
    raise RuntimeError("Restore the pre-upgrade business and AI database backups.")
