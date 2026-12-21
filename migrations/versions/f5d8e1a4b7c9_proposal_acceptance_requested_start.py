"""Add requested_start_date to proposal_acceptances (the client says when the project should start)

Revision ID: f5d8e1a4b7c9
Revises: e4c7d0f3a6b8
Create Date: 2026-12-21
"""

from alembic import op
import sqlalchemy as sa

revision = "f5d8e1a4b7c9"
down_revision = "e4c7d0f3a6b8"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("proposal_acceptances")}
    if "requested_start_date" not in cols:
        op.add_column("proposal_acceptances", sa.Column("requested_start_date", sa.Date(), nullable=True))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("proposal_acceptances")}
    if "requested_start_date" in cols:
        with op.batch_alter_table("proposal_acceptances") as batch_op:
            batch_op.drop_column("requested_start_date")
