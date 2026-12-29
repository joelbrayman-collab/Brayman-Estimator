"""V2-060 recurring maintenance: a plan says "this customer, this address, this work, this flat price, every N months, from this
date". Generating makes ONE ordinary flat-rate service call per due date, which the Field then runs, the office reviews and
invoices like any other call (V2-085 recurring invoice = one flat invoice per visit, taxed and paid by the existing flow).

No schema change: a plan is one company setting row (key service.maintenance_plan.<id>, COMPANY scope, one company only).
Idempotency: each visit's call carries the unique token mp-<plan>-<due date>, so a second run, a double press or two tabs can
never make a second call for the same plan and date. A plan that has been behind (paused, or not run for months) makes ONE call
for its oldest due date, then moves to the next future date and records how many earlier dates were skipped, so a lapse never
floods the Field with a pile of old visits."""
from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from app import db
from app.models.company_admin import SCOPE_COMPANY, ScopedSetting
from app.services import scoped_settings as ss
from app.services import service_work_orders as sw
from app.services.local_time import local_today
from app.services.money_input import parse_decimal
from app.services.service_work_orders import ServiceError, _actor

PREFIX = "service.maintenance_plan."
INTERVALS = (1, 2, 3, 6, 12)
ACTIVE, PAUSED, ENDED = "ACTIVE", "PAUSED", "ENDED"


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _key(plan_id) -> str:
    return PREFIX + str(plan_id)


def _row(org, plan_id):
    pid = str(plan_id or "")
    row = ScopedSetting.query.filter_by(setting_key=_key(pid), scope_type=SCOPE_COMPANY, scope_ref=org).first() if pid.isalnum() else None
    if row is None:
        raise ServiceError("Not found.")
    return row


def _plan(row) -> dict:
    data = json.loads(row.value_json)
    data["id"] = row.setting_key[len(PREFIX):]
    return data


def get(org, plan_id) -> dict:
    return _plan(_row(org, plan_id))


def list_plans(org) -> List[dict]:
    rows = (ScopedSetting.query.filter(ScopedSetting.scope_type == SCOPE_COMPANY, ScopedSetting.scope_ref == org,
                                       ScopedSetting.setting_key.like(PREFIX + "%")).order_by(ScopedSetting.id).all())
    return [_plan(r) for r in rows]


def _save(org, plan_id, data, user):
    data = {k: v for k, v in data.items() if k != "id"}
    ss.set_setting(_key(plan_id), data, scope_type=SCOPE_COMPANY, organization_id=org, user_id=getattr(user, "id", None))


def _day(value, label) -> date:
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value).strip())
    except ValueError:
        raise ServiceError(f"{label}: enter a date like 2027-03-01.")


def _fields(*, flat_rate, interval_months, summary):
    summary = " ".join((summary or "").split())
    if not summary:
        raise ServiceError("Say what the maintenance is.")
    rate = parse_decimal(flat_rate, "Price per visit", maximum=Decimal("1000000"), allow_zero=True, currency=True)
    if rate <= 0:
        raise ServiceError("The price per visit must be more than zero.")
    try:
        months = int(str(interval_months).strip())
    except ValueError:
        months = 0
    if months not in INTERVALS:
        raise ServiceError("Choose how often: every 1, 2, 3, 6 or 12 months.")
    return summary[:240], rate.quantize(Decimal("0.01")), months


def create_plan(org, *, user, client_id, location_id, summary, flat_rate, interval_months, first_due, contact_id=None,
                details="", assign_to=None, submission_token=None) -> dict:
    _actor(user)
    client, location, contact = sw._parties(org, client_id, location_id, contact_id)
    summary, rate, months = _fields(flat_rate=flat_rate, interval_months=interval_months, summary=summary)
    first = _day(first_due, "First visit")
    if assign_to not in (None, ""):
        sw._member(org, assign_to)
    token = (submission_token or "").strip() or None
    plan_id = hashlib.sha256(f"{org}|{token}".encode()).hexdigest()[:14] if token else hashlib.sha256(
        f"{org}|{datetime.utcnow().isoformat()}|{client.id}|{summary}".encode()).hexdigest()[:14]
    if ScopedSetting.query.filter_by(setting_key=_key(plan_id), scope_type=SCOPE_COMPANY, scope_ref=org).first():
        plan = get(org, plan_id)
        plan["replayed"] = True
        return plan
    data = {"client_id": client.id, "location_id": location.id, "contact_id": contact.id if contact else None,
            "summary": summary, "details": (details or "").strip()[:2000], "flat_rate": str(rate), "interval_months": months,
            "next_due": first.isoformat(), "assign_to": int(assign_to) if str(assign_to or "").isdigit() else None,
            "status": ACTIVE, "created_by": _actor(user), "visits": 0, "skipped": 0}
    _save(org, plan_id, data, user)
    db.session.commit()
    return get(org, plan_id)


def set_status(org, plan_id, status, *, user, expect_status=None) -> dict:
    _actor(user)
    plan = get(org, plan_id)
    if expect_status is not None and plan["status"] != expect_status:
        raise ServiceError("This plan was changed after you opened the page, so nothing was changed. Reload it and check.")
    if plan["status"] == ENDED and status != ENDED:
        raise ServiceError("An ended plan cannot be restarted. Make a new plan.")
    if status not in (ACTIVE, PAUSED, ENDED):
        raise ServiceError("Unknown plan state.")
    plan["status"] = status
    _save(org, plan_id, plan, user)
    db.session.commit()
    return get(org, plan_id)


def change(org, plan_id, *, user, flat_rate, interval_months, summary, expect_next_due=None) -> dict:
    """Correct a plan's price, spacing or wording. Visits already made keep their own price; only later visits change."""
    _actor(user)
    plan = get(org, plan_id)
    if plan["status"] == ENDED:
        raise ServiceError("An ended plan cannot be changed.")
    if expect_next_due is not None and plan["next_due"] != str(expect_next_due):
        raise ServiceError("A visit was made from this plan after you opened the page, so nothing was changed. Reload it and check.")
    plan["summary"], rate, plan["interval_months"] = _fields(flat_rate=flat_rate, interval_months=interval_months, summary=summary)
    plan["flat_rate"] = str(rate)
    _save(org, plan_id, plan, user)
    db.session.commit()
    return get(org, plan_id)


def due(org, *, today=None) -> List[dict]:
    today = today or local_today()
    return [p for p in list_plans(org) if p["status"] == ACTIVE and date.fromisoformat(p["next_due"]) <= today]


def generate_due(org, *, user, today=None) -> dict:
    """One call per due plan. Safe to run twice: the same plan and date finds its call by token instead of making another."""
    _actor(user)
    today = today or local_today()
    made, found = [], []
    for plan in due(org, today=today):
        when = date.fromisoformat(plan["next_due"])
        token = f"mp-{plan['id']}-{when:%Y%m%d}"
        order = sw.create(org, user=user, client_id=plan["client_id"], location_id=plan["location_id"],
                          contact_id=plan["contact_id"], summary=f"{plan['summary']} (maintenance {when.isoformat()})",
                          details=plan["details"], assign_to=plan["assign_to"],
                          start=datetime(when.year, when.month, when.day, 9, 0) if plan["assign_to"] else None,
                          confirm_conflict=True, submission_token=token)
        if getattr(order, "replayed", False):
            found.append(order)
        else:
            sw.set_pricing(org, order.id, user=user, mode="FLAT_RATE", flat_rate=plan["flat_rate"])
            made.append(order)
        nxt, skipped = add_months(when, plan["interval_months"]), 0
        while nxt <= today:
            nxt, skipped = add_months(nxt, plan["interval_months"]), skipped + 1
        plan["next_due"], plan["visits"] = nxt.isoformat(), plan["visits"] + (0 if getattr(order, "replayed", False) else 1)
        plan["skipped"] += skipped
        _save(org, plan["id"], plan, user)
        db.session.commit()
    return {"made": made, "found": found}
