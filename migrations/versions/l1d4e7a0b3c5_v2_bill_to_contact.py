"""V2-016: who an invoice is billed to (two nullable columns on customer_invoices; additive only)

Revision ID: l1d4e7a0b3c5
Revises: k0c3d6f9a2b4
Create Date: 2026-12-25
"""

from alembic import op
import sqlalchemy as sa

revision = "l1d4e7a0b3c5"
down_revision = "k0c3d6f9a2b4"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "customer_invoices" not in inspector.get_table_names():
        return
    have = {c["name"] for c in inspector.get_columns("customer_invoices")}
    with op.batch_alter_table("customer_invoices") as batch:
        if "billed_to_name" not in have:
            batch.add_column(sa.Column("billed_to_name", sa.String(150), nullable=True))
        if "billed_to_email" not in have:
            batch.add_column(sa.Column("billed_to_email", sa.String(150), nullable=True))


def downgrade():
    pass  # additive columns are left in place
