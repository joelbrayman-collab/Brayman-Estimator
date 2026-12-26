"""V2-095 warranty register: what the contractor promised on a finished job and what was claimed against it."""
from __future__ import annotations

from datetime import datetime

from app import db

WARRANTY_KINDS = ("WORKMANSHIP", "MATERIAL", "EQUIPMENT", "OTHER")
KIND_LABELS = {"WORKMANSHIP": "Workmanship", "MATERIAL": "Material", "EQUIPMENT": "Equipment", "OTHER": "Other"}


class ProjectWarranty(db.Model):
    __tablename__ = "project_warranties"
    __table_args__ = (
        db.CheckConstraint("kind IN ('WORKMANSHIP', 'MATERIAL', 'EQUIPMENT', 'OTHER')", name="ck_project_warranties_kind"),
        db.CheckConstraint("term_months > 0", name="ck_project_warranties_term"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_project_warranties_token"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True)
    kind = db.Column(db.String(12), nullable=False)
    description = db.Column(db.String(300), nullable=False)
    provider = db.Column(db.String(160), nullable=True)  # the manufacturer or supplier standing behind it, if not the contractor
    term_months = db.Column(db.Integer, nullable=False)
    starts_on = db.Column(db.Date, nullable=False)
    expires_on = db.Column(db.Date, nullable=False)
    terms = db.Column(db.Text, nullable=False, default="")
    submission_token = db.Column(db.String(64), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    project = db.relationship("Project")


class WarrantyCallback(db.Model):
    __tablename__ = "warranty_callbacks"
    __table_args__ = (
        db.CheckConstraint("status IN ('OPEN', 'RESOLVED')", name="ck_warranty_callbacks_status"),
        db.CheckConstraint("(status = 'RESOLVED') = (resolved_on IS NOT NULL)", name="ck_warranty_callbacks_resolved_pair"),
        db.UniqueConstraint("organization_id", "submission_token", name="uq_warranty_callbacks_token"),
    )
    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False, index=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False, index=True)
    warranty_id = db.Column(db.Integer, db.ForeignKey("project_warranties.id", ondelete="RESTRICT"), nullable=True)
    work_order_id = db.Column(db.Integer, db.ForeignKey("service_work_orders.id", ondelete="RESTRICT"), nullable=True)
    reported_on = db.Column(db.Date, nullable=False)
    description = db.Column(db.String(500), nullable=False)
    outside_warranty = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(10), nullable=False, default="OPEN")
    resolved_on = db.Column(db.Date, nullable=True)
    resolution = db.Column(db.String(500), nullable=True)
    submission_token = db.Column(db.String(64), nullable=True)
    created_by_name = db.Column(db.String(160), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    warranty = db.relationship("ProjectWarranty")
