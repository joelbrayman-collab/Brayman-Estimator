"""V2-027 quick quote customer review: frozen quote columns and quick_quote_links (additive)

Revision ID: r7d0e3a6b9c1
Revises: q6c9d2f5a8b0
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "r7d0e3a6b9c1"
down_revision = "q6c9d2f5a8b0"
branch_labels = None
depends_on = None

NEW_COLUMNS = (("issued_json", sa.Text()), ("issued_sha256", sa.String(64)), ("issued_at", sa.DateTime()),
               ("accepted_method", sa.String(12)), ("accepted_sha256", sa.String(64)))


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "quick_quotes" not in tables:
        return
    have = {c["name"] for c in inspector.get_columns("quick_quotes")}
    missing = [(n, t) for n, t in NEW_COLUMNS if n not in have]
    if missing:
        with op.batch_alter_table("quick_quotes") as batch:
            for name, typ in missing:
                batch.add_column(sa.Column(name, typ, nullable=True))
    if "quick_quote_links" not in tables:
        op.create_table(
            "quick_quote_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("quote_id", sa.Integer(), sa.ForeignKey("quick_quotes.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("lookup_key", sa.String(40), nullable=False, unique=True),
            sa.Column("secret_sha256", sa.String(64), nullable=False),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("last_viewed_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_quick_quote_links_quote_id", "quick_quote_links", ["quote_id"])


def downgrade():
    pass  # additive columns and table are left in place
