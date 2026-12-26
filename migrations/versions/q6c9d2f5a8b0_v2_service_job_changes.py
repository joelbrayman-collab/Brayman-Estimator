"""V2 service-call change orders: service_job_changes (additive, one new table)

Revision ID: q6c9d2f5a8b0
Revises: p5b8c1e4f7a9
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "q6c9d2f5a8b0"
down_revision = "p5b8c1e4f7a9"
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "service_work_orders" not in existing or "service_job_changes" in existing:
        return
    op.create_table(
        "service_job_changes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("decided_by_name", sa.String(160), nullable=True),
        sa.Column("decision_note", sa.String(300), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("submission_token", sa.String(64), nullable=True),
        sa.Column("created_by_name", sa.String(160), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('PROPOSED', 'APPROVED', 'DECLINED')", name="ck_service_job_changes_status"),
        sa.UniqueConstraint("organization_id", "work_order_id", "number", name="uq_service_job_changes_number"),
        sa.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_changes_token"),
    )
    op.create_index("ix_service_job_changes_work_order_id", "service_job_changes", ["work_order_id"])


def downgrade():
    pass  # additive table is left in place
