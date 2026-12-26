"""V2-027 quick quotes: quick_quotes and quick_quote_lines (additive, two new tables)

Revision ID: p5b8c1e4f7a9
Revises: o4a7b0d3e6f8
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "p5b8c1e4f7a9"
down_revision = "o4a7b0d3e6f8"
branch_labels = None
depends_on = None


def upgrade():
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "service_work_orders" not in existing:
        return
    if "quick_quotes" not in existing:
        op.create_table(
            "quick_quotes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("number", sa.String(30), nullable=False),
            sa.Column("client_id", sa.Integer(), sa.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("location_id", sa.Integer(), sa.ForeignKey("client_locations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("contact_id", sa.Integer(), sa.ForeignKey("client_contacts.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("summary", sa.String(300), nullable=False),
            sa.Column("details", sa.Text(), nullable=False),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column("tax_percent", sa.Numeric(6, 3), nullable=False),
            sa.Column("accepted_by_name", sa.String(160), nullable=True),
            sa.Column("accepted_how", sa.String(300), nullable=True),
            sa.Column("accepted_at", sa.DateTime(), nullable=True),
            sa.Column("decline_reason", sa.String(300), nullable=True),
            sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("submission_token", sa.String(64), nullable=True),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint("status IN ('DRAFT', 'SENT', 'ACCEPTED', 'DECLINED', 'CONVERTED')", name="ck_quick_quotes_status"),
            sa.CheckConstraint("(status = 'CONVERTED') = (work_order_id IS NOT NULL)", name="ck_quick_quotes_converted_pair"),
            sa.UniqueConstraint("organization_id", "number", name="uq_quick_quotes_number"),
            sa.UniqueConstraint("organization_id", "submission_token", name="uq_quick_quotes_token"),
            sa.UniqueConstraint("organization_id", "work_order_id", name="uq_quick_quotes_work_order"),
        )
        op.create_index("ix_quick_quotes_organization_id", "quick_quotes", ["organization_id"])
    if "quick_quote_lines" not in existing:
        op.create_table(
            "quick_quote_lines",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("quote_id", sa.Integer(), sa.ForeignKey("quick_quotes.id", ondelete="CASCADE"), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("quantity", sa.Numeric(10, 2), nullable=False),
            sa.Column("unit_price", sa.Numeric(14, 2), nullable=False),
        )
        op.create_index("ix_quick_quote_lines_quote_id", "quick_quote_lines", ["quote_id"])


def downgrade():
    pass  # additive tables are left in place
