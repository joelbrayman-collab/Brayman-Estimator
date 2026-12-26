"""V2-056/059: one nullable submission token on service calls so a replayed submit never makes a second call

Revision ID: n3f6a9c2d5e7
Revises: m2e5f8b1c4d6
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "n3f6a9c2d5e7"
down_revision = "m2e5f8b1c4d6"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "service_work_orders" not in inspector.get_table_names():
        return
    if "submission_token" in {c["name"] for c in inspector.get_columns("service_work_orders")}:
        return
    with op.batch_alter_table("service_work_orders") as batch:
        batch.add_column(sa.Column("submission_token", sa.String(64), nullable=True))
        batch.create_unique_constraint("uq_service_work_orders_token", ["organization_id", "submission_token"])


def downgrade():
    pass  # an additive column is left in place
