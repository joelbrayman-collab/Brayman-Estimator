"""Tell the client their project start date (Joel, 21 Dec 2026).

Nothing goes to the client by itself. When a project the client has accepted gets a confirmed date on the schedule (or
the earliest confirmed date moves), the date waits for Ben to confirm and send it from the Confirm start date page, and
it stays in Outstanding Actions until he does. The branded email carries the date and the request to tell Brayman
Construction if anything changes; if an earlier date was already sent it says the date has changed.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Optional

from app import db
from app.services.email_delivery_state import STATUS_SENDING
from app.models.transactional_message import (
    STATUS_ACCEPTED, STATUS_FAILED_CONFIG, STATUS_LOCAL_CAPTURED, STATUS_SKIPPED_ALLOWLIST,
)

SUCCESSFUL_CONFIRMATIONS = (STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED)

RELATED_TYPE = "project_start_date"
_log = logging.getLogger(__name__)


def earliest_confirmed_start(project_id: int, organization_id: str) -> Optional[date]:
    from app.models.schedule import WorkScheduleItem

    row = (db.session.query(db.func.min(WorkScheduleItem.scheduled_start))
           .filter(WorkScheduleItem.project_id == project_id, WorkScheduleItem.organization_id == organization_id,
                   WorkScheduleItem.status == "ACTIVE", WorkScheduleItem.window_kind == "CONFIRMED").first())
    return row[0] if row else None


def _accepted(project_id: int, organization_id: str):
    from app.models import Proposal
    from app.models.proposal_acceptance import ProposalAcceptance

    for proposal in Proposal.query.filter_by(organization_id=organization_id, status="Accepted").all():
        version = proposal.estimate_version
        if version is None or version.estimate is None or version.estimate.project_id != project_id:
            continue
        acceptance = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).first()
        if acceptance is not None:
            return proposal, acceptance
    return None, None


def display_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}, {day.year}"


def _date_attempts(project_id: int):
    from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION, TransactionalMessage

    return (TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_DATE_CONFIRMATION,
                                                 related_type=RELATED_TYPE)
            .filter(TransactionalMessage.related_id.like(f"{project_id}:%")).order_by(TransactionalMessage.id.desc()).all())


def pending_start_date(project_id: int, organization_id: str) -> Optional[dict]:
    """The date still waiting for Ben to confirm and send, or None (nothing scheduled, not accepted, already sent)."""
    start = earliest_confirmed_start(project_id, organization_id)
    if start is None:
        return None
    proposal, acceptance = _accepted(project_id, organization_id)
    email = ((getattr(acceptance, "accepted_email", None) or "").strip().lower()) if acceptance else ""
    if not email:
        return None
    attempts = _date_attempts(project_id)
    previous = [m for m in attempts if m.status in SUCCESSFUL_CONFIRMATIONS]
    key = f"{project_id}:{start.isoformat()}"
    confirmed = [m for m in previous if m.related_id == key]
    if any(m.to_email.strip().lower() == email for m in confirmed):
        return None
    last = next((m for m in attempts if m.related_id == key and m.to_email.strip().lower() == email), None)
    recovery = "The recipient changed. Check the new email address before confirming this date." if confirmed else ""
    sending = bool(last and last.status == STATUS_SENDING and last.created_at > datetime.utcnow() - timedelta(minutes=5))
    if sending:
        recovery = "This start date is being sent. Check the status again in a moment."
    elif last is not None:
        if last.status == STATUS_SKIPPED_ALLOWLIST:
            recovery = "No email was sent. This site restricts who can receive email. Ask your administrator to check the recipient."
        elif last.status == STATUS_FAILED_CONFIG:
            recovery = "No email was sent. Ask your administrator to check the email setup before trying again."
        else:
            recovery = "We could not confirm delivery. Check with the client before sending again to avoid a duplicate."
    return {"sending": sending, "last_attempt": (last.id, last.status) if last else None, "recovery": recovery, "start": start, "start_display": display_date(start), "email": email, "key": key,
            "client_name": (acceptance.accepted_name or proposal.client_name or "").strip(),
            "project_name": (proposal.project_name or "").strip(), "changed": bool(previous) and not confirmed}


def review_key(pending, copies):
    """Identify exactly the date and recipients displayed on the confirmation page."""
    import hashlib
    import json

    values = [pending["key"], pending["email"], pending["client_name"], pending["project_name"], copies, pending.get("last_attempt")]
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


class StartDateChanged(ValueError):
    pass


def send_start_date_to_client(project_id: int, organization_id: str, *, reviewed_key=None):
    """Ben has confirmed: send the branded start-date email for the date now on the schedule. Returns the message or None."""
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION
    from app.services.signing_mail import public_signing_url
    from app.services.transactional_email import send_transactional_message

    from app.models import Project

    # Serialize the final review and attempt reservation by company and project.
    if Project.query.filter_by(id=project_id, organization_id=organization_id).update(
        {Project.id: Project.id}, synchronize_session=False
    ) != 1:
        db.session.rollback()
        return None
    db.session.expire_all()
    pending = pending_start_date(project_id, organization_id)
    if pending is None or pending.get("sending"):
        db.session.rollback()
        return None
    if reviewed_key is not None and reviewed_key != review_key(
            pending, copied_addresses(organization_id, pending["email"])):
        db.session.rollback()
        raise StartDateChanged()
    org = db.session.get(Organization, organization_id)
    variables = {
        "organization_id": organization_id,
        "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None) or "Brayman Construction"),
        "client_name": pending["client_name"],
        "project_name": pending["project_name"],
        "start_date_display": pending["start_display"],
        "changed": pending["changed"],
        "asset_base": public_signing_url("/static/branding/"),
    }
    return send_transactional_message(TEMPLATE_START_DATE_CONFIRMATION, pending["email"], variables=variables,
                                      related_type=RELATED_TYPE, related_id=pending["key"])


def copied_addresses(organization_id: str, recipient: str) -> tuple:
    """Who will really be copied on the start-date email: only the company's own office list, and nobody for a
    company other than ORG-001. The page and the confirmation message say exactly this, never a fixed name."""
    from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION
    from app.services.transactional_email import office_copy_addresses

    return office_copy_addresses(TEMPLATE_START_DATE_CONFIRMATION, (recipient or "").strip().lower(), organization_id)
