"""Change order: the share Brayman absorbs (10 Dec 2026).

Two new columns on change_orders, defaulting to 0; no row is rewritten.

Revision ID: e4c7d0f3a6b8
Revises: d3b6c9e2f5a7
"""

import sqlalchemy as sa
from alembic import op

revision = "e4c7d0f3a6b8"
down_revision = "d3b6c9e2f5a7"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("change_orders") as batch:
        batch.add_column(sa.Column("absorbed_percent", sa.Numeric(8, 2), nullable=False, server_default="0"))
        batch.add_column(sa.Column("absorbed_amount", sa.Numeric(14, 2), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("change_orders") as batch:
        batch.drop_column("absorbed_amount")
        batch.drop_column("absorbed_percent")
