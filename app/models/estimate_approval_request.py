"""An estimate sent to the company's reviewer (the contractor / owner) for approval (Joel, 22 Dec 2026).

The office finishes the pricing, then emails the reviewer (Ben) the estimate with its project P&L attached. The
reviewer's approval is a CaliSIGN internal approval of the frozen Internal Project Financial Summary; when it is
executed, the estimate is signed off as the reviewer (locking the pricing and building the proposal) and the office is
alerted that a proposal is awaiting approval. This row is what ties the signing request to that estimate version.
"""

from datetime import datetime

from app import db

STATUS_SENT = "SENT"
STATUS_APPROVED = "APPROVED"
STATUS_CANCELLED = "CANCELLED"
STATUSES = (STATUS_SENT, STATUS_APPROVED, STATUS_CANCELLED)


class EstimateApprovalRequest(db.Model):
    __tablename__ = "estimate_approval_requests"
    __table_args__ = (
        db.CheckConstraint("status IN ('SENT', 'APPROVED', 'CANCELLED')", name="ck_estimate_approval_requests_status"),
        db.Index("ix_estimate_approval_requests_version", "estimate_version_id"),
        db.Index("ix_estimate_approval_requests_signing", "signing_request_id"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False)
    estimate_id = db.Column(db.Integer, db.ForeignKey("estimates.id", ondelete="RESTRICT"), nullable=False)
    estimate_version_id = db.Column(db.Integer, db.ForeignKey("estimate_versions.id", ondelete="RESTRICT"),
                                    nullable=False)
    revision_id = db.Column(db.Integer, db.ForeignKey("internal_summary_revisions.id", ondelete="RESTRICT"),
                            nullable=False)
    signing_request_id = db.Column(db.Integer, db.ForeignKey("signing_requests.id", ondelete="RESTRICT"),
                                   nullable=False)
    reviewer_name = db.Column(db.String(150), nullable=False)
    reviewer_email = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(12), nullable=False, default=STATUS_SENT)
    proposal_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_name = db.Column(db.String(160), nullable=True)

    estimate_version = db.relationship("EstimateVersion", foreign_keys=[estimate_version_id])
