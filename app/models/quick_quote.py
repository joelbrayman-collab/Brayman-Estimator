"""V2-027 quick quote: a short priced quote for a small job (say a $450 electrical or plumbing repair) that needs no
construction Project. An accepted quote becomes exactly one service call, once, carrying everything across."""
from __future__ import annotations

from datetime import datetime

from app import db

QQ_DRAFT, QQ_SENT, QQ_ACCEPTED, QQ_DECLINED, QQ_CONVERTED = "DRAFT", "SENT", "ACCEPTED", "DECLINED", "CONVERTED"
QQ_STATUSES = (QQ_DRAFT, QQ_SENT, QQ_ACCEPTED, QQ_DECLINED, QQ_CONVERTED)
QQ_LABELS = {QQ_DRAFT: "Draft", QQ_SENT: "Sent to customer", QQ_ACCEPTED: "Accepted", QQ_DECLINED: "Declined",
             QQ_CONVERTED: "Now a service call"}


class QuickQuote(db.Model):
    __tablename__ = "quick_quotes"
    __table_args__ = (
        db.UniqueConstraint("organization_id", "number", name="uq_quick_quotes_number"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_quick_quotes_token"),
        db.UniqueConstraint("organization_id", "work_order_id", name="uq_quick_quotes_work_order"),
        db.CheckConstraint("status IN ('DRAFT', 'SENT', 'ACCEPTED', 'DECLINED', 'CONVERTED')", name="ck_quick_quotes_status"),
        db.CheckConstraint("(status = 'CONVERTED') = (work_order_id IS NOT NULL)", name="ck_quick_quotes_converted_pair"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False,
                                index=True)
    number = db.Column(db.String(30), nullable=False)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False)
    location_id = db.Column(db.Integer, db.ForeignKey("client_locations.id", ondelete="RESTRICT"), nullable=False)
    contact_id = db.Column(db.Integer, db.ForeignKey("client_contacts.id", ondelete="RESTRICT"), nullable=True)
    summary = db.Column(db.String(300), nullable=False)
    details = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(12), nullable=False, default=QQ_DRAFT)
    tax_percent = db.Column(db.Numeric(6, 3), nullable=False)
    accepted_by_name = db.Column(db.String(160), nullable=True)
    accepted_how = db.Column(db.String(300), nullable=True)
    accepted_at = db.Column(db.DateTime, nullable=True)
    decline_reason = db.Column(db.String(300), nullable=True)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=True)
    # The exact quote the customer sees: frozen when it is sent, so the page, the PDF and the acceptance cover the same
    # bytes. Changing a sent quote clears this and the old links.
    issued_json = db.Column(db.Text, nullable=True)
    issued_sha256 = db.Column(db.String(64), nullable=True)
    issued_at = db.Column(db.DateTime, nullable=True)
    accepted_method = db.Column(db.String(12), nullable=True)  # LINK (customer, typed name) or OFFICE (recorded by staff)
    accepted_sha256 = db.Column(db.String(64), nullable=True)
    submission_token = db.Column(db.String(64), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    client = db.relationship("Client")
    location = db.relationship("ClientLocation")
    contact = db.relationship("ClientContact")
    lines = db.relationship("QuickQuoteLine", order_by="QuickQuoteLine.position", cascade="all, delete-orphan")

    @property
    def status_label(self) -> str:
        return QQ_LABELS.get(self.status, self.status)


class QuickQuoteLine(db.Model):
    __tablename__ = "quick_quote_lines"
    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(db.Integer, db.ForeignKey("quick_quotes.id", ondelete="CASCADE"), nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False)
    description = db.Column(db.String(300), nullable=False)
    quantity = db.Column(db.Numeric(10, 2), nullable=False)
    unit_price = db.Column(db.Numeric(14, 2), nullable=False)


class QuickQuoteLink(db.Model):
    """The customer's review link: a lookup key and a hashed secret (the secret is shown once)."""
    __tablename__ = "quick_quote_links"
    id = db.Column(db.Integer, primary_key=True)
    quote_id = db.Column(db.Integer, db.ForeignKey("quick_quotes.id", ondelete="RESTRICT"), nullable=False, index=True)
    lookup_key = db.Column(db.String(40), nullable=False, unique=True)
    secret_sha256 = db.Column(db.String(64), nullable=False)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    revoked_at = db.Column(db.DateTime, nullable=True)
    last_viewed_at = db.Column(db.DateTime, nullable=True)

    quote = db.relationship("QuickQuote")
