"""Office service-call actions are tied to the page they came from: the named approval (cycle and price), cancellation (state and
cycle, one event for a repeated or simultaneous press, reason kept), and a price change from an old tab. Synthetic only."""
from __future__ import annotations

import threading
import time

from tests.service_forms import current_state
from tests.test_v2_cycle74 import PHONE, _served, _work_done_form
from tests.test_v2_field_week_from_seed import week, _login, _Fresh  # noqa: F401


def _row(one):
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    db.session.expire_all()
    return db.session.get(ServiceWorkOrder, one)


def _events(one, action):
    from app import db
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=action).all()


def _waiting(week, price="450"):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Work", "submission_token": "f104"})
    url, form = _work_done_form(tech, one)
    tech.post(url, headers=PHONE, data=form)
    office.post(f"/service/{one}/pricing", data={"mode": "FLAT_RATE", "flat_rate": price, **current_state(one)})
    assert _row(one).status == "AWAITING_APPROVAL"
    return one


def _approval(office, one):
    return _served(office, f"/service/{one}", "@data-customer-approval")


def test_approval_without_its_numbers_or_from_a_stale_tab_is_refused_and_a_fresh_one_works(week):
    seed, out, app, office, tech, public = week
    one = _waiting(week)
    old_url, old = _approval(office, one)
    assert "seen_cycle" in old and "seen_pricing" in old
    back_url, back = _served(office, f"/service/{one}", "@data-send-back")
    office.post(back_url, data={**back, "reason": "Recheck"})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "2", "note": "Redo", "submission_token": "f104b"})
    durl, dform = _work_done_form(tech, one)
    tech.post(durl, headers=PHONE, data=dform)
    assert _row(one).status == "AWAITING_APPROVAL"
    r = office.post(old_url, data={**old, "approved_by": "Pat Lee"}, follow_redirects=True)                 # legacy145/named146: stale tab
    assert _row(one).status == "AWAITING_APPROVAL" and b"changed after you opened" in r.data
    r = office.post(old_url, data={"approved_by": "Pat Lee"}, follow_redirects=True)                          # an HTTP post with no numbers
    assert _row(one).status == "AWAITING_APPROVAL" and b"tied to the work and the price" in r.data
    r = office.post(old_url, data={**old, "seen_pricing": "", "approved_by": "Pat Lee"}, follow_redirects=True)
    assert _row(one).status == "AWAITING_APPROVAL"
    new_url, new = _approval(office, one)
    office.post(new_url, data={**new, "approved_by": "Pat Lee"})
    assert _row(one).status == "CONFIRMED" and len(_events(one, "moved")) >= 1
    assert [e.note for e in _events(one, "moved") if e.to_status == "CONFIRMED"] == ["Approved by Pat Lee"]


def test_a_stale_approval_or_price_after_the_price_changed_is_refused_and_the_price_stands(week):
    seed, out, app, office, tech, public = week
    one = _waiting(week, "450")
    tab1_p = _served(office, f"/service/{one}", "contains(@action,'/pricing')")
    tab2_p = _served(office, f"/service/{one}", "contains(@action,'/pricing')")
    tab2_a = _approval(office, one)
    office.post(tab1_p[0], data={**tab1_p[1], "mode": "FLAT_RATE", "flat_rate": "660"})                       # tab 1 changes 450 to 660
    assert str(_row(one).flat_rate_amount) in ("660", "660.00")
    r = office.post(tab2_a[0], data={**tab2_a[1], "approved_by": "Pat Lee"}, follow_redirects=True)           # oldapproval143
    assert _row(one).status == "AWAITING_APPROVAL" and b"price on this call changed" in r.data
    r = office.post(tab2_p[0], data={**tab2_p[1], "mode": "FLAT_RATE", "flat_rate": "555"}, follow_redirects=True)  # oldprice144
    assert str(_row(one).flat_rate_amount) in ("660", "660.00") and b"price on this call changed" in r.data
    assert len(_events(one, "pricing set")) == 2
    r = office.post(tab2_p[0], data={"mode": "FLAT_RATE", "flat_rate": "555"}, follow_redirects=True)          # no number at all
    assert str(_row(one).flat_rate_amount) in ("660", "660.00")
    fresh_a = _approval(office, one)                                                                           # retry from a fresh page
    office.post(fresh_a[0], data={**fresh_a[1], "approved_by": "Pat Lee"})
    assert _row(one).status == "CONFIRMED" and str(_row(one).flat_rate_amount) in ("660", "660.00")


def _cancel_form(office, one):
    return _served(office, f"/service/{one}", "contains(@action,'/cancel')")


def test_a_cancel_tab_served_before_the_work_moved_on_cannot_cancel_it(week):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    url, form = _cancel_form(office, one)                                                                     # oldcancel142
    assert form["seen_status"] == _row(one).status and "seen_cycle" in form
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Work", "submission_token": "f104c"})
    tech.post(f"/field/service/{one}/entry/part", headers=PHONE, data={"description": "Fuse", "quantity": "1", "submission_token": "f104d"})
    durl, dform = _work_done_form(tech, one)
    tech.post(durl, headers=PHONE, data=dform)
    r = office.post(url, data={**form, "reason": "Stale cancel"}, follow_redirects=True)
    assert _row(one).status == "AWAITING_APPROVAL" and not _events(one, "cancelled") and b"changed since you opened" in r.data
    r = office.post(url, data={"reason": "No numbers"}, follow_redirects=True)                                # an HTTP post with no state
    assert _row(one).status == "AWAITING_APPROVAL" and not _events(one, "cancelled")
    nurl, nform = _cancel_form(office, one)                                                                   # fresh: works, reason and history kept
    office.post(nurl, data={**nform, "reason": "Customer called it off"})
    row = _row(one)
    assert row.status == "CANCELLED" and row.cancel_reason == "Customer called it off"
    assert [e.note for e in _events(one, "cancelled")] == ["Customer called it off"]
    assert len(_events(one, "work done")) == 1 and _events(one, "started")                                   # the history stays


def test_a_cancel_tab_served_before_a_handover_cannot_cancel(week):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    url, form = _cancel_form(office, one)                                                                     # transfercancel149
    from app.models.user import User
    aurl, aform = _served(office, f"/service/{one}", "contains(@action,'/assign')")
    office.post(aurl, data={**aform, "assign_to": str(User.query.filter_by(email=seed.OFFICE[0]).one().id), "confirm_conflict": "1"})
    assert _events(one, "handed over")
    office.post(url, data={**form, "reason": "Stale"})
    assert _row(one).status == "IN_PROGRESS" and not _events(one, "cancelled")


def _race(app, who, calls):
    clients = []
    for _ in calls:
        c = app.test_client()
        _login(c, app, who)
        clients.append(_Fresh(c))
    gate, errors = threading.Barrier(len(calls)), []

    def go(i):
        with app.app_context():
            gate.wait(20)
            try:
                calls[i](clients[i])
            except Exception as exc:
                errors.append(repr(exc)[:200])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(calls))]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    assert not errors, errors


def test_simultaneous_cancels_make_one_event(week, monkeypatch):
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    url, form = _cancel_form(office, one)
    from app.services import service_work_orders as sw
    real = sw.get

    def slow(*a, **k):
        found = real(*a, **k)
        time.sleep(0.35)
        return found

    monkeypatch.setattr(sw, "get", slow)
    _race(app, seed.OFFICE[0], [lambda c: c.post(url, data={**form, "reason": "Pair"}) for _ in range(3)])   # paircancel148
    assert len(_events(one, "cancelled")) == 1 and _row(one).status == "CANCELLED"


def test_simultaneous_named_approvals_make_one_confirmation(week, monkeypatch):
    seed, out, app, office, tech, public = week
    one = _waiting(week)
    url, form = _approval(office, one)
    from app.services import service_work_orders as sw
    real = sw.get

    def slow(*a, **k):
        found = real(*a, **k)
        time.sleep(0.35)
        return found

    monkeypatch.setattr(sw, "get", slow)
    _race(app, seed.OFFICE[0], [lambda c: c.post(url, data={**form, "approved_by": "Pat Lee"}) for _ in range(3)])   # pairapprove150
    assert len([e for e in _events(one, "moved") if e.to_status == "CONFIRMED"]) == 1 and _row(one).status == "CONFIRMED"
