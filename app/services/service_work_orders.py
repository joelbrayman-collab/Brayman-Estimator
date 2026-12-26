"""V2 M3-A: service calls from inquiry to cancellation (V2-056 quick job, V2-058 work order, V2-059 urgent dispatch).

Every query and every write is scoped to one company. A work order's customer, location and contact must all belong to
that company, and the location and contact must belong to the same customer. State changes follow one table and are
written to an append-only history; a cancelled call keeps its record and says why."""
from __future__ import annotations

from app.services.local_time import format_local
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.company_admin import ClientContact, ClientLocation
from app.models.client import Client
from app.models.service_work_order import (PRICING_FLAT, PRICING_MODES, SWO_AWAITING_APPROVAL, SWO_CANCELLED,
                                           SWO_COMPLETED, SWO_CONFIRMED, SWO_IN_PROGRESS, SWO_OPEN, SWO_SCHEDULED,
                                           URGENCIES, ServiceWorkOrder, ServiceWorkOrderEvent)
from app.models.user import User, UserMembership

CONFLICT_WINDOW = timedelta(hours=2)
ACTIVE = (SWO_OPEN, SWO_SCHEDULED, SWO_IN_PROGRESS, SWO_AWAITING_APPROVAL, SWO_CONFIRMED)
# from-status -> statuses it may move to by a plain transition (assignment and cancellation have their own commands)
TRANSITIONS = {
    SWO_SCHEDULED: (SWO_IN_PROGRESS,),
    SWO_IN_PROGRESS: (SWO_AWAITING_APPROVAL,),
    SWO_AWAITING_APPROVAL: (SWO_CONFIRMED, SWO_IN_PROGRESS),  # back to work when the customer declines or scope changes
    SWO_CONFIRMED: (SWO_COMPLETED,),
}


class ServiceError(Exception):
    """A plain-language refusal the screen can show as it is."""


def _now() -> datetime:
    return datetime.utcnow()


def _actor(user) -> str:
    name = (getattr(user, "display_name", None) or getattr(user, "email", None) or "").strip()
    if not name:
        raise ServiceError("Sign in first.")
    return name[:160]


def _event(org, order, action, user, *, from_status=None, to_status=None, note=None):
    db.session.add(ServiceWorkOrderEvent(organization_id=org, work_order_id=order.id, action=action,
                                         from_status=from_status, to_status=to_status,
                                         note=(note or None) and note[:500], actor_name=_actor(user)))


def get(org: str, order_id) -> ServiceWorkOrder:
    order = db.session.get(ServiceWorkOrder, int(order_id)) if str(order_id or "").isdigit() else None
    if order is None or order.organization_id != org:
        raise ServiceError("Not found.")
    return order


def list_orders(org: str, *, status=None, client_id=None) -> List[ServiceWorkOrder]:
    q = ServiceWorkOrder.query.filter_by(organization_id=org)
    if status:
        q = q.filter_by(status=status)
    if client_id:
        q = q.filter_by(client_id=int(client_id))
    return q.order_by(ServiceWorkOrder.id.desc()).all()


def history(org: str, order: ServiceWorkOrder) -> List[ServiceWorkOrderEvent]:
    return (ServiceWorkOrderEvent.query.filter_by(organization_id=org, work_order_id=order.id)
            .order_by(ServiceWorkOrderEvent.id).all())


def _next_number(org: str) -> str:
    last = (ServiceWorkOrder.query.filter_by(organization_id=org).order_by(ServiceWorkOrder.id.desc()).first())
    n = 0
    if last is not None:
        try:
            n = int(last.number.rsplit("-", 1)[-1])
        except ValueError:
            n = last.id
    return f"SC-{n + 1:04d}"


def _member(org: str, user_id) -> User:
    user = db.session.get(User, int(user_id)) if str(user_id or "").isdigit() else None
    ok = user is not None and user.is_active and UserMembership.query.filter_by(
        user_id=user.id, organization_id=org, is_active=True).first() is not None
    if not ok:
        raise ServiceError("Choose someone who works in this company.")
    return user


def conflicts(org: str, assignee_id, start: datetime, *, exclude_id=None) -> List[ServiceWorkOrder]:
    q = ServiceWorkOrder.query.filter(
        ServiceWorkOrder.organization_id == org, ServiceWorkOrder.assigned_user_id == int(assignee_id),
        ServiceWorkOrder.status.in_((SWO_SCHEDULED, SWO_IN_PROGRESS)),
        ServiceWorkOrder.scheduled_start > start - CONFLICT_WINDOW,
        ServiceWorkOrder.scheduled_start < start + CONFLICT_WINDOW)
    if exclude_id:
        q = q.filter(ServiceWorkOrder.id != int(exclude_id))
    return q.all()


def _parties(org: str, client_id, location_id, contact_id):
    client = db.session.get(Client, int(client_id)) if str(client_id or "").isdigit() else None
    if client is None or client.organization_id != org:
        raise ServiceError("Choose a customer.")
    location = db.session.get(ClientLocation, int(location_id)) if str(location_id or "").isdigit() else None
    if location is None or location.organization_id != org or location.client_id != client.id or not location.is_active:
        raise ServiceError("Choose one of this customer's service addresses.")
    contact = None
    if str(contact_id or "").strip():
        contact = db.session.get(ClientContact, int(contact_id)) if str(contact_id).isdigit() else None
        if contact is None or contact.organization_id != org or contact.client_id != client.id or not contact.is_active:
            raise ServiceError("Choose one of this customer's contacts.")
    return client, location, contact


def create(org: str, *, user, client_id, location_id, summary, contact_id=None, details="", urgency="NORMAL",
           assign_to=None, start=None, confirm_conflict=False, submission_token=None) -> ServiceWorkOrder:
    """Log a service call. With assign_to and start it is dispatched in the same step (quick job / urgent dispatch).

    ``submission_token`` makes the submit replay-safe: the same token returns the call it already made (nothing
    logged or dispatched twice; check ``order.replayed``). A new token, or none, is an intentional new call."""
    _actor(user)
    token = ((submission_token or "").strip()[:64]) or None
    if token:
        earlier = ServiceWorkOrder.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    client, location, contact = _parties(org, client_id, location_id, contact_id)
    summary = " ".join((summary or "").split())
    if not summary:
        raise ServiceError("Say what the call is for.")
    if urgency not in URGENCIES:
        raise ServiceError("Choose normal or urgent.")
    for attempt in range(5):
        order = ServiceWorkOrder(organization_id=org, number=_next_number(org), client_id=client.id,
                                 location_id=location.id, contact_id=contact.id if contact else None,
                                 summary=summary[:300], details=(details or "").strip()[:4000], urgency=urgency,
                                 status=SWO_OPEN, created_by_name=_actor(user), submission_token=token)
        db.session.add(order)
        try:
            db.session.flush()
            break
        except IntegrityError:  # another call took the number, or the same submit landed twice at the same moment
            db.session.rollback()
            if token:
                earlier = ServiceWorkOrder.query.filter_by(organization_id=org, submission_token=token).first()
                if earlier is not None:
                    earlier.replayed = True
                    return earlier
    else:
        raise ServiceError("Could not number the call. Try again.")
    _event(org, order, "logged", user, to_status=SWO_OPEN, note="Urgent" if urgency == "URGENT" else None)
    if assign_to:
        try:
            _dispatch(org, order, user, assign_to, start or _now(), confirm_conflict)
        except ServiceError:
            db.session.rollback()  # a refused dispatch must not leave a logged call behind: retrying would duplicate it
            raise
    db.session.commit()
    return order


def _dispatch(org, order, user, assignee_id, start, confirm_conflict):
    who = _member(org, assignee_id)
    if not isinstance(start, datetime):
        raise ServiceError("Choose when.")
    clash = conflicts(org, who.id, start, exclude_id=order.id)
    if clash and not confirm_conflict:
        raise ServiceError(f"{who.display_name or who.email} is already booked near then ({clash[0].number}). "
                           "Confirm to double-book, or choose another time.")
    before = order.status
    order.assigned_user_id, order.assigned_name = who.id, (who.display_name or who.email)[:160]
    order.scheduled_start = start
    order.status = SWO_SCHEDULED
    _event(org, order, "assigned" if before == SWO_OPEN else "rescheduled", user, from_status=before,
           to_status=SWO_SCHEDULED, note=f"{order.assigned_name} at {format_local(start, '%Y-%m-%d %H:%M')}")


def assign(org: str, order_id, *, user, assign_to, start, confirm_conflict=False, seen_assignee=None) -> ServiceWorkOrder:
    _actor(user)
    order = get(org, order_id)
    if seen_assignee is not None and str(order.assigned_user_id or "") != str(seen_assignee):
        raise ServiceError("Someone else changed who this call is assigned to while you were looking at it. Check the page and try again.")
    if order.status not in (SWO_OPEN, SWO_SCHEDULED):
        raise ServiceError("A call that has started or finished cannot be rescheduled here.")
    _dispatch(org, order, user, assign_to, start, confirm_conflict)
    db.session.commit()
    return order


def advance(org: str, order_id, to_status, *, user, note="") -> ServiceWorkOrder:
    _actor(user)
    order = get(org, order_id)
    if to_status not in TRANSITIONS.get(order.status, ()):
        raise ServiceError(f"A call that is {order.status_label.lower()} cannot move to that step.")
    if to_status == SWO_COMPLETED and order.pricing_mode is None:
        raise ServiceError("Choose flat rate or time and materials before completing the call.")
    before, order.status = order.status, to_status
    _event(org, order, "moved", user, from_status=before, to_status=to_status, note=note)
    db.session.commit()
    return order


def set_pricing(org: str, order_id, *, user, mode, flat_rate=None) -> ServiceWorkOrder:
    _actor(user)
    order = get(org, order_id)
    if order.status in (SWO_COMPLETED, SWO_CANCELLED):
        raise ServiceError("This call is closed.")
    if mode not in PRICING_MODES:
        raise ServiceError("Choose flat rate or time and materials.")
    amount = None
    if mode == PRICING_FLAT:
        try:
            amount = Decimal(str(flat_rate).replace(",", "").replace("$", "").strip()).quantize(Decimal("0.01"), ROUND_HALF_UP)
        except (InvalidOperation, ValueError):
            raise ServiceError("Enter the flat rate as a number.")
        if amount <= 0:
            raise ServiceError("The flat rate must be more than zero.")
    order.pricing_mode, order.flat_rate_amount = mode, amount
    _event(org, order, "pricing set", user, note=mode if amount is None else f"{mode} {amount}")
    db.session.commit()
    return order


def cancel(org: str, order_id, *, user, reason) -> ServiceWorkOrder:
    _actor(user)
    reason = " ".join((reason or "").split())
    if not reason:
        raise ServiceError("Say why the call is being cancelled.")
    order = get(org, order_id)
    if order.status not in (SWO_OPEN, SWO_SCHEDULED, SWO_IN_PROGRESS, SWO_AWAITING_APPROVAL):
        raise ServiceError("This call can no longer be cancelled here.")
    before = order.status
    order.status, order.cancel_reason = SWO_CANCELLED, reason[:500]
    order.scheduled_start = None  # releases the slot; who was assigned stays in the history
    _event(org, order, "cancelled", user, from_status=before, to_status=SWO_CANCELLED, note=reason)
    db.session.commit()
    return order


def calls_for_technician(org: str, user_id, day) -> List[ServiceWorkOrder]:
    """The calls on this person's Field Today for one company-clock day: scheduled or under way, urgent first.
    Reassigning a call moves it off the old person's list at once (the query is by current assignee).
    A call already IN PROGRESS stays on the list on later days until the work is done, so unfinished work is never lost."""
    from datetime import time as _time
    from app.services.local_time import company_timezone
    from datetime import timezone as _tz
    zone = company_timezone()
    lo = datetime.combine(day, _time.min, tzinfo=zone).astimezone(_tz.utc).replace(tzinfo=None)
    hi = datetime.combine(day + timedelta(days=1), _time.min, tzinfo=zone).astimezone(_tz.utc).replace(tzinfo=None)
    mine = (ServiceWorkOrder.organization_id == org, ServiceWorkOrder.assigned_user_id == int(user_id))
    rows = ServiceWorkOrder.query.filter(
        *mine, ServiceWorkOrder.status.in_((SWO_SCHEDULED, SWO_IN_PROGRESS)),
        ServiceWorkOrder.scheduled_start >= lo, ServiceWorkOrder.scheduled_start < hi).all()
    seen = {o.id for o in rows}
    rows += [o for o in ServiceWorkOrder.query.filter(*mine, ServiceWorkOrder.status == SWO_IN_PROGRESS,
                                                       ServiceWorkOrder.scheduled_start < lo).all() if o.id not in seen]
    rows.sort(key=lambda o: (o.urgency != "URGENT", o.scheduled_start, o.id))
    return rows


def calls_waiting_on_customer(org: str, user_id) -> List[ServiceWorkOrder]:
    """This person's calls that they marked done and the customer has not yet confirmed (so the technician can see it landed)."""
    return (ServiceWorkOrder.query.filter(ServiceWorkOrder.organization_id == org, ServiceWorkOrder.assigned_user_id == int(user_id),
                                          ServiceWorkOrder.status == "AWAITING_APPROVAL")
            .order_by(ServiceWorkOrder.scheduled_start).all())


CALL_LENGTH = timedelta(hours=1)  # a call occupies an hour on the grid unless it is moved on


def calendar_rows(org: str, start, end, viewer_id, *, mine: bool) -> List[dict]:
    """Service calls as rows of the company calendar (same row shape as an appointment, so Day, Week and Month show them
    beside projects and appointments). Company view: every open call in the window. My view: only the viewer's own.
    start/end are company-clock dates (inclusive)."""
    from datetime import time as _time, timezone as _tz
    from app.services.local_time import company_timezone, to_local
    zone = company_timezone()
    lo = datetime.combine(start, _time.min, tzinfo=zone).astimezone(_tz.utc).replace(tzinfo=None)
    hi = datetime.combine(end + timedelta(days=1), _time.min, tzinfo=zone).astimezone(_tz.utc).replace(tzinfo=None)
    q = ServiceWorkOrder.query.filter(
        ServiceWorkOrder.organization_id == org,
        ServiceWorkOrder.status.in_((SWO_SCHEDULED, SWO_IN_PROGRESS, SWO_AWAITING_APPROVAL)),
        ServiceWorkOrder.scheduled_start >= lo, ServiceWorkOrder.scheduled_start < hi)
    if mine:
        q = q.filter(ServiceWorkOrder.assigned_user_id == (int(viewer_id) if viewer_id is not None else -1))
    rows = []
    for o in q.order_by(ServiceWorkOrder.scheduled_start, ServiceWorkOrder.id).all():
        local = to_local(o.scheduled_start)
        start_min = local.hour * 60 + local.minute
        end_min = min(24 * 60, start_min + int(CALL_LENGTH.total_seconds() // 60))
        hour = local.hour % 12 or 12
        short = f"{hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
        title = ("URGENT " if o.urgency == "URGENT" else "") + f"{o.number} {o.summary}"
        rows.append({
            "kind": "appointment", "service": True, "id": o.id, "date": local.date(), "all_day": False,
            "start_min": start_min, "end_min": end_min, "time_label": short, "short_time": short.replace(":00 ", " "),
            "category": "appointment", "type": "SERVICE", "personal": False, "can_manage": False,
            "href": f"/service/{o.id}", "project_id": None, "title": title, "type_label": "Service call",
            "location": o.location.label if o.location else "", "person": o.assigned_name or "",
            "attendees": [], "client_name": o.client.name if o.client else "", "project_name": "",
            "label": f"{short.replace(':00 ', ' ')} {title}"})
    return rows


# ---- the technician's own steps (Field) ----------------------------------------------------------------------------

TECH_STEPS = {SWO_SCHEDULED: SWO_IN_PROGRESS, SWO_IN_PROGRESS: SWO_AWAITING_APPROVAL}


def technician_advance(org: str, order_id, *, user, to_status, note="", seen_status=None) -> ServiceWorkOrder:
    """Start the job, or send it for the customer's sign-off. Only the person it is assigned to right now may do either;
    a call that has since been reassigned, cancelled or moved on refuses the old person's tap. Completing, pricing and
    cancelling stay with the office."""
    _actor(user)
    order = get(org, order_id)
    if order.assigned_user_id is None or int(order.assigned_user_id) != int(getattr(user, "id", 0) or 0):
        raise ServiceError("This call is no longer assigned to you.")
    if seen_status is not None and order.status != seen_status:
        raise ServiceError("This call has changed since you opened it. Check it and try again.")
    if TECH_STEPS.get(order.status) != to_status:
        raise ServiceError(f"A call that is {order.status_label.lower()} cannot move to that step.")
    before, order.status = order.status, to_status
    _event(org, order, "started" if to_status == SWO_IN_PROGRESS else "work done", user, from_status=before,
           to_status=to_status, note=(note or "").strip()[:500] or None)
    db.session.commit()
    return order
