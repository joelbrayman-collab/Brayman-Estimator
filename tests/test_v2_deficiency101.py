"""V2-064 deficiencies under simultaneous presses from independent clients on a real file database: the same note, fix or dismissal
pressed at once is recorded once, distinct notes stay distinct, competing fixed/dismissed leave one resolution, a handover racing a
fix never lets the former technician's later press land, and hours are untouched. Synthetic only."""
from __future__ import annotations

import threading
import time

from tests.test_v2_cycle74 import PHONE, _served
from tests.test_v2_field_week_from_seed import week, _login, _Fresh  # noqa: F401


def _setup(week, monkeypatch):
    seed, out, app, office, tech, public = week
    from app.services import service_deficiencies as sd
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Before", "submission_token": "d101"})
    real = sd.deficiencies

    def slow(*a, **k):                    # holds every press between its reading and its writing, so all of them overlap
        found = real(*a, **k)
        time.sleep(0.35)
        return found

    monkeypatch.setattr(sd, "deficiencies", slow)
    return one


def _client(week, who):
    seed, out, app, *_ = week
    c = app.test_client()
    _login(c, app, who)
    return _Fresh(c)


def _race(app, calls):
    gate, out, errors = threading.Barrier(len(calls)), [None] * len(calls), []

    def go(i):
        with app.app_context():
            gate.wait(20)
            try:
                out[i] = calls[i]()
            except Exception as exc:  # reported
                errors.append(repr(exc)[:300])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(calls))]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    assert not errors, errors
    return out


def _events(one, action):
    from app import db
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=action).order_by(ServiceWorkOrderEvent.id).all()


def _note(c, one, text, headers=PHONE):
    return lambda: c.post(f"/field/service/{one}/deficiency", headers=headers, data={"text": text}).status_code


def _hours(one):
    from decimal import Decimal
    from app.models.service_job import ServiceJobEntry
    return sum((Decimal(str(e.hours)) for e in ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").all()), Decimal("0"))


def test_the_same_note_pressed_at_once_is_one_deficiency_and_different_notes_stay_distinct(week, monkeypatch):
    seed, out, app, *_ = week
    one = _setup(week, monkeypatch)
    cs = [_client(week, seed.TECH[0]) for _ in range(4)]
    _race(app, [_note(cs[0], one, "Loose bracket"), _note(cs[1], one, "Loose bracket"), _note(cs[2], one, "Cracked cover"), _note(cs[3], one, "Cracked cover")])
    notes = sorted(e.note for e in _events(one, "deficiency noted"))
    assert notes == ["Cracked cover", "Loose bracket"], notes
    assert str(_hours(one)) in ("1.5", "1.50")


def test_two_fixed_presses_at_once_record_one_fixed_and_two_dismissals_for_two_issues_record_two(week, monkeypatch):
    seed, out, app, *_ = week
    one = _setup(week, monkeypatch)
    from app.services import service_deficiencies as sd
    org = _org(one)
    a = sd.note(org, one, user=_user(seed.OFFICE[0]), text="Issue A")["id"]
    b = sd.note(org, one, user=_user(seed.OFFICE[0]), text="Issue B")["id"]
    techs = [_client(week, seed.TECH[0]) for _ in range(2)]
    _race(app, [lambda c=c: c.post(f"/field/service/{one}/deficiency/{a}/fixed", headers=PHONE, data={}).status_code for c in techs])
    assert len(_events(one, "deficiency fixed")) == 1
    offices = [_client(week, seed.OFFICE[0]) for _ in range(3)]
    _race(app, [lambda c=offices[0]: c.post(f"/service/{one}/deficiency/{b}/dismissed", data={"note": "Customer declined"}).status_code,
                lambda c=offices[1]: c.post(f"/service/{one}/deficiency/{b}/dismissed", data={"note": "Customer declined"}).status_code,
                lambda c=offices[2]: c.post(f"/service/{one}/deficiency/{a}/dismissed", data={"note": "Already fixed, late press"}).status_code])
    assert len(_events(one, "deficiency dismissed")) == 1                      # A was already fixed; only B is dismissed, once
    assert [d["state"] for d in sd.deficiencies(org, one)] == ["FIXED", "DISMISSED"]


def test_fixed_racing_dismissed_leaves_exactly_one_resolution(week, monkeypatch):
    seed, out, app, *_ = week
    one = _setup(week, monkeypatch)
    from app.services import service_deficiencies as sd
    org = _org(one)
    a = sd.note(org, one, user=_user(seed.OFFICE[0]), text="Issue A")["id"]
    tech, office = _client(week, seed.TECH[0]), _client(week, seed.OFFICE[0])
    _race(app, [lambda: tech.post(f"/field/service/{one}/deficiency/{a}/fixed", headers=PHONE, data={}).status_code,
                lambda: office.post(f"/service/{one}/deficiency/{a}/dismissed", data={"note": "Leave it"}).status_code])
    assert len(_events(one, "deficiency fixed")) + len(_events(one, "deficiency dismissed")) == 1


def test_a_fix_racing_a_handover_never_lets_the_former_technician_write_after_it(week, monkeypatch):
    seed, out, app, *_ = week
    one = _setup(week, monkeypatch)
    from app import db
    from app.models.user import User
    from app.services import service_deficiencies as sd
    org = _org(one)
    a = sd.note(org, one, user=_user(seed.OFFICE[0]), text="Issue A")["id"]
    new_id = User.query.filter_by(email=seed.OFFICE[0]).one().id
    office, tech = week[3], _client(week, seed.TECH[0])
    url, form = _served(office, f"/service/{one}", "contains(@action,'/assign')")
    _race(app, [lambda: tech.post(f"/field/service/{one}/deficiency/{a}/fixed", headers=PHONE, data={}).status_code,
                lambda: office.post(url, data={**form, "assign_to": str(new_id), "confirm_conflict": "1"}).status_code])
    fixed, handed = _events(one, "deficiency fixed"), _events(one, "handed over")
    assert len(handed) == 1 and len(fixed) <= 1
    if fixed:
        assert fixed[0].id < handed[0].id          # the fix landed while the technician still had the call; never after the handover
    tech.post(f"/field/service/{one}/deficiency", headers=PHONE, data={"text": "Late note"})
    assert all(e.note != "Late note" for e in _events(one, "deficiency noted")), ([(e.id, e.actor_name, e.note) for e in _events(one, "deficiency noted")], [(e.id, e.actor_name) for e in handed])
    assert str(_hours(one)) in ("1.5", "1.50")


def _org(one):
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    return db.session.get(ServiceWorkOrder, one).organization_id


def _user(email):
    from app.models.user import User
    return User.query.filter_by(email=email).one()
