"""Service dispatch to mobile Field: a call handed to someone else is closed to its former technician (reads and writes), two
simultaneous handovers make one, a retried assignment replays, and no project is made. Synthetic only."""
from __future__ import annotations

import threading

from tests.test_v2_cycle74 import PHONE, _ok, _served
from tests.test_v2_field_week_from_seed import week, _login  # noqa: F401


def _state(call_id):
    from app import db
    from app.models import Project
    from app.models.service_job import ServiceJobEntry
    from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent

    db.session.expire_all()
    o = db.session.get(ServiceWorkOrder, call_id)
    return (o.status, o.assigned_user_id,
            ServiceWorkOrderEvent.query.filter_by(work_order_id=call_id, action="handed over").count(),
            ServiceJobEntry.query.filter_by(work_order_id=call_id).count(), Project.query.count())


def _handover_form(office, call_id):
    return _served(office, f"/service/{call_id}", "contains(@action,'/assign')")


def _start(week):
    """The call on the phone, started, with one hour entered by the technician."""
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Before handover", "submission_token": "h100-1"})
    return one


def test_the_former_technician_cannot_read_or_write_a_call_handed_to_someone_else(week):
    seed, out, app, office, tech, public = week
    from app.models.user import User
    one = _start(week)
    status0, assignee0, handed0, entries0, projects0 = _state(one)
    assert status0 == "IN_PROGRESS"
    url, form = _handover_form(office, one)
    new_id = User.query.filter_by(email=seed.OFFICE[0]).one().id
    _ok(office.post(url, data={**form, "assign_to": str(new_id), "confirm_conflict": "1"}))
    status, assignee, handed, entries, projects = _state(one)
    assert assignee == new_id and handed == 1 and entries == entries0 and projects == projects0  # one job, no dummy project
    # the former technician: the phone no longer lists it, and every write is refused with nothing saved
    page = tech.get("/field/today", headers=PHONE).get_data(as_text=True)
    assert f"/field/service/{one}/" not in page
    for path, data in ((f"/field/service/{one}/entry/time", {"hours": "2", "note": "late", "submission_token": "h100-2"}),
                       (f"/field/service/{one}/entry/part", {"description": "Fuse", "quantity": "1", "submission_token": "h100-3"}),
                       (f"/field/service/{one}/done", {}), (f"/field/service/{one}/start", {})):
        tech.post(path, headers=PHONE, data=data)
    after = _state(one)
    assert after[3] == entries0 and after[0] == "IN_PROGRESS" and after[1] == new_id, after
    from decimal import Decimal
    from app.models.service_job import ServiceJobEntry
    hours = sum((Decimal(str(e.hours)) for e in ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").all()), Decimal("0"))
    assert hours == Decimal("1")                                        # only the hour entered before the handover; the late 2 h never landed
    assert tech.get(f"/service/{one}").status_code in (302, 403, 404)   # the office page is closed to a technician as well


def test_two_simultaneous_handovers_and_a_retry_make_one_handover(week, monkeypatch):
    seed, out, app, office, tech, public = week
    from app.models.user import User
    one = _start(week)
    url, form = _handover_form(office, one)
    new_id = User.query.filter_by(email=seed.OFFICE[0]).one().id
    from app.services import service_work_orders as sw
    real_member = sw._member

    def slow_member(*a, **k):                       # holds every press between its checks and its save, so all of them overlap
        import time
        found = real_member(*a, **k)
        time.sleep(0.4)
        return found

    monkeypatch.setattr(sw, "_member", slow_member)
    clients = []
    for _ in range(4):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        clients.append(c)
    gate, codes, errors = threading.Barrier(4), [None] * 4, []

    def go(i):
        with app.app_context():
            gate.wait(20)
            try:
                codes[i] = clients[i].post(url, data={**form, "assign_to": str(new_id), "confirm_conflict": "1"}).status_code
            except Exception as exc:  # reported
                errors.append(repr(exc)[:300])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert not errors, errors
    status, assignee, handed, entries, projects = _state(one)
    assert assignee == new_id and handed == 1, (codes, handed)
    # a retry from the old page (same seen_assignee) after the handover is refused and changes nothing
    r = office.post(url, data={**form, "assign_to": str(new_id), "confirm_conflict": "1"}, follow_redirects=True)
    assert _state(one)[2] == 1 and b"Someone else changed who this call is assigned to" in r.data
