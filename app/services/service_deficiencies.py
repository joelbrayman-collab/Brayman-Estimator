"""V2-064 deficiencies on a service call (no Project, no schema change).

A deficiency is something left to put right before the call can be closed. It lives in the call's own append-only history:
a "deficiency noted" event IS the deficiency (its id is the deficiency's id), and a later "deficiency fixed" or "deficiency
dismissed" event whose note starts with "#<id>" closes it. The newest word wins and nothing is ever edited or deleted.

Who: the technician assigned to the call, or the Office, may note one or mark it fixed. Only the Office may dismiss one (with a
reason), because that is a decision to leave the work as it is. Closeout is refused while any is open. Pressing a button twice
changes nothing the second time. Another company's call and a deficiency of another call are "Not found"."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import List

from app import db
from app.models.service_work_order import SWO_CANCELLED, SWO_COMPLETED, ServiceWorkOrderEvent
from app.services import service_work_orders as sw
from app.services.company_claim import serialised
from app.services.service_work_orders import ServiceError, _actor

NOTED, FIXED, DISMISSED = "deficiency noted", "deficiency fixed", "deficiency dismissed"
OPEN_STATE, FIXED_STATE, DISMISSED_STATE = "OPEN", "FIXED", "DISMISSED"
TWIN_SECONDS = 120
_REF = re.compile(r"^#(\d+)\b")


def _allowed(order, user, *, as_technician):
    """The Field may act only on the call assigned to them now; the Office on any open call of its own company."""
    if as_technician and (order.assigned_user_id is None or int(order.assigned_user_id) != int(getattr(user, "id", 0) or 0)):
        raise ServiceError("This call is no longer assigned to you.")
    if order.status in (SWO_COMPLETED, SWO_CANCELLED):
        raise ServiceError("This call is closed, so its deficiencies cannot change.")


def deficiencies(org, order_id) -> List[dict]:
    order = sw.get(org, order_id)
    events = (ServiceWorkOrderEvent.query.filter_by(organization_id=org, work_order_id=order.id)
              .filter(ServiceWorkOrderEvent.action.in_((NOTED, FIXED, DISMISSED))).order_by(ServiceWorkOrderEvent.id).all())
    out = {}
    for e in events:
        if e.action == NOTED:
            out[e.id] = {"id": e.id, "text": e.note or "", "noted_by": e.actor_name, "noted_at": e.occurred_at,
                         "state": OPEN_STATE, "resolved_by": None, "resolved_note": None}
            continue
        m = _REF.match(e.note or "")
        row = out.get(int(m.group(1))) if m else None
        if row is not None and row["state"] == OPEN_STATE:
            row["state"] = FIXED_STATE if e.action == FIXED else DISMISSED_STATE
            row["resolved_by"], row["resolved_note"] = e.actor_name, (e.note or "")[m.end():].strip(" :")
    return list(out.values())


def open_count(org, order_id) -> int:
    return sum(1 for d in deficiencies(org, order_id) if d["state"] == OPEN_STATE)


@serialised
def note(org, order_id, *, user, text, as_technician=False, seen_cycle=None) -> dict:
    _actor(user)
    order = sw.get(org, order_id)
    _allowed(order, user, as_technician=as_technician)
    sw.check_cycle(org, order.id, seen_cycle)  # a page served before the call was handed over, done or sent back is stale
    text = " ".join((text or "").split())
    if not text:
        raise ServiceError("Say what still needs putting right.")
    if len(text) > 300:
        raise ServiceError("Keep it to 300 characters: what is wrong and where.")
    recent = datetime.utcnow() - timedelta(seconds=TWIN_SECONDS)
    twin = next((d for d in deficiencies(org, order.id) if d["state"] == OPEN_STATE and d["text"] == text
                 and d["noted_by"] == _actor(user) and d["noted_at"] >= recent), None)
    if twin is not None:
        db.session.rollback()  # lets go of the company claim
        return dict(twin, replayed=True)  # a double tap: the same deficiency, not a second one
    sw._event(org, order, NOTED, user, note=text)
    db.session.commit()
    row = deficiencies(org, order.id)[-1]
    return dict(row, replayed=False)


@serialised
def resolve(org, order_id, deficiency_id, *, user, outcome, note_text="", as_technician=False, seen_cycle=None) -> dict:
    _actor(user)
    order = sw.get(org, order_id)
    if outcome not in ("fixed", "dismissed"):
        raise ServiceError("Unknown choice.")
    if outcome == "dismissed" and as_technician:
        raise ServiceError("Only the office can leave a deficiency as it is.")
    _allowed(order, user, as_technician=as_technician)
    sw.check_cycle(org, order.id, seen_cycle)
    row = next((d for d in deficiencies(org, order.id) if str(d["id"]) == str(deficiency_id)), None)
    if row is None:
        raise ServiceError("Not found.")
    if row["state"] != OPEN_STATE:
        db.session.rollback()  # lets go of the company claim
        return dict(row, replayed=True)  # already fixed or dismissed: nothing more is recorded
    detail = " ".join((note_text or "").split())[:300]
    if outcome == "dismissed" and not detail:
        raise ServiceError("Say why it is being left as it is.")
    sw._event(org, order, FIXED if outcome == "fixed" else DISMISSED, user, note=f"#{row['id']}" + (f" {detail}" if detail else ""))
    db.session.commit()
    return dict(next(d for d in deficiencies(org, order.id) if d["id"] == row["id"]), replayed=False)
