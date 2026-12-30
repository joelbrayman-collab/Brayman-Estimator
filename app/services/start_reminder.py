"""One-week-before reminder to the client (Joel, 21 Dec 2026).

A branded email goes to the client about a week before the project starts (Ben and Joel copied through the office copy
list), with the weather / changing-circumstances disclaimer. It goes only for a start date Ben has already confirmed
and sent to the client (see start_date_confirmation), once per date. If the date moves, the new date gets its own
reminder when it is a week away. Run by the existing hourly sweeper; never raises.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Optional

from app import db

RELATED_TYPE = "project_start_reminder"
REMINDER_DAYS = 7
CATCH_UP_DAYS = 6  # if the server was down on the day, the next day still sends it
_log = logging.getLogger(__name__)


def _already(project_id: int, key: str) -> bool:
    from app.models.transactional_message import TEMPLATE_START_REMINDER, TransactionalMessage

    return TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_REMINDER, related_type=RELATED_TYPE,
                                                related_id=key).first() is not None


def _client_was_told(project_id: int, start: date, recipient: str) -> bool:
    from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION, TransactionalMessage
    from app.services.start_date_confirmation import RELATED_TYPE as CONFIRM_TYPE, SUCCESSFUL_CONFIRMATIONS

    return TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_DATE_CONFIRMATION, related_type=CONFIRM_TYPE,
                                                related_id=f"{project_id}:{start.isoformat()}", to_email=recipient).filter(
        TransactionalMessage.status.in_(SUCCESSFUL_CONFIRMATIONS)).first() is not None


def send_due_start_reminders(today: Optional[date] = None) -> list:
    """Send every reminder that is due. Returns the messages sent."""
    sent = []
    try:
        from app.models import Project
        from app.models.organization import Organization
        from app.models.transactional_message import TEMPLATE_START_REMINDER
        from app.services.local_time import local_today
        from app.services.signing_mail import public_signing_url
        from app.services.start_date_confirmation import _accepted, display_date, earliest_confirmed_start
        from app.services.transactional_email import send_transactional_message

        today = today or local_today()
        for project in Project.query.all():
            try:
                org_id = project.organization_id
                start = earliest_confirmed_start(project.id, org_id)
                if start is None:
                    continue
                days_out = (start - today).days
                if not (CATCH_UP_DAYS <= days_out <= REMINDER_DAYS):
                    continue
                key = f"{project.id}:{start.isoformat()}"
                if _already(project.id, key):
                    continue
                proposal, acceptance = _accepted(project.id, org_id)
                email = ((getattr(acceptance, "accepted_email", None) or "").strip().lower()) if acceptance else ""
                if not email or not _client_was_told(project.id, start, email):
                    continue
                org = db.session.get(Organization, org_id)
                variables = {
                    "organization_id": org_id,
                    "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None)
                                          or "Brayman Construction"),
                    "client_name": (acceptance.accepted_name or proposal.client_name or "").strip(),
                    "project_name": (proposal.project_name or "").strip(),
                    "start_date_display": display_date(start),
                    "asset_base": public_signing_url("/static/branding/"),
                }
                message = send_transactional_message(TEMPLATE_START_REMINDER, email, variables=variables,
                                                     related_type=RELATED_TYPE, related_id=key)
                if message is not None:
                    sent.append(message)
            except Exception:  # noqa: BLE001 - one project never stops the rest
                _log.exception("Start reminder failed for project %s", getattr(project, "id", "?"))
    except Exception:  # noqa: BLE001
        _log.exception("Start reminders could not run")
    return sent
