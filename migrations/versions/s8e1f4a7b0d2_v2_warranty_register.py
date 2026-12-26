"""V2-095 warranty register: project_warranties and warranty_callbacks (additive, two new tables)

Revision ID: s8e1f4a7b0d2
Revises: r7d0e3a6b9c1
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "s8e1f4a7b0d2"
down_revision = "r7d0e3a6b9c1"
branch_labels = None
depends_on = None


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "service_work_orders" not in tables or "projects" not in tables:
        return
    if "project_warranties" not in tables:
        op.create_table(
            "project_warranties",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("kind", sa.String(12), nullable=False),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("provider", sa.String(160), nullable=True),
            sa.Column("term_months", sa.Integer(), nullable=False),
            sa.Column("starts_on", sa.Date(), nullable=False),
            sa.Column("expires_on", sa.Date(), nullable=False),
            sa.Column("terms", sa.Text(), nullable=False),
            sa.Column("submission_token", sa.String(64), nullable=True),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint("kind IN ('WORKMANSHIP', 'MATERIAL', 'EQUIPMENT', 'OTHER')", name="ck_project_warranties_kind"),
            sa.CheckConstraint("term_months > 0", name="ck_project_warranties_term"),
            sa.UniqueConstraint("organization_id", "submission_token", name="uq_project_warranties_token"),
        )
        op.create_index("ix_project_warranties_organization_id", "project_warranties", ["organization_id"])
        op.create_index("ix_project_warranties_project_id", "project_warranties", ["project_id"])
    if "warranty_callbacks" not in tables:
        op.create_table(
            "warranty_callbacks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("warranty_id", sa.Integer(), sa.ForeignKey("project_warranties.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("reported_on", sa.Date(), nullable=False),
            sa.Column("description", sa.String(500), nullable=False),
            sa.Column("outside_warranty", sa.Boolean(), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("resolved_on", sa.Date(), nullable=True),
            sa.Column("resolution", sa.String(500), nullable=True),
            sa.Column("submission_token", sa.String(64), nullable=True),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint("status IN ('OPEN', 'RESOLVED')", name="ck_warranty_callbacks_status"),
            sa.CheckConstraint("(status = 'RESOLVED') = (resolved_on IS NOT NULL)", name="ck_warranty_callbacks_resolved_pair"),
            sa.UniqueConstraint("organization_id", "submission_token", name="uq_warranty_callbacks_token"),
        )
        op.create_index("ix_warranty_callbacks_organization_id", "warranty_callbacks", ["organization_id"])
        op.create_index("ix_warranty_callbacks_project_id", "warranty_callbacks", ["project_id"])


def downgrade():
    pass  # additive tables are left in place
