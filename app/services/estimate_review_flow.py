"""Email an estimate to the company's owner / contractor for approval (Joel, 22 Dec 2026).

The office completes the pricing, then one button emails the reviewer (Ben on Brayman's instance) the estimate with its
project P&L attached. The reviewer approves on CaliSIGN. That approval signs the estimate off as them, which locks the
pricing and builds the proposal automatically, and the office is alerted that a proposal is waiting for review. The
proposal goes to the client only after that review (the existing proposal "Send to Client" flow).

Nothing here changes any price: the figures the reviewer approves are the frozen Internal Project Financial Summary
(the P&L) of the estimate version as priced.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from app import db
from app.models.estimate_approval_request import (
    STATUS_APPROVED,
    STATUS_SENT,
    EstimateApprovalRequest,
)
from app.models.internal_summary import (
    DOCUMENT_TYPE_FINANCIAL_SUMMARY,
    ORIGIN_FROZEN,
    InternalSummaryRevision,
)

log = logging.getLogger(__name__)


class EstimateReviewError(Exception):
    """The step cannot be done; the text says why, in words."""


def _organization_id(version) -> str:
    return version.estimate.project.organization_id


def pending_request(version) -> Optional[EstimateApprovalRequest]:
    return (EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id, status=STATUS_SENT)
            .order_by(EstimateApprovalRequest.id.desc()).first())


def reviewer_options(version, user):
    """(candidates, default) the office can send this estimate to: active office members, never the sender."""
    from app.services import proposal_review_flow as RF

    candidates = RF.reviewer_candidates(_organization_id(version), exclude_user_id=getattr(user, "id", None))
    return candidates, RF.default_reviewer(candidates)


def can_send(version, user) -> tuple:
    """(True, "") when this estimate may be emailed for approval now, else (False, the plain reason)."""
    from app.services.estimate_approval import is_approved
    from app.services.financial_access import can_issue_customer_estimate
    from app.services.proposal_acceptance import estimate_sign_off_blockers

    if version.status in ("Rejected", "Superseded"):
        return False, f"A {version.status.lower()} estimate cannot be sent for approval."
    if version.signed_off_at is not None or is_approved(version):
        return False, "This estimate is already approved."
    if not can_issue_customer_estimate(user, _organization_id(version)):
        return False, "Only an office member can email an estimate for approval."
    blockers = estimate_sign_off_blockers(version)
    if blockers:
        return False, "Finish the pricing first. " + " ".join(blockers)
    return True, ""


def _revision_for(version, user) -> InternalSummaryRevision:
    """The frozen P&L (Internal Project Financial Summary) of this version: the latest one when nothing changed since,
    otherwise a new REV. Never reuses a REV of another version."""
    from app.services import internal_approval as IA

    try:
        return IA.freeze_revision(version, user=user)
    except IA.InternalApprovalError as exc:
        latest = (InternalSummaryRevision.query
                  .filter_by(estimate_id=version.estimate_id, origin=ORIGIN_FROZEN,
                             document_type=DOCUMENT_TYPE_FINANCIAL_SUMMARY)
                  .order_by(InternalSummaryRevision.revision_number.desc()).first())
        if latest is not None and latest.estimate_version_id == version.id and "Nothing changed" in str(exc):
            db.session.rollback()
            return latest
        raise


def send_for_approval(version, *, user, reviewer_email: str):
    """Freeze the P&L if needed and email the chosen reviewer the CaliSIGN approval link with the P&L attached.
    Returns (request_row, reviewer)."""
    from app.services import internal_approval as IA

    ok, why = can_send(version, user)
    if not ok:
        raise EstimateReviewError(why)
    if pending_request(version) is not None:
        raise EstimateReviewError("This estimate is already out for approval. Use the signing panel to resend the link.")
    candidates, _default = reviewer_options(version, user)
    reviewer = {c.email: c for c in candidates}.get((reviewer_email or "").strip().lower())
    if reviewer is None:
        raise EstimateReviewError("Choose the approver from your company's office team.")
    try:
        revision = _revision_for(version, user)
        if any(r.status in IA._ACTIVE for r in IA.requests_for(revision)):
            raise EstimateReviewError("This estimate's P&L is already out for approval.")
        from flask import g

        g.estimate_approval_email = True  # tells the invitation email it is the estimate approval (P&L attached)
        try:
            issue = IA.send_for_internal_approval(revision, user=user, approver_name=reviewer.name,
                                                  approver_email=reviewer.email)
        finally:
            g.estimate_approval_email = False
    except IA.InternalApprovalError as exc:
        db.session.rollback()
        raise EstimateReviewError(str(exc)) from exc
    row = EstimateApprovalRequest(
        organization_id=_organization_id(version), project_id=version.estimate.project_id,
        estimate_id=version.estimate_id, estimate_version_id=version.id, revision_id=revision.id,
        signing_request_id=issue.request.id, reviewer_name=reviewer.name, reviewer_email=reviewer.email,
        status=STATUS_SENT, created_by_user_id=getattr(user, "id", None))
    db.session.add(row)
    db.session.commit()
    return row, reviewer


def _approver_user(request, organization_id: str):
    """The signed-in-capable office member whose approval this is: matched on the invited email."""
    from app.models import User, UserMembership

    participant = next((p for p in request.participants if p.role == "APPROVER"), None)
    email = ((participant.invited_email if participant else "") or "").strip().lower()
    if not email:
        return None, ""
    user = (db.session.query(User).join(UserMembership, UserMembership.user_id == User.id)
            .filter(UserMembership.organization_id == organization_id, UserMembership.is_active.is_(True),
                    db.func.lower(User.email) == email).first())
    signer = (participant.confirmed_signer_name or participant.invited_name or "").strip()
    return user, signer


def on_internal_approval_executed(request) -> Optional[EstimateApprovalRequest]:
    """Called once the approver's CaliSIGN approval is executed. If it belongs to an estimate sent for approval, sign
    the estimate off as the approver (locks the pricing, builds the proposal) and alert the office. Idempotent."""
    from app.services.proposal_acceptance import ProposalAcceptanceError, sign_off_estimate

    row = EstimateApprovalRequest.query.filter_by(signing_request_id=request.id).first()
    if row is None or row.status != STATUS_SENT:
        return row
    version = row.estimate_version
    user, signer = _approver_user(request, row.organization_id)
    if user is None:
        log.error("Estimate approval %s: no active office member for the approver email", row.id)
        return row
    try:
        if version.signed_off_at is None:
            proposal = sign_off_estimate(version, user=user)
        else:
            from app.models import Proposal

            proposal = (Proposal.query.filter_by(estimate_version_id=version.id)
                        .order_by(Proposal.id.desc()).first())
    except ProposalAcceptanceError:
        db.session.rollback()
        log.exception("Estimate approval %s: sign-off after approval failed", row.id)
        return row
    row = db.session.get(EstimateApprovalRequest, row.id)
    row.status = STATUS_APPROVED
    row.approved_at = datetime.utcnow()
    row.approved_by_name = (signer or getattr(user, "display_name", "") or user.email)[:160]
    row.proposal_id = getattr(proposal, "id", None)
    db.session.commit()
    send_proposal_awaiting_alert(row, proposal)
    return row


def send_proposal_awaiting_alert(row, proposal) -> list:
    """Email Ben and Joel that the proposal is built and waiting for review. Once per request; never raises."""
    try:
        from flask import url_for

        from app.models.organization import Organization
        from app.models.transactional_message import TEMPLATE_PROPOSAL_AWAITING_APPROVAL, TransactionalMessage
        from app.services.signing_mail import public_signing_url, signing_alert_recipients
        from app.services.transactional_email import send_transactional_message

        existing = TransactionalMessage.query.filter_by(
            template_id=TEMPLATE_PROPOSAL_AWAITING_APPROVAL, related_type="estimate_approval_request",
            related_id=str(row.id)).first()
        if existing is not None or proposal is None:
            return []
        org = db.session.get(Organization, row.organization_id)
        variables = {
            "organization_id": row.organization_id,
            "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None)
                                  or "Brayman Construction"),
            "approver_name": row.approved_by_name or row.reviewer_name,
            "project_name": (proposal.project_name or "").strip(),
            "proposal_number": (proposal.proposal_number or "").strip(),
            "total_display": (f"${float(proposal.total):,.2f}" if proposal.total is not None else ""),
            "asset_base": public_signing_url("/static/branding/"),
            "proposal_url": public_signing_url(url_for("proposals.view_proposal", id=proposal.id)),
        }
        sent = []
        for recipient in signing_alert_recipients(row.organization_id):
            try:
                message = send_transactional_message(
                    TEMPLATE_PROPOSAL_AWAITING_APPROVAL, recipient, variables=variables,
                    related_type="estimate_approval_request", related_id=row.id)
                if message is not None:
                    sent.append(message)
            except Exception:  # noqa: BLE001 - the others still get it
                continue
        return sent
    except Exception:  # noqa: BLE001
        log.exception("Proposal-awaiting alert not sent for estimate approval %s", getattr(row, "id", None))
        return []
