"""V2 wave M2-A: customer payments ledger and structured payment milestones (new empty tables only)

Revision ID: j9b2c5e8f1a3
Revises: i8a1b4d7e0f2
Create Date: 2026-12-24
"""

from alembic import op
import sqlalchemy as sa

revision = "j9b2c5e8f1a3"
down_revision = "i8a1b4d7e0f2"
branch_labels = None
depends_on = None

_METHODS = "'CHEQUE', 'E_TRANSFER', 'CASH', 'CARD', 'EFT', 'OTHER'"


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "customer_payments" not in tables:
        op.create_table(
            "customer_payments",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("invoice_id", sa.Integer, sa.ForeignKey("customer_invoices.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("method", sa.String(20), nullable=False),
            sa.Column("received_on", sa.Date, nullable=False),
            sa.Column("reference", sa.String(120), nullable=False, server_default=""),
            sa.Column("note", sa.Text, nullable=False, server_default=""),
            sa.Column("recorded_by_user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("recorded_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime, nullable=False),
            sa.Column("reversed_at", sa.DateTime, nullable=True),
            sa.Column("reversed_by_name", sa.String(160), nullable=True),
            sa.Column("reversal_reason", sa.String(500), nullable=True),
            sa.CheckConstraint(f"method IN ({_METHODS})", name="ck_customer_payments_method"),
            sa.CheckConstraint("amount > 0", name="ck_customer_payments_amount_positive"),
            sa.CheckConstraint("(reversed_at IS NULL) = (reversal_reason IS NULL)", name="ck_customer_payments_reversal_pair"),
        )
        op.create_index("ix_customer_payments_organization_id", "customer_payments", ["organization_id"])
        op.create_index("ix_customer_payments_invoice_id", "customer_payments", ["invoice_id"])
    if "payment_milestones" not in tables:
        op.create_table(
            "payment_milestones",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("proposal_id", sa.Integer, sa.ForeignKey("proposals.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("position", sa.Integer, nullable=False),
            sa.Column("label", sa.String(160), nullable=False),
            sa.Column("basis", sa.String(10), nullable=False),
            sa.Column("value", sa.Numeric(14, 3), nullable=False),
            sa.Column("holdback_percent", sa.Numeric(6, 3), nullable=False, server_default="0"),
            sa.Column("state", sa.String(12), nullable=False, server_default="PLANNED"),
            sa.Column("invoice_id", sa.Integer, sa.ForeignKey("customer_invoices.id", ondelete="RESTRICT"), nullable=True),
            sa.Column("created_at", sa.DateTime, nullable=False),
            sa.UniqueConstraint("organization_id", "proposal_id", "position", name="uq_payment_milestones_position"),
            sa.CheckConstraint("basis IN ('PERCENT', 'FIXED')", name="ck_payment_milestones_basis"),
            sa.CheckConstraint("state IN ('PLANNED', 'INVOICED', 'CANCELLED')", name="ck_payment_milestones_state"),
            sa.CheckConstraint("value > 0", name="ck_payment_milestones_value_positive"),
            sa.CheckConstraint("holdback_percent >= 0 AND holdback_percent <= 100", name="ck_payment_milestones_holdback"),
        )
        op.create_index("ix_payment_milestones_organization_id", "payment_milestones", ["organization_id"])
        op.create_index("ix_payment_milestones_proposal_id", "payment_milestones", ["proposal_id"])
        op.create_index("ix_payment_milestones_invoice_id", "payment_milestones", ["invoice_id"])


def downgrade():
    # Deliberately a no-op: payment records are financial history and are never dropped by a migration.
    pass
