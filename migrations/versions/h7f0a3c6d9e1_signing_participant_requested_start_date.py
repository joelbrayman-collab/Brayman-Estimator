"""Estimate approval requests and the ready-to-start date on CaliSIGN signers (23 Dec 2026)

Adds estimate_approval_requests (an estimate emailed to the owner for approval) and
signing_participants.requested_start_date (the date the client says the project will be ready to start).

Revision ID: h7f0a3c6d9e1
Revises: f5d8e1a4b7c9
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa

revision = "h7f0a3c6d9e1"
down_revision = "f5d8e1a4b7c9"
branch_labels = None
depends_on = None


def _estimate_approval_requests_up():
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



def _requested_start_up():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("signing_participants")}
    if "requested_start_date" not in cols:
        op.add_column("signing_participants", sa.Column("requested_start_date", sa.Date(), nullable=True))



def upgrade():
    _estimate_approval_requests_up()
    _requested_start_up()


def downgrade():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("signing_participants")}
    if "requested_start_date" in cols:
        with op.batch_alter_table("signing_participants") as batch_op:
            batch_op.drop_column("requested_start_date")
    if "estimate_approval_requests" in inspector.get_table_names():
        op.drop_table("estimate_approval_requests")
