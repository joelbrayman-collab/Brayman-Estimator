"""V2-017: which saved customer site a project is at (one nullable column on projects; additive only)

Revision ID: m2e5f8b1c4d6
Revises: l1d4e7a0b3c5
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "m2e5f8b1c4d6"
down_revision = "l1d4e7a0b3c5"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "projects" not in inspector.get_table_names():
        return
    if "client_location_id" in {c["name"] for c in inspector.get_columns("projects")}:
        return
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("client_location_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_projects_client_location", "client_locations", ["client_location_id"], ["id"])


def downgrade():
    pass  # an additive column is left in place
