"""Email delivery of the outbox (CP-20): where each message goes and whether it was sent.

Revision: 0009
After: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notifications", sa.Column("to_address", sa.String(), nullable=True))
    # messages written before email existed are not sent now: they count as sent long ago
    op.add_column("notifications", sa.Column("delivery_status", sa.String(), server_default="sent", nullable=False))
    op.alter_column("notifications", "delivery_status", server_default="pending")
    op.add_column("notifications", sa.Column("attempts", sa.Integer(), server_default="0", nullable=False))
    op.add_column("notifications", sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("notifications", sa.Column("last_error", sa.Text(), nullable=True))


def downgrade() -> None:
    for column in ("last_error", "sent_at", "attempts", "delivery_status", "to_address"):
        op.drop_column("notifications", column)
