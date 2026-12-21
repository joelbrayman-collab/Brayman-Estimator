"""Tell the client their project start date (Joel, 21 Dec 2026).

When a project that the client has accepted gets its first confirmed date on the schedule, a branded email goes to the
client with that date and the request to tell Brayman Construction if anything changes. If the earliest confirmed date
later moves, the client is told again, once per new date. Never raises: the schedule change is already saved.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from app import db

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


def notify_client_of_start_date(project_id: int, organization_id: str):
    """Send the start-date email if this project has a confirmed date the client has not been told yet."""
    try:
        from app.models.organization import Organization
        from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION, TransactionalMessage
        from app.services.signing_mail import public_signing_url  # noqa: F401
        from app.services.transactional_email import send_transactional_message

        start = earliest_confirmed_start(project_id, organization_id)
        if start is None:
            return None
        proposal, acceptance = _accepted(project_id, organization_id)
        email = ((getattr(acceptance, "accepted_email", None) or "").strip().lower()) if acceptance else ""
        if not email:
            return None
        key = f"{project_id}:{start.isoformat()}"
        previous = (TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_DATE_CONFIRMATION,
                                                        related_type=RELATED_TYPE)
                    .filter(TransactionalMessage.related_id.like(f"{project_id}:%")).all())
        if any(m.related_id == key for m in previous):
            return None
        org = db.session.get(Organization, organization_id)
        variables = {
            "organization_id": organization_id,
            "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None) or "Brayman Construction"),
            "client_name": (acceptance.accepted_name or proposal.client_name or "").strip(),
            "project_name": (proposal.project_name or "").strip(),
            "start_date_display": display_date(start),
            "changed": bool(previous),
            "asset_base": public_signing_url("/static/branding/"),
        }
        return send_transactional_message(TEMPLATE_START_DATE_CONFIRMATION, email, variables=variables,
                                          related_type=RELATED_TYPE, related_id=key)
    except Exception:  # noqa: BLE001
        _log.exception("Start-date email not sent for project %s", project_id)
        return None
