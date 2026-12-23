"""Add requested_start_date to signing_participants (the customer picks a start date when signing a quotation)

Revision ID: h7f0a3c6d9e1
Revises: g6e9f2b5c8d0
Create Date: 2026-12-23
"""

from alembic import op
import sqlalchemy as sa

revision = "h7f0a3c6d9e1"
down_revision = "g6e9f2b5c8d0"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("signing_participants")}
    if "requested_start_date" not in cols:
        op.add_column("signing_participants", sa.Column("requested_start_date", sa.Date(), nullable=True))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("signing_participants")}
    if "requested_start_date" in cols:
        with op.batch_alter_table("signing_participants") as batch_op:
            batch_op.drop_column("requested_start_date")
