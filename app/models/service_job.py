"""V2 service-call job ledger: field time, parts and photos, the customer's invoice and its payments, all hanging off the
service call itself. A service call never needs a construction Project (no dummy project), so these tables point at
service_work_orders and nothing else. Money is Numeric(14,2); every row belongs to one company."""
from __future__ import annotations

from datetime import datetime

from app import db

KIND_TIME, KIND_PART, KIND_PHOTO = "TIME", "PART", "PHOTO"
ENTRY_KINDS = (KIND_TIME, KIND_PART, KIND_PHOTO)
ENTRY_SUBMITTED, ENTRY_APPROVED, ENTRY_REJECTED = "SUBMITTED", "APPROVED", "REJECTED"
ENTRY_STATUSES = (ENTRY_SUBMITTED, ENTRY_APPROVED, ENTRY_REJECTED)
INV_SENT, INV_PAID, INV_VOID = "SENT", "PAID", "VOID"
INV_STATUSES = (INV_SENT, INV_PAID, INV_VOID)
PAY_RECEIVED, PAY_REVERSED = "RECEIVED", "REVERSED"
PAY_METHODS = ("E_TRANSFER", "CHEQUE", "CARD", "CASH", "OTHER")


def _in(values):
    return ", ".join(f"'{v}'" for v in values)


class ServiceJobEntry(db.Model):
    __tablename__ = "service_job_entries"
    __table_args__ = (
        db.CheckConstraint(f"kind IN ({_in(ENTRY_KINDS)})", name="ck_service_job_entries_kind"),
        db.CheckConstraint(f"status IN ({_in(ENTRY_STATUSES)})", name="ck_service_job_entries_status"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_entries_token"),
        db.Index("ix_service_job_entries_order", "organization_id", "work_order_id", "kind"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False)
    kind = db.Column(db.String(10), nullable=False)
    status = db.Column(db.String(12), nullable=False, default=ENTRY_SUBMITTED)
    entered_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    entered_by_name = db.Column(db.String(160), nullable=False)
    work_date = db.Column(db.Date, nullable=False)
    hours = db.Column(db.Numeric(8, 2), nullable=True)
    description = db.Column(db.String(300), nullable=False, default="")
    quantity = db.Column(db.Numeric(10, 2), nullable=True)
    unit_cost = db.Column(db.Numeric(14, 2), nullable=True)
    unit_price = db.Column(db.Numeric(14, 2), nullable=True)
    photo_mime = db.Column(db.String(40), nullable=True)
    photo_sha256 = db.Column(db.String(64), nullable=True)
    photo_data = db.Column(db.LargeBinary, nullable=True)
    submission_token = db.Column(db.String(64), nullable=True)
    reviewed_by_name = db.Column(db.String(160), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    review_note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ServiceJobInvoice(db.Model):
    __tablename__ = "service_job_invoices"
    __table_args__ = (
        db.CheckConstraint(f"status IN ({_in(INV_STATUSES)})", name="ck_service_job_invoices_status"),
        db.UniqueConstraint("organization_id", "number", name="uq_service_job_invoices_number"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False,
                              index=True)
    number = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(8), nullable=False, default=INV_SENT)
    basis = db.Column(db.String(20), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    subtotal = db.Column(db.Numeric(14, 2), nullable=False)
    tax_percent = db.Column(db.Numeric(6, 3), nullable=False)
    tax_amount = db.Column(db.Numeric(14, 2), nullable=False)
    total = db.Column(db.Numeric(14, 2), nullable=False)
    amount_paid = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    billed_to_name = db.Column(db.String(160), nullable=True)
    billed_to_email = db.Column(db.String(200), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    void_reason = db.Column(db.String(300), nullable=True)


class ServiceJobPayment(db.Model):
    __tablename__ = "service_job_payments"
    __table_args__ = (
        db.CheckConstraint(f"method IN ({_in(PAY_METHODS)})", name="ck_service_job_payments_method"),
        db.CheckConstraint("amount > 0", name="ck_service_job_payments_positive"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_payments_token"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey("service_job_invoices.id", ondelete="RESTRICT"), nullable=False,
                           index=True)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    method = db.Column(db.String(12), nullable=False)
    received_on = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(10), nullable=False, default=PAY_RECEIVED)
    note = db.Column(db.String(300), nullable=True)
    submission_token = db.Column(db.String(64), nullable=True)
    recorded_by_name = db.Column(db.String(160), nullable=False)
    reversed_by_name = db.Column(db.String(160), nullable=True)
    reversed_reason = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


CH_PROPOSED, CH_APPROVED, CH_DECLINED = "PROPOSED", "APPROVED", "DECLINED"


class ServiceJobChange(db.Model):
    """Extra (or credited) work agreed after the call was priced. Billed on the call's one invoice once approved."""
    __tablename__ = "service_job_changes"
    __table_args__ = (
        db.CheckConstraint("status IN ('PROPOSED', 'APPROVED', 'DECLINED')", name="ck_service_job_changes_status"),
        db.UniqueConstraint("organization_id", "work_order_id", "number", name="uq_service_job_changes_number"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_service_job_changes_token"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False,
                              index=True)
    number = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(300), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)  # before tax; negative is a credit
    status = db.Column(db.String(10), nullable=False, default=CH_PROPOSED)
    decided_by_name = db.Column(db.String(160), nullable=True)
    decision_note = db.Column(db.String(300), nullable=True)
    decided_at = db.Column(db.DateTime, nullable=True)
    submission_token = db.Column(db.String(64), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
