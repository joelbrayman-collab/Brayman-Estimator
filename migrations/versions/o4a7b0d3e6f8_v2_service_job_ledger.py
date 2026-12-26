"""V2 service-call job ledger: field time/parts/photos, invoice and payments on the service call (additive, 3 new tables)

Revision ID: o4a7b0d3e6f8
Revises: n3f6a9c2d5e7
Create Date: 2026-12-26
"""

from alembic import op
import sqlalchemy as sa

revision = "o4a7b0d3e6f8"
down_revision = "n3f6a9c2d5e7"
branch_labels = None
depends_on = None


def _in(values):
    return ", ".join(f"'{v}'" for v in values)


def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())
    if "service_work_orders" not in existing:
        return
    if "service_job_entries" not in existing:
        op.create_table(
            "service_job_entries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("kind", sa.String(10), nullable=False),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column("entered_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("entered_by_name", sa.String(160), nullable=False),
            sa.Column("work_date", sa.Date(), nullable=False),
            sa.Column("hours", sa.Numeric(8, 2), nullable=True),
            sa.Column("description", sa.String(300), nullable=False),
            sa.Column("quantity", sa.Numeric(10, 2), nullable=True),
            sa.Column("unit_cost", sa.Numeric(14, 2), nullable=True),
            sa.Column("unit_price", sa.Numeric(14, 2), nullable=True),
            sa.Column("photo_mime", sa.String(40), nullable=True),
            sa.Column("photo_sha256", sa.String(64), nullable=True),
            sa.Column("photo_data", sa.LargeBinary(), nullable=True),
            sa.Column("submission_token", sa.String(64), nullable=True),
            sa.Column("reviewed_by_name", sa.String(160), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(), nullable=True),
            sa.Column("review_note", sa.String(300), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint(f"kind IN ({_in(('TIME', 'PART', 'PHOTO'))})", name="ck_service_job_entries_kind"),
            sa.CheckConstraint(f"status IN ({_in(('SUBMITTED', 'APPROVED', 'REJECTED'))})", name="ck_service_job_entries_status"),
            sa.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_entries_token"),
        )
        op.create_index("ix_service_job_entries_order", "service_job_entries", ["organization_id", "work_order_id", "kind"])
    if "service_job_invoices" not in existing:
        op.create_table(
            "service_job_invoices",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("work_order_id", sa.Integer(), sa.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("number", sa.String(30), nullable=False),
            sa.Column("status", sa.String(8), nullable=False),
            sa.Column("basis", sa.String(20), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("subtotal", sa.Numeric(14, 2), nullable=False),
            sa.Column("tax_percent", sa.Numeric(6, 3), nullable=False),
            sa.Column("tax_amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("total", sa.Numeric(14, 2), nullable=False),
            sa.Column("amount_paid", sa.Numeric(14, 2), nullable=False),
            sa.Column("billed_to_name", sa.String(160), nullable=True),
            sa.Column("billed_to_email", sa.String(200), nullable=True),
            sa.Column("created_by_name", sa.String(160), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("void_reason", sa.String(300), nullable=True),
            sa.CheckConstraint(f"status IN ({_in(('SENT', 'PAID', 'VOID'))})", name="ck_service_job_invoices_status"),
            sa.UniqueConstraint("organization_id", "number", name="uq_service_job_invoices_number"),
        )
        op.create_index("ix_service_job_invoices_work_order_id", "service_job_invoices", ["work_order_id"])
    if "service_job_payments" not in existing:
        op.create_table(
            "service_job_payments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.String(50), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("service_job_invoices.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("amount", sa.Numeric(14, 2), nullable=False),
            sa.Column("method", sa.String(12), nullable=False),
            sa.Column("received_on", sa.Date(), nullable=False),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("note", sa.String(300), nullable=True),
            sa.Column("submission_token", sa.String(64), nullable=True),
            sa.Column("recorded_by_name", sa.String(160), nullable=False),
            sa.Column("reversed_by_name", sa.String(160), nullable=True),
            sa.Column("reversed_reason", sa.String(300), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.CheckConstraint(f"method IN ({_in(('E_TRANSFER', 'CHEQUE', 'CARD', 'CASH', 'OTHER'))})", name="ck_service_job_payments_method"),
            sa.CheckConstraint("amount > 0", name="ck_service_job_payments_positive"),
            sa.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_payments_token"),
        )
        op.create_index("ix_service_job_payments_invoice_id", "service_job_payments", ["invoice_id"])


def downgrade():
    pass  # additive tables are left in place
