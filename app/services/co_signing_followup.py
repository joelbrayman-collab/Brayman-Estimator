"""Follow-up for change orders that were sent for signature but not signed (17 Dec 2026).

Zero schema migrations. Reminder state and extension history live in the change order's existing
append-only history record (``change_order_meta``); the signing events use the existing RESENT type.

* Automatic customer reminders are OFF unless ``CO_SIGNING_REMINDER_DAYS`` is a positive number. Each
  reminder re-issues the same kind of link a manual resend does and goes out through the normal
  SIGNING_RESEND email (which copies the office addresses configured in OUTGOING_DOCUMENT_CC).
* ``extend_expiry`` lets a person push an open (SENT) request's expiry out and resends the signing link.
"""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta
from typing import Optional

from flask import current_app

from app import db
from app.models.signing import (
    DOCUMENT_FAMILY_CHANGE_ORDER,
    EVENT_RESENT,
    STATUS_SENT,
    SigningRequest,
)

ACTION_REMINDER = "signing_reminder"
ACTION_REMINDER_FAILED = "signing_reminder_failed"
RETRY_UNDELIVERED_HOURS = 6
ACTION_EXTENDED = "signing_expiry_extended"
MAX_EXTEND_DAYS = 60


def reminder_interval_days() -> int:
    try:
        raw = current_app.config.get("CO_SIGNING_REMINDER_DAYS")
        if raw in (None, ""):
            raw = os.environ.get("CO_SIGNING_REMINDER_DAYS", 0)
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


def waiting_days(request: Optional[SigningRequest], *, now: Optional[datetime] = None) -> Optional[int]:
    """Whole days a SENT request has been waiting for the customer; None when it is not waiting."""
    if request is None or request.status != STATUS_SENT:
        return None
    start = request.created_at
    if start is None:
        return None
    return max(0, ((now or datetime.utcnow()) - start).days)


def _co_for(request: SigningRequest):
    from app.project_controls.repository import get_change_order

    return get_change_order(request.source_record_id, organization_id=request.organization_id)


def _last_contact(request: SigningRequest, change_order) -> datetime:
    """Latest of: request created, last RESENT event, last logged reminder or extension."""
    last = request.created_at or datetime.utcnow()
    for event in request.events:
        if event.event_type == EVENT_RESENT and event.created_at and event.created_at > last:
            last = event.created_at
    return last


def _last_email_undelivered(request: SigningRequest) -> bool:
    from app.services.signing_mail import latest_signing_message, message_was_delivered

    row = latest_signing_message(request.id)
    return row is None or not message_was_delivered(row)


def _reissue_link(request: SigningRequest, *, actor_identifier: str, actor_kind: str):
    from app.models.transactional_message import TEMPLATE_SIGNING_RESEND
    from app.services import signing as s

    customer = s._customer_participant(request)
    lookup_key, secret = s._ensure_active_invitation_credential(request, customer)
    customer.token_expires_at = request.expires_at
    customer.token_consumed_at = None
    s._append_event(
        request,
        event_type=EVENT_RESENT,
        actor_kind=actor_kind,
        actor_identifier=actor_identifier,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    db.session.refresh(request)
    path = s.customer_signing_path(lookup_key, secret)
    return s.send_signing_invitation_message(request, path, template_id=TEMPLATE_SIGNING_RESEND)


def due_requests(*, now: Optional[datetime] = None, organization_id: Optional[str] = None) -> list[SigningRequest]:
    interval = reminder_interval_days()
    if interval <= 0:
        return []
    now = now or datetime.utcnow()
    query = SigningRequest.query.filter(
        SigningRequest.document_family == DOCUMENT_FAMILY_CHANGE_ORDER,
        SigningRequest.status == STATUS_SENT,
    )
    if organization_id:
        query = query.filter(SigningRequest.organization_id == organization_id)
    due = []
    for req in query.all():
        if req.expires_at is None or req.expires_at <= now:
            continue
        change_order = _co_for(req)
        if change_order is None:
            continue
        gap = now - _last_contact(req, change_order)
        if gap >= timedelta(days=interval):
            due.append(req)
        elif gap >= timedelta(hours=RETRY_UNDELIVERED_HOURS) and _last_email_undelivered(req):
            # The customer never got the last email: try again instead of waiting another interval.
            due.append(req)
    return due


def send_due_reminders(*, now: Optional[datetime] = None, organization_id: Optional[str] = None) -> dict:
    """Send one reminder to each customer whose change order is still unsigned. Safe to run often."""
    from app.services.change_order_meta import record_change_order_history

    summary = {"sent": 0, "failed": 0, "off": reminder_interval_days() <= 0}
    for req in due_requests(now=now, organization_id=organization_id):
        change_order = _co_for(req)
        try:
            message = _reissue_link(req, actor_identifier="CalibraytAI (automatic reminder)",
                                    actor_kind="AUTOMATION")
        except Exception:  # one bad request must not stop the rest
            db.session.rollback()
            summary["failed"] += 1
            continue
        from app.services.signing_mail import delivery_failure_reason, message_was_delivered

        delivered = message_was_delivered(message)
        days = waiting_days(req, now=now)
        if delivered:
            text = f"Reminder sent to the customer; waiting {days} day(s) for signature."
        else:
            reason = delivery_failure_reason(message) if message is not None else ""
            text = (f"Reminder NOT delivered to the customer ({reason or 'email not sent'}); "
                    f"waiting {days} day(s) for signature. It will be tried again.")
        record_change_order_history(
            change_order,
            actor="CalibraytAI (automatic)",
            action=ACTION_REMINDER if delivered else ACTION_REMINDER_FAILED,
            summary=text,
        )
        summary["sent" if delivered else "failed"] += 1
    return summary


class ExtendError(Exception):
    pass


def extend_expiry(request_id: int, *, organization_id: str, actor_user_id: int, actor_identifier: str,
                  days: int, expected_expiry: Optional[str] = None):
    """Give an open request more time and resend the signing link. Blocked once signed, declined, voided or expired."""
    from app.services import signing as s
    from app.services.change_order_meta import record_change_order_history

    s._require_active_membership(actor_user_id, organization_id)
    req = s.get_signing_request(request_id, organization_id)
    if req.document_family != DOCUMENT_FAMILY_CHANGE_ORDER:
        raise ExtendError("Only change orders can be extended here.")
    if req.status != STATUS_SENT:
        raise ExtendError("Only a change order that is waiting for signature can be extended.")
    now = datetime.utcnow()
    if req.expires_at is None or req.expires_at <= now:
        raise ExtendError("This request has already expired. Send the change order again instead.")
    try:
        days = int(days)
    except (TypeError, ValueError):
        raise ExtendError("Enter the number of days.")
    if days < 1 or days > MAX_EXTEND_DAYS:
        raise ExtendError(f"Choose between 1 and {MAX_EXTEND_DAYS} days.")
    before = req.expires_at
    if expected_expiry is not None and expected_expiry != before.isoformat():
        raise ExtendError("The signing deadline has changed. Review the current date before extending it again.")
    req.expires_at = before + timedelta(days=days)
    message = _reissue_link(req, actor_identifier=actor_identifier or "office", actor_kind=s.ACTOR_HUMAN)
    record_change_order_history(
        _co_for(req),
        actor=actor_identifier or "office",
        action=ACTION_EXTENDED,
        summary=f"Signing deadline extended by {days} day(s).",
        changes=[{"field": "Signing expires (UTC)", "before": before.strftime("%Y-%m-%d %H:%M"),
                  "after": req.expires_at.strftime("%Y-%m-%d %H:%M")}],
    )
    return req, message
