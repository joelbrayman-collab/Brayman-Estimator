"""V2-105 sequential use on the SYNTHETIC seed: the two Field module 10 exercises run one after the other. SC-0001 (the clinic call,
already started) is finished by the first; the Office then dispatches SC-0002 (Burst pipe), and the deficiencies exercise uses that.
Each test builds its own disposable seed. Nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from decimal import Decimal as D

from lxml import html as lxml_html

from tests.service_forms import submit
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_field_week_from_seed import (PHONE, _approve_waiting_entries, _ok, _start_on_phone, _tech_id, _today_at,  # noqa: F401
                                                week)


def _lesson_text(key):
    from app.training import content as C
    for m in C.modules():
        for lesson in m.lessons:
            if lesson.key == key:
                return lesson.exercise + " " + " ".join(s.title + s.do + s.expect for s in lesson.steps)
    raise AssertionError(key)


def test_the_exercises_name_the_call_each_one_uses_and_never_reuse_a_finished_call(week):
    seed, out, app, office, tech, public = week
    assert out["call"] == "SC-0001" and out["walk_in"] == "SC-0002"
    first, defic = _lesson_text("f10-service-call"), _lesson_text("f10-deficiencies")
    assert "SC-0001" in first and "SC-0002" in defic
    assert "Do not use SC-0001" in defic  # it names the finished call only to rule it out
    off_defic = _lesson_text("c18-deficiencies")
    assert "SC-0002" in off_defic and "Assign" in off_defic and "press Save" in off_defic and "SC-0001 is not used" in off_defic
    assert "after the technician has pressed Work done on SC-0001" in _lesson_text("c18-service-call")


def test_sc0001_is_finished_then_the_office_dispatches_sc0002_and_the_deficiency_holds_its_close_out(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_deficiencies as sd
    one, two = out["call_id"], out["walk_in_id"]
    # Field lesson 1 on SC-0001 (already started by the seed): hours and Work done, then the office runs it to paid and closed.
    assert b"No heat in the clinic" in tech.get("/field/today", headers=PHONE).data
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Replaced thermostat", "submission_token": "s72-1"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    _ok(office.post(f"/service/{one}/pricing", data={"mode": "TIME_MATERIALS", **_state(one)}))
    _approve_waiting_entries(office, one)
    _ok(office.post(f"/service/{one}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(one)}))
    _ok(office.post(f"/service/{one}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(one)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=one).one()
    _ok(submit(office, f"/service/{one}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": "s72-p1"}))
    assert b"closed out" in office.post(f"/service/{one}/closeout", data=_state(one), follow_redirects=True).data.lower()
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, one).status == "COMPLETED"
    # SC-0001 no longer offers the phone anything: the second exercise needs another call
    page = lxml_html.fromstring(tech.get("/field/today", headers=PHONE).data)
    assert not page.xpath(f"//form[contains(@action,'/field/service/{one}/deficiency')]")
    assert not page.xpath("//*[@data-service-deficiencies]")
    # Office dispatch of SC-0002 (the control the lesson names), then Field lesson 2 on it
    assert b"Burst pipe" not in tech.get("/field/today", headers=PHONE).data
    _ok(office.post(f"/service/{two}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    assert b"Burst pipe" in tech.get("/field/today", headers=PHONE).data
    _ok(_start_on_phone(tech, two))
    _ok(tech.post(f"/field/service/{two}/deficiency", headers=PHONE, data={"text": "Trap not tightened"}))
    _ok(tech.post(f"/field/service/{two}/entry/time", headers=PHONE, data={"hours": "1", "note": "Replaced section", "submission_token": "s72-2"}))
    _ok(tech.post(f"/field/service/{two}/done", headers=PHONE))
    org = db.session.get(ServiceWorkOrder, two).organization_id
    assert sd.open_count(org, two) == 1
    _ok(office.post(f"/service/{two}/pricing", data={"mode": "FLAT_RATE", "flat_rate": "400", **_state(two)}))
    _approve_waiting_entries(office, two)
    _ok(office.post(f"/service/{two}/customer-approval", data={"approved_by": "Baker", **_state(two)}))
    _ok(office.post(f"/service/{two}/invoice", data={"tax_percent": "13", "billed_to_email": "bakery@synthetic.test", **_state(two)}))
    db.session.expire_all()
    inv2 = ServiceJobInvoice.query.filter_by(work_order_id=two).one()
    assert inv2.total == D("452.00")
    _ok(submit(office, f"/service/{two}/payments", data={"amount": "452.00", "method": "CHEQUE", "submission_token": "s72-p2"}))
    held = office.post(f"/service/{two}/closeout", data=_state(two), follow_redirects=True)
    assert b"closed out" not in held.data.lower() and b"deficiency is still open" in held.data
    # the office marks the item fixed on the page's own control, and the same press twice changes nothing
    did = sd.deficiencies(org, two)[0]["id"]
    for _ in range(2):
        _ok(office.post(f"/service/{two}/deficiency/{did}/fixed", data={}))
    assert sd.open_count(org, two) == 0
    assert b"closed out" in office.post(f"/service/{two}/closeout", data=_state(two), follow_redirects=True).data.lower()
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, two).status == "COMPLETED"
