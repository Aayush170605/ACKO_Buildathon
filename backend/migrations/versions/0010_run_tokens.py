"""Copilot runs record what the evaluation needs (CP-23): tokens split into prompt and completion,
which version of the instructions was used (a hash), and the temperature.

Revision: 0010
After: 0009
"""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("prompt_tokens", sa.Integer(), server_default="0", nullable=False))
    op.add_column("agent_runs", sa.Column("completion_tokens", sa.Integer(), server_default="0", nullable=False))
    op.add_column("agent_runs", sa.Column("prompt_hash", sa.String(), server_default="", nullable=False))
    op.add_column("agent_runs", sa.Column("temperature", sa.Float(), nullable=True))


def downgrade() -> None:
    for name in ("temperature", "prompt_hash", "completion_tokens", "prompt_tokens"):
        op.drop_column("agent_runs", name)
