"""Change order: the share Brayman absorbs, and the new-invoice decisions (10 Dec 2026).

Two new columns on change_orders, defaulting to 0, and one new table; no row is rewritten.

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


    op.create_table(
        "change_order_cost_decisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("change_order_id", sa.Integer(), sa.ForeignKey("change_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actual_id", sa.Integer(), sa.ForeignKey("project_direct_cost_actuals.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("decision", sa.String(10), nullable=False),
        sa.Column("decided_by", sa.String(150), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("actual_id", name="uq_change_order_cost_decisions_actual_id"),
    )
    op.create_index("ix_change_order_cost_decisions_organization_id", "change_order_cost_decisions", ["organization_id"])
    op.create_index("ix_change_order_cost_decisions_project_id", "change_order_cost_decisions", ["project_id"])
    op.create_index("ix_change_order_cost_decisions_change_order_id", "change_order_cost_decisions", ["change_order_id"])


def downgrade():
    op.drop_table("change_order_cost_decisions")
    with op.batch_alter_table("change_orders") as batch:
        batch.drop_column("absorbed_amount")
        batch.drop_column("absorbed_percent")
