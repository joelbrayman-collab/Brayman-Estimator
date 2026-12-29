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
    STATUS_CANCELLED,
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


_CLOSED = ("DECLINED", "VOIDED", "EXPIRED")


def _signing_request(row):
    from app.models.signing import SigningRequest

    return db.session.get(SigningRequest, row.signing_request_id)


CHANGED_REASON = "The estimate changed after this was sent, so this approval was set aside."


def close_if_changed(request) -> bool:
    """If this open estimate approval was sent for figures that have since changed, close it now (system void) so its link
    cannot be used and the office sees the plain "changed" message. Returns True when it closed it."""
    from app.services.signing import void_for_system

    row = EstimateApprovalRequest.query.filter_by(signing_request_id=request.id, status=STATUS_SENT).first()
    if row is None or request.status not in ("CREATED", "APPROVED_FOR_SIGNATURE", "SENT"):
        return False
    if not _changed_since_sent(row, row.estimate_version):
        return False
    if not void_for_system(request, reason=CHANGED_REASON, identifier="estimate-changed"):
        return False
    row.status = STATUS_CANCELLED
    db.session.commit()
    return True


def reconcile_row(row) -> EstimateApprovalRequest:
    """Bring one SENT row in line with its signing request (27 Dec 2026).

    The row used to stay SENT when the reviewer declined, the office voided the link or the link ran out, so the office
    saw "Waiting" for ever and could not send a fresh request. A declined, voided or expired request now closes the row
    (CANCELLED; the row, the signing request and its events are kept as history, and ``outcome`` says which it was). A
    request that is executed but whose sign-off did not finish is finished here, once (the step is idempotent). Safe
    to call at any time and any number of times; it never revives a link.
    """
    if row.status != STATUS_SENT:
        return row
    request = _signing_request(row)
    if request is None:
        return row
    if request.status == "EXECUTED":
        return on_internal_approval_executed(request) or row
    if request.status in ("CREATED", "APPROVED_FOR_SIGNATURE", "SENT") and close_if_changed(request):
        return row
    if request.status not in _CLOSED and request.status in ("SENT", "APPROVED_FOR_SIGNATURE"):
        expires = request.expires_at
        if expires is not None and expires <= datetime.utcnow():
            from app.models.signing import ACTOR_SYSTEM
            from app.services.signing import _expire_request_once

            _expire_request_once(request, now=datetime.utcnow(), actor_kind=ACTOR_SYSTEM,
                                 actor_identifier="estimate-approval-reconcile")
            db.session.commit()
    if request.status in _CLOSED:
        row.status = STATUS_CANCELLED
        db.session.commit()
    return row


def reconcile(version) -> None:
    """Reconcile every SENT request of this estimate version (and so any existing stuck row)."""
    for row in EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id, status=STATUS_SENT).all():
        try:
            reconcile_row(row)
        except Exception:  # noqa: BLE001 - the page and the send still work; the row is looked at again next time
            db.session.rollback()
            log.exception("Estimate approval %s: could not be reconciled", row.id)


def on_internal_approval_closed(request) -> Optional[EstimateApprovalRequest]:
    """Called when an internal approval is declined or voided: close the estimate's request at once."""
    row = EstimateApprovalRequest.query.filter_by(signing_request_id=request.id).first()
    if row is None:
        return None
    return reconcile_row(row)


def pending_request(version) -> Optional[EstimateApprovalRequest]:
    reconcile(version)
    return (EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id, status=STATUS_SENT)
            .order_by(EstimateApprovalRequest.id.desc()).first())


def withdraw_request_id(row, user):
    """The signing request id the office may withdraw (void) for this pending review, or None. Only someone who may manage
    that internal approval (the same rule as sending it) is offered the control (27 Dec 2026)."""
    if row is None or row.status != STATUS_SENT:
        return None
    from app.services.internal_approval import may_manage

    request = _signing_request(row)
    if request is None or request.status in ("DECLINED", "VOIDED", "EXPIRED", "EXECUTED", "SIGNED"):
        return None
    try:
        return request.id if may_manage(user, request) else None
    except Exception:  # noqa: BLE001 - no control rather than a broken page
        return None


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


def _changed_since_sent(row, version) -> bool:
    """True when the figures the reviewer approved (the frozen P&L) are no longer the version's figures."""
    from app.models.internal_summary import InternalSummaryRevision
    from app.services import internal_approval as IA
    from app.services import internal_financial_summary as IFS

    revision = db.session.get(InternalSummaryRevision, row.revision_id)
    if revision is None or revision.estimate_version_id != version.id:
        return True
    # The company's own pricing rules, not whatever the current request happens to resolve (a page read and a reviewer's link
    # saw different markups and wrongly called an unchanged estimate changed).
    data = IFS.data_for(version, organization_id=_organization_id(version))
    # frozen either with the crew detail (as built) or in the crew-total variant, depending on who sent it
    return revision.figures_sha256 not in (IA._figures(data), IA._figures(dict(data, employee_detail=False)))


def outcome(version) -> Optional[dict]:
    """How the latest request for this version ended, for the office: {"state", "name", "when"} or None.

    state is "waiting", "approved", "declined", "voided", "expired" or "changed" (set aside because the estimate changed
    after it was sent). Older requests stay as history; only the latest speaks."""
    reconcile(version)
    last = (EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id)
            .order_by(EstimateApprovalRequest.id.desc()).first())
    if last is None:
        return None
    if last.status == STATUS_SENT:
        state, when = "waiting", last.created_at
    elif last.status == STATUS_APPROVED:
        state, when = "approved", last.approved_at
    else:
        request = _signing_request(last)
        status = (request.status if request is not None else "").upper()
        if status == "DECLINED":
            state, when = "declined", request.declined_at
        elif status == "VOIDED" and (request.void_reason or "") == CHANGED_REASON:
            state, when = "changed", request.voided_at
        elif status == "VOIDED":
            state, when = "voided", request.voided_at
        elif status == "EXPIRED":
            state, when = "expired", request.expires_at
        else:
            state, when = "changed", last.created_at
    return {"state": state, "name": last.reviewer_name, "when": when, "row": last}


def changed_after_sent(version) -> bool:
    """The latest request for this version was set aside because the estimate changed after it was sent."""
    found = outcome(version)
    return found is not None and found["state"] == "changed"


def on_internal_approval_executed(request) -> Optional[EstimateApprovalRequest]:
    """Called once the approver's CaliSIGN approval is executed. If it belongs to an estimate sent for approval, sign
    the estimate off as the approver (locks the pricing, builds the proposal) and alert the office. Idempotent."""
    from app.services.proposal_acceptance import ProposalAcceptanceError, sign_off_estimate

    row = EstimateApprovalRequest.query.filter_by(signing_request_id=request.id).first()
    if row is None or row.status != STATUS_SENT:
        return row
    version = row.estimate_version
    if _changed_since_sent(row, version):
        # The reviewer approved the figures they were sent. The estimate has changed since, so signing it off now would
        # lock a price nobody approved. Nothing is signed off or built; the office sends the new figures again.
        row.status = STATUS_CANCELLED
        db.session.commit()
        log.warning("Estimate approval %s: the estimate changed after it was sent; not signed off", row.id)
        return row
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
