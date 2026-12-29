"""Office service-call moves: Customer confirmed and Completed cannot be reached by a plain Move; the named, cycle-bound approval is the
only way to confirm; pricing is fixed once approved; competing moves make one event. Synthetic only."""
from __future__ import annotations

import threading
import time

from tests.service_forms import current_state
from tests.test_v2_cycle74 import PHONE, _served, _work_done_form
from tests.test_v2_field_week_from_seed import week, _login, _Fresh  # noqa: F401


def _status(one):
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    db.session.expire_all()
    return db.session.get(ServiceWorkOrder, one).status


def _events(one, action):
    from app import db
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=action).all()


def _waiting(week):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Work", "submission_token": "c103"})
    url, form = _work_done_form(tech, one)
    tech.post(url, headers=PHONE, data=form)
    assert _status(one) == "AWAITING_APPROVAL"
    office.post(f"/service/{one}/pricing", data={"mode": "FLAT_RATE", "flat_rate": "450", **current_state(one)})
    return one


def test_a_plain_move_cannot_confirm_or_complete_and_the_page_offers_neither(week):
    seed, out, app, office, tech, public = week
    one = _waiting(week)
    page = office.get(f"/service/{one}").get_data(as_text=True)
    assert 'data-move="CONFIRMED"' not in page and 'data-move="COMPLETED"' not in page
    r = office.post(f"/service/{one}/move", data={"to": "CONFIRMED", **current_state(one)}, follow_redirects=True)
    assert _status(one) == "AWAITING_APPROVAL" and b"cannot be moved there by hand" in r.data
    assert not _events(one, "moved") or all(e.to_status != "CONFIRMED" for e in _events(one, "moved"))
    # the named approval needs a name and the page's cycle
    url, form = _served(office, f"/service/{one}", "@data-customer-approval")
    old_form = dict(form)
    office.post(url, data={**form, "approved_by": " "})
    assert _status(one) == "AWAITING_APPROVAL"
    office.post(url, data={**form, "approved_by": "Pat Lee"})
    assert _status(one) == "CONFIRMED"
    assert [e.note for e in _events(one, "moved") if e.to_status == "CONFIRMED"] == ["Approved by Pat Lee"]
    assert old_form["seen_cycle"] == form["seen_cycle"]
    r = office.post(f"/service/{one}/move", data={"to": "COMPLETED", **current_state(one)}, follow_redirects=True)
    assert _status(one) == "CONFIRMED" and b"cannot be moved there by hand" in r.data


def test_a_stale_move_after_a_send_back_does_nothing_and_a_fresh_one_works(week):
    seed, out, app, office, tech, public = week
    one = _waiting(week)
    page = office.get(f"/service/{one}").get_data(as_text=True)
    assert 'data-move="IN_PROGRESS"' in page
    url, form = _served(office, f"/service/{one}", "@data-send-back")
    old_move_url, old_move = _served(office, f"/service/{one}", "contains(@action,'/move')")
    assert old_move["seen_status"] == "AWAITING_APPROVAL" and "seen_cycle" in old_move
    office.post(url, data={**form, "reason": "Recheck"})
    assert _status(one) == "IN_PROGRESS"
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "2", "note": "Redo", "submission_token": "c103b"})
    durl, dform = _work_done_form(tech, one)
    tech.post(durl, headers=PHONE, data=dform)
    assert _status(one) == "AWAITING_APPROVAL"
    r = office.post(old_move_url, data=old_move, follow_redirects=True)      # old tab: served before the call went round again
    assert _status(one) == "AWAITING_APPROVAL" and b"changed" in r.data
    new_url, new = _served(office, f"/service/{one}", "contains(@action,'/move')")
    office.post(new_url, data=new)
    assert _status(one) == "IN_PROGRESS"


def test_pricing_is_fixed_after_the_customer_approves_even_from_an_old_tab(week):
    seed, out, app, office, tech, public = week
    one = _waiting(week)
    p_url, p_form = _served(office, f"/service/{one}", "contains(@action,'/pricing')")
    url, form = _served(office, f"/service/{one}", "@data-customer-approval")
    office.post(url, data={**form, "approved_by": "Pat Lee"})
    assert _status(one) == "CONFIRMED"
    r = office.post(p_url, data={**p_form, "mode": "FLAT_RATE", "flat_rate": "660"}, follow_redirects=True)         # the old tab: stale
    assert b"changed since you opened" in r.data
    p_url, p_form = _served(office, f"/service/{one}", "contains(@action,'/pricing')")                              # a fresh page: locked
    r = office.post(p_url, data={**p_form, "mode": "FLAT_RATE", "flat_rate": "660"}, follow_redirects=True)
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    db.session.expire_all()
    assert str(db.session.get(ServiceWorkOrder, one).flat_rate_amount) in ("450", "450.00") and b"pricing cannot be changed" in r.data
    assert len(_events(one, "pricing set")) == 1


def test_simultaneous_moves_and_competing_moves_make_one_event(week, monkeypatch):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    from app.services import service_work_orders as sw
    real = sw.get

    def slow(*a, **k):
        found = real(*a, **k)
        time.sleep(0.35)
        return found

    monkeypatch.setattr(sw, "get", slow)
    clients = []
    for _ in range(3):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        clients.append(_Fresh(c))
    seen = current_state(one)
    gate, errors = threading.Barrier(3), []

    def go(i):
        with app.app_context():
            gate.wait(20)
            try:
                clients[i].post(f"/service/{one}/move", data={"to": "AWAITING_APPROVAL", **seen})
            except Exception as exc:
                errors.append(repr(exc)[:200])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(3)]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    assert not errors, errors
    assert len([e for e in _events(one, "moved") if e.to_status == "AWAITING_APPROVAL"]) == 1
