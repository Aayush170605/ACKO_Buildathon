"""Customer accounts: name, email (the login), password hash, optional phone. Every policy points at
its customer, so one customer can insure several cars and every claim leads back to one person.

The set-up step after the migrations (python -m backend.seed) creates the customers of
backend/data/customers.json and links their policies.

Revision: 0005
After: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("customer_id_seq", start=1)))
    op.execute(sa.schema.CreateSequence(sa.Sequence("policy_no_seq", start=1001)))
    op.create_table(
        "customers",
        sa.Column("customer_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=False),
        sa.Column("phone", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("customer_id", name=op.f("pk_customers")),
        sa.UniqueConstraint("email", name=op.f("uq_customers_email")),
    )
    op.add_column("policies", sa.Column("customer_id", sa.String(), nullable=True))
    op.create_index(op.f("ix_policies_customer_id"), "policies", ["customer_id"], unique=False)
    op.create_foreign_key(op.f("fk_policies_customer_id_customers"), "policies", "customers", ["customer_id"], ["customer_id"])


def downgrade() -> None:
    op.drop_constraint(op.f("fk_policies_customer_id_customers"), "policies", type_="foreignkey")
    op.drop_index(op.f("ix_policies_customer_id"), table_name="policies")
    op.drop_column("policies", "customer_id")
    op.drop_table("customers")
    op.execute(sa.schema.DropSequence(sa.Sequence("policy_no_seq")))
    op.execute(sa.schema.DropSequence(sa.Sequence("customer_id_seq")))
