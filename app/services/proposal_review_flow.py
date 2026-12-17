"""One-tap proposal flow (17 Dec 2026): "Send to <reviewer> for Review", then "Send to Client".

Wraps the existing, governed steps. It changes no approval rule:
* Review = freeze the customer estimate (if the current one is not already frozen) and send it to the reviewer for the
  existing CaliSIGN internal approval (internal_approval.send_for_internal_approval).
* Client = the existing send-to-client step (proposal_acceptance.send_proposal_to_client), offered once the reviewer's
  approval makes the customer estimate authorized for issue.

The reviewer is not hardcoded: it is an active office member of THIS company (PROPOSAL_REVIEWER_EMAIL, when set and a
member, is the default). Zero schema changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from flask import current_app

from app import db


@dataclass(frozen=True)
class Reviewer:
    user_id: int
    name: str
    email: str


def reviewer_candidates(organization_id: str, *, exclude_user_id: Optional[int] = None) -> list[Reviewer]:
    """Active office members of the company who may approve a customer estimate, never the person sending."""
    from app.models import User, UserMembership
    from app.services.access_domains import has_office_scheduling_authority

    rows = (db.session.query(User).join(UserMembership, UserMembership.user_id == User.id)
            .filter(UserMembership.organization_id == organization_id, UserMembership.is_active.is_(True))
            .order_by(User.display_name).all())
    out = []
    for user in rows:
        if exclude_user_id is not None and user.id == exclude_user_id:
            continue
        if not (user.email or "").strip():
            continue
        if not has_office_scheduling_authority(user, organization_id):
            continue
        out.append(Reviewer(user.id, (user.display_name or user.email).strip(), user.email.strip().lower()))
    return out


def default_reviewer(candidates: list[Reviewer]) -> Optional[Reviewer]:
    configured = str(current_app.config.get("PROPOSAL_REVIEWER_EMAIL") or "").strip().lower()
    for candidate in candidates:
        if configured and candidate.email == configured:
            return candidate
    return candidates[0] if candidates else None


class ReviewFlowError(Exception):
    """The step cannot be done; the text says why, in words."""


def send_for_review(proposal, *, user, reviewer_email: str):
    """Freeze the current customer estimate if needed and send it to the chosen reviewer for approval."""
    from app.services import internal_approval as IA

    org_id = proposal.estimate.project.organization_id if proposal.estimate and proposal.estimate.project else None
    org_id = org_id or getattr(user, "organization_id", None)
    candidates = {c.email: c for c in reviewer_candidates(org_id, exclude_user_id=getattr(user, "id", None))}
    reviewer = candidates.get((reviewer_email or "").strip().lower())
    if reviewer is None:
        raise ReviewFlowError("Choose a reviewer from your company's office team.")
    if proposal.status not in IA.CUSTOMER_ESTIMATE_FREEZABLE:
        raise ReviewFlowError("This proposal cannot be sent for review in its current status.")
    status = IA.customer_issue_status(proposal, fresh=True)
    if status.get("authorized"):
        raise ReviewFlowError("This proposal is already approved for the customer.")
    if status.get("state") == "awaiting":
        raise ReviewFlowError("It is already out for review. Use the signing panel below to resend the link.")
    revision = status.get("revision")
    if revision is None:
        revision = IA.freeze_customer_estimate(proposal, user=user)
    return IA.send_for_internal_approval(revision, user=user, approver_name=reviewer.name,
                                         approver_email=reviewer.email), reviewer
