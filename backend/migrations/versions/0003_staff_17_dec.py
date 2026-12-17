"""The staff logins of 17 Dec 2026: Aayush (ops lead, the admin), Aarushi (surveyor), Avinash (viewer).

Removes the logins of 16 Dec (priya, vaibhav, trisha) and the old surveyor login of aayush. The set-up
step that runs after the migrations (python -m backend.seed) then creates the missing ones with
SEED_USER_PASSWORD. On a new database there are no logins yet, so this does nothing.
The audit trail keeps the old names: it stores names, not links to this table.

Revision: 0003
After: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM users WHERE username IN ('priya', 'vaibhav', 'trisha')")
    op.execute("DELETE FROM users WHERE username = 'aayush' AND role <> 'ops_lead'")


def downgrade() -> None:
    # Deleted logins can't come back (their password hashes are gone). Create them with python -m backend.users.
    pass
