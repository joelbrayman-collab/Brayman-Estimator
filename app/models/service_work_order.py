"""V2 M3-A: service work orders (V2-058), quick jobs (V2-056) and urgent dispatch (V2-059).

A service call is its own job record: it never needs a construction Project. It belongs to one company, one customer
and one customer location, and keeps an append-only history of every change of state."""
from __future__ import annotations

from datetime import datetime

from app import db

SWO_OPEN = "OPEN"
SWO_SCHEDULED = "SCHEDULED"
SWO_IN_PROGRESS = "IN_PROGRESS"
SWO_AWAITING_APPROVAL = "AWAITING_APPROVAL"
SWO_CONFIRMED = "CONFIRMED"
SWO_COMPLETED = "COMPLETED"
SWO_CANCELLED = "CANCELLED"
SWO_STATUSES = (SWO_OPEN, SWO_SCHEDULED, SWO_IN_PROGRESS, SWO_AWAITING_APPROVAL, SWO_CONFIRMED, SWO_COMPLETED,
                SWO_CANCELLED)
SWO_STATUS_LABELS = {SWO_OPEN: "Open", SWO_SCHEDULED: "Scheduled", SWO_IN_PROGRESS: "In progress",
                     SWO_AWAITING_APPROVAL: "Waiting for customer", SWO_CONFIRMED: "Customer confirmed",
                     SWO_COMPLETED: "Completed", SWO_CANCELLED: "Cancelled"}
PRICING_FLAT = "FLAT_RATE"
PRICING_TM = "TIME_MATERIALS"
PRICING_MODES = (PRICING_FLAT, PRICING_TM)
URGENCIES = ("NORMAL", "URGENT")


def _in(values):
    return ", ".join(f"'{v}'" for v in values)


class ServiceWorkOrder(db.Model):
    __tablename__ = "service_work_orders"
    __table_args__ = (
        db.UniqueConstraint("organization_id", "number", name="uq_service_work_orders_number"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_service_work_orders_token"),
        db.CheckConstraint(f"status IN ({_in(SWO_STATUSES)})", name="ck_service_work_orders_status"),
        db.CheckConstraint(f"urgency IN ({_in(URGENCIES)})", name="ck_service_work_orders_urgency"),
        db.CheckConstraint(f"pricing_mode IS NULL OR pricing_mode IN ({_in(PRICING_MODES)})",
                           name="ck_service_work_orders_pricing"),
        db.CheckConstraint("(status = 'CANCELLED') = (cancel_reason IS NOT NULL)", name="ck_service_work_orders_cancel_pair"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False,
                                index=True)
    number = db.Column(db.String(30), nullable=False)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False, index=True)
    location_id = db.Column(db.Integer, db.ForeignKey("client_locations.id", ondelete="RESTRICT"), nullable=False,
                            index=True)
    contact_id = db.Column(db.Integer, db.ForeignKey("client_contacts.id", ondelete="RESTRICT"), nullable=True)
    summary = db.Column(db.String(300), nullable=False)
    details = db.Column(db.Text, nullable=False, default="")
    urgency = db.Column(db.String(10), nullable=False, default="NORMAL")
    status = db.Column(db.String(20), nullable=False, default=SWO_OPEN)
    pricing_mode = db.Column(db.String(20), nullable=True)
    flat_rate_amount = db.Column(db.Numeric(14, 2), nullable=True)
    scheduled_start = db.Column(db.DateTime, nullable=True)
    assigned_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assigned_name = db.Column(db.String(160), nullable=True)
    cancel_reason = db.Column(db.String(500), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    # The form's one-time token: the same submit replayed (double tap, retry, back-and-resubmit) finds this call
    # instead of making a second one. NULL for calls made without a form; a fresh form is a fresh token.
    submission_token = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = db.relationship("Client")
    location = db.relationship("ClientLocation")
    contact = db.relationship("ClientContact")

    @property
    def status_label(self) -> str:
        return SWO_STATUS_LABELS.get(self.status, self.status)


class ServiceWorkOrderEvent(db.Model):
    """Append-only history: who did what to a service call, and when."""
    __tablename__ = "service_work_order_events"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False,
                                index=True)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=False,
                              index=True)
    action = db.Column(db.String(60), nullable=False)
    from_status = db.Column(db.String(20), nullable=True)
    to_status = db.Column(db.String(20), nullable=True)
    note = db.Column(db.String(500), nullable=True)
    actor_name = db.Column(db.String(160), nullable=False)
    occurred_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
