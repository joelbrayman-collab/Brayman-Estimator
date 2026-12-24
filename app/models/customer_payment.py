"""V2 M2-A: customer payments (V2-083) and structured payment schedules (V2-050) with holdbacks (V2-085).

Money is Numeric(14,2). A payment is never edited or deleted: a mistake is reversed with a reason, which keeps the
original row and writes the reversal beside it. Every row carries its company; services refuse another company's rows.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app import db

PAYMENT_METHODS = ("CHEQUE", "E_TRANSFER", "CASH", "CARD", "EFT", "OTHER")
PAYMENT_METHOD_LABELS = {"CHEQUE": "Cheque", "E_TRANSFER": "Interac e-Transfer", "CASH": "Cash", "CARD": "Card",
                         "EFT": "Bank transfer", "OTHER": "Other"}
MILESTONE_BASIS = ("PERCENT", "FIXED")
MILESTONE_STATES = ("PLANNED", "INVOICED", "CANCELLED")


def _in(values):
    return ", ".join(f"'{v}'" for v in values)


class CustomerPayment(db.Model):
    __tablename__ = "customer_payments"
    __table_args__ = (
        db.CheckConstraint(f"method IN ({_in(PAYMENT_METHODS)})", name="ck_customer_payments_method"),
        db.CheckConstraint("amount > 0", name="ck_customer_payments_amount_positive"),
        db.CheckConstraint("(reversed_at IS NULL) = (reversal_reason IS NULL)", name="ck_customer_payments_reversal_pair"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False,
                                index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("customer_invoices.id", ondelete="RESTRICT"), nullable=False,
                           index=True)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    method = db.Column(db.String(20), nullable=False)
    received_on = db.Column(db.Date, nullable=False)
    reference = db.Column(db.String(120), nullable=False, default="")
    note = db.Column(db.Text, nullable=False, default="")
    recorded_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    recorded_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    reversed_at = db.Column(db.DateTime, nullable=True)
    reversed_by_name = db.Column(db.String(160), nullable=True)
    reversal_reason = db.Column(db.String(500), nullable=True)

    invoice = db.relationship("CustomerInvoice")

    @property
    def is_reversed(self) -> bool:
        return self.reversed_at is not None

    @property
    def method_label(self) -> str:
        return PAYMENT_METHOD_LABELS.get(self.method, self.method)


class PaymentMilestone(db.Model):
    """One step of a contract's payment schedule. Percent steps are of the contract subtotal before tax."""
    __tablename__ = "payment_milestones"
    __table_args__ = (
        db.UniqueConstraint("organization_id", "proposal_id", "position", name="uq_payment_milestones_position"),
        db.CheckConstraint(f"basis IN ({_in(MILESTONE_BASIS)})", name="ck_payment_milestones_basis"),
        db.CheckConstraint(f"state IN ({_in(MILESTONE_STATES)})", name="ck_payment_milestones_state"),
        db.CheckConstraint("value > 0", name="ck_payment_milestones_value_positive"),
        db.CheckConstraint("holdback_percent >= 0 AND holdback_percent <= 100", name="ck_payment_milestones_holdback"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False,
                                index=True)
    proposal_id = db.Column(db.Integer, db.ForeignKey("proposals.id", ondelete="RESTRICT"), nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)
    label = db.Column(db.String(160), nullable=False)
    basis = db.Column(db.String(10), nullable=False)
    value = db.Column(db.Numeric(14, 3), nullable=False)
    holdback_percent = db.Column(db.Numeric(6, 3), nullable=False, default=Decimal("0"))
    state = db.Column(db.String(12), nullable=False, default="PLANNED")
    invoice_id = db.Column(db.Integer, db.ForeignKey("customer_invoices.id", ondelete="RESTRICT"), nullable=True,
                           index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
