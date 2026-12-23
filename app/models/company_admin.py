"""V2 M1: company lifecycle audit trail, customer contacts and customer locations."""
from datetime import datetime

from app import db

LIFECYCLE_ACTIVE = "ACTIVE"
LIFECYCLE_SUSPENDED = "SUSPENDED"
LIFECYCLE_ARCHIVED = "ARCHIVED"
LIFECYCLE_STATUSES = (LIFECYCLE_ACTIVE, LIFECYCLE_SUSPENDED, LIFECYCLE_ARCHIVED)


class OrganizationLifecycleEvent(db.Model):
    """Append-only record of every company status change. Nothing is ever deleted when a company is suspended or archived."""

    __tablename__ = "organization_lifecycle_events"
    __table_args__ = (
        db.CheckConstraint(
            "from_status IN ('ACTIVE','SUSPENDED','ARCHIVED') AND to_status IN ('ACTIVE','SUSPENDED','ARCHIVED')",
            name="ck_organization_lifecycle_events_status",
        ),
        db.Index("ix_organization_lifecycle_events_org", "organization_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    from_status = db.Column(db.String(20), nullable=False)
    to_status = db.Column(db.String(20), nullable=False)
    reason = db.Column(db.String(500), nullable=True)
    changed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ClientContact(db.Model):
    """A person at a customer. The customer's own name/email/phone stay on Client untouched; contacts add people."""

    __tablename__ = "client_contacts"
    __table_args__ = (
        db.Index("ix_client_contacts_org", "organization_id"),
        db.Index("ix_client_contacts_client", "client_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    role_title = db.Column(db.String(120), nullable=True)
    email = db.Column(db.String(150), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = db.relationship("Client")


class ClientLocation(db.Model):
    """A billing, service or site address of a customer (a customer may have several)."""

    __tablename__ = "client_locations"
    __table_args__ = (
        db.Index("ix_client_locations_org", "organization_id"),
        db.Index("ix_client_locations_client", "client_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id", ondelete="RESTRICT"), nullable=False)
    label = db.Column(db.String(120), nullable=False)
    street_address = db.Column(db.String(255), nullable=True)
    unit = db.Column(db.String(60), nullable=True)
    city = db.Column(db.String(160), nullable=True)
    province_state = db.Column(db.String(120), nullable=True)
    postal_code = db.Column(db.String(20), nullable=True)
    country = db.Column(db.String(120), nullable=True)
    is_billing = db.Column(db.Boolean, nullable=False, default=False)
    is_service = db.Column(db.Boolean, nullable=False, default=False)
    access_notes = db.Column(db.Text, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = db.relationship("Client")
