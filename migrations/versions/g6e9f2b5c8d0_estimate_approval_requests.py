"""Add estimate_approval_requests (an estimate emailed to the owner for approval, 22 Dec 2026)

Revision ID: g6e9f2b5c8d0
Revises: f5d8e1a4b7c9
Create Date: 2026-12-22
"""

from alembic import op
import sqlalchemy as sa

revision = "g6e9f2b5c8d0"
down_revision = "f5d8e1a4b7c9"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "estimate_approval_requests" in inspector.get_table_names():
        return
    op.create_table(
        "estimate_approval_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("estimate_id", sa.Integer(), sa.ForeignKey("estimates.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("estimate_version_id", sa.Integer(), sa.ForeignKey("estimate_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision_id", sa.Integer(), sa.ForeignKey("internal_summary_revisions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("signing_request_id", sa.Integer(), sa.ForeignKey("signing_requests.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewer_name", sa.String(150), nullable=False),
        sa.Column("reviewer_email", sa.String(255), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("proposal_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("approved_at", sa.DateTime(), nullable=True),
        sa.Column("approved_by_name", sa.String(160), nullable=True),
        sa.CheckConstraint("status IN ('SENT', 'APPROVED', 'CANCELLED')", name="ck_estimate_approval_requests_status"),
    )
    op.create_index("ix_estimate_approval_requests_version", "estimate_approval_requests", ["estimate_version_id"])
    op.create_index("ix_estimate_approval_requests_signing", "estimate_approval_requests", ["signing_request_id"])


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "estimate_approval_requests" in inspector.get_table_names():
        op.drop_table("estimate_approval_requests")
