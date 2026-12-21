"""Add editable tagline column to organization_brand_profiles

Revision ID: e4c7d0f3a6b8
Revises: d3b6c9e2f5a7
Create Date: 2026-12-21
"""

from alembic import op
import sqlalchemy as sa

revision = "e4c7d0f3a6b8"
down_revision = "d3b6c9e2f5a7"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("organization_brand_profiles")}
    if "tagline" not in cols:
        op.add_column(
            "organization_brand_profiles",
            sa.Column("tagline", sa.String(length=180), nullable=True),
        )
    op.execute(
        sa.text(
            "UPDATE organization_brand_profiles "
            "SET tagline = :tagline "
            "WHERE organization_id = 'org-001' AND status = 'CURRENT' AND tagline IS NULL"
        ).bindparams(tagline="Built on Trust. Defined by Quality.")
    )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("organization_brand_profiles")}
    if "tagline" in cols:
        with op.batch_alter_table("organization_brand_profiles") as batch_op:
            batch_op.drop_column("tagline")
