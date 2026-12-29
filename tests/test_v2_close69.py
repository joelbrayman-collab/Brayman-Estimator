"""V2-064 deficiencies and completion on a service call (Field and Office), and the walkthrough's company scope. Synthetic only."""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from tests.service_forms import confirm_args as _confirm_args
from app import db
from app.models.service_job import ServiceJobEntry
from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent
from app.services import service_deficiencies as sd
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.service_work_orders import ServiceError
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_trades64 import _party, _rated


def _call(world, tag, tech, *, started=True, hour=9):
    org, admin_user = world["org"], world["admin"]
    c, loc, contact = _party(org, tag)
    order = sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary=f"{tag} repair", assign_to=tech.id,
                      start=datetime(2026, 11, 2, hour, 0))
    sw.set_pricing(org, order.id, user=admin_user, mode="FLAT_RATE", flat_rate="300")
    if started:
        sw.technician_advance(org, order.id, user=tech, to_status="IN_PROGRESS")
    return order.id


def test_deficiencies_are_noted_once_fixed_once_and_only_the_office_may_leave_one_as_it_is(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Def Tech", "def.tech@example.invalid", True)
    other = _add(admin, "Other Tech", "other.tech@example.invalid", True)
    oid = _call(world, "Def", tech)
    first = sd.note(org, oid, user=tech, text="Trim not fitted", as_technician=True)
    twin = sd.note(org, oid, user=tech, text="  Trim   not fitted ", as_technician=True)  # a double tap
    assert twin["id"] == first["id"] and twin["replayed"] and len(sd.deficiencies(org, oid)) == 1
    for bad, msg in ((" ", "Say what"), ("x" * 301, "300 characters")):
        with pytest.raises(ServiceError, match=msg):
            sd.note(org, oid, user=tech, text=bad, as_technician=True)
    with pytest.raises(ServiceError, match="no longer assigned"):
        sd.note(org, oid, user=other, text="Not mine", as_technician=True)  # another technician's call
    second = sd.note(org, oid, user=admin_user, text="Paint touch-up")
    assert sd.open_count(org, oid) == 2
    # the technician fixes theirs; the second press changes nothing
    done = sd.resolve(org, oid, first["id"], user=tech, outcome="fixed", as_technician=True, note_text="Fitted")
    again = sd.resolve(org, oid, first["id"], user=tech, outcome="fixed", as_technician=True)
    assert done["state"] == "FIXED" and again["replayed"] and again["state"] == "FIXED"
    assert ServiceWorkOrderEvent.query.filter_by(organization_id=org, work_order_id=oid, action=sd.FIXED).count() == 1
    with pytest.raises(ServiceError, match="Only the office"):
        sd.resolve(org, oid, second["id"], user=tech, outcome="dismissed", as_technician=True, note_text="skip")
    with pytest.raises(ServiceError, match="why"):
        sd.resolve(org, oid, second["id"], user=admin_user, outcome="dismissed")
    left = sd.resolve(org, oid, second["id"], user=admin_user, outcome="dismissed", note_text="Customer will paint")
    assert left["state"] == "DISMISSED" and left["resolved_note"] == "Customer will paint" and sd.open_count(org, oid) == 0
    with pytest.raises(ServiceError, match="Not found"):
        sd.resolve(org, oid, 99999, user=admin_user, outcome="fixed")
    # a deficiency of one call cannot be closed through another call, and another company sees neither
    oid2 = _call(world, "Def2", tech, hour=15)
    live = sd.note(org, oid2, user=tech, text="Leak at trap", as_technician=True)
    with pytest.raises(ServiceError, match="Not found"):
        sd.resolve(org, oid, live["id"], user=admin_user, outcome="fixed")
    assert sd.open_count(org, oid2) == 1
    with pytest.raises(ServiceError, match="Not found"):
        sd.deficiencies("default", oid2)
    with pytest.raises(ServiceError, match="Not found"):
        sd.note("default", oid2, user=admin_user, text="x")


def test_an_open_deficiency_blocks_closeout_and_a_closed_call_cannot_change(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Close Tech", "close.tech@example.invalid", True)
    _rated(org, admin_user, tech, "26")
    oid = _call(world, "Close", tech)
    t = sj.add_time(org, oid, user=tech, hours="2", work_date=date(2026, 11, 2))
    sj.review_entry(org, oid, t.id, user=admin_user, approve=True)
    defect = sd.note(org, oid, user=tech, text="Cover plate loose", as_technician=True)
    sw.technician_advance(org, oid, user=tech, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(org, oid, user=admin_user, approved_by_name="Pat Owner", **_confirm_args(oid))
    sj.create_invoice(org, oid, user=admin_user, tax_percent="13", billed_to_email="pat@example.invalid")
    sj.record_payment(org, oid, user=admin_user, amount="339", method="CASH", submission_token="cl-1")
    check = sj.closeout_check(org, oid)
    assert any("deficiency is still open" in b for b in check["blockers"])
    with pytest.raises(ServiceError, match="deficiency is still open"):
        sj.close_out(org, oid, user=admin_user)
    assert db.session.get(ServiceWorkOrder, oid).status == "CONFIRMED"
    sd.resolve(org, oid, defect["id"], user=admin_user, outcome="fixed", note_text="Tightened")
    assert sj.close_out(org, oid, user=admin_user)["order"].status == "COMPLETED"
    with pytest.raises(ServiceError, match="closed"):
        sd.note(org, oid, user=admin_user, text="Too late")
    with pytest.raises(ServiceError, match="closed"):
        sd.resolve(org, oid, defect["id"], user=admin_user, outcome="fixed")


def test_the_field_and_office_screens_note_and_fix_it_once_and_refuse_the_wrong_people(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Screen Tech", "dscreen.tech@example.invalid", True)
    other = _add(admin, "Rival Tech", "rival.tech@example.invalid", True)
    oid = _call(world, "Screen", tech)
    _fresh()
    phone = _client_for(app, tech)
    for _ in range(2):
        phone.post(f"/field/service/{oid}/deficiency", data={"text": "Door rubs on frame"}, follow_redirects=True)
    page = phone.get("/field/today")
    assert b"Door rubs on frame" in page.data and b"data-deficiency-fixed" in page.data
    assert len(sd.deficiencies(org, oid)) == 1
    did = sd.deficiencies(org, oid)[0]["id"]
    # another technician and the wrong call: nothing changes
    _fresh()
    rival = _client_for(app, other)
    rival.post(f"/field/service/{oid}/deficiency", data={"text": "Sneaky"}, follow_redirects=True)
    rival.post(f"/field/service/{oid}/deficiency/{did}/fixed", data={}, follow_redirects=True)
    assert len(sd.deficiencies(org, oid)) == 1 and sd.deficiencies(org, oid)[0]["state"] == "OPEN"
    # the phone has no office route
    _fresh()
    phone = _client_for(app, tech)
    for url in (f"/service/{oid}/deficiency", f"/service/{oid}/deficiency/{did}/dismissed", f"/service/{oid}/deficiency/{did}/fixed"):
        assert phone.post(url, data={"text": "x", "note": "x"}).status_code in (302, 403, 404), url
    assert sd.deficiencies(org, oid)[0]["state"] == "OPEN"
    # the office sees it, the technician fixes it (twice: once), and the office page shows who and when
    _fresh()
    admin = _client_for(app, admin_user)
    assert b"Door rubs on frame" in admin.get(f"/service/{oid}").data
    _fresh()
    phone = _client_for(app, tech)
    for _ in range(2):
        phone.post(f"/field/service/{oid}/deficiency/{did}/fixed", data={"note": "Planed"}, follow_redirects=True)
    assert sd.deficiencies(org, oid)[0]["state"] == "FIXED"
    assert ServiceWorkOrderEvent.query.filter_by(organization_id=org, work_order_id=oid, action=sd.FIXED).count() == 1
    _fresh()
    admin = _client_for(app, admin_user)
    html = admin.get(f"/service/{oid}").data
    assert b"data-state=\"FIXED\"" in html
    assert admin.post(f"/service/{oid}/deficiency/{did}/explode", data={}).status_code == 404
    r = admin.post(f"/service/{oid}/deficiency", data={"text": "Office note"}, follow_redirects=True)
    assert b"Deficiency noted" in r.data and sd.open_count(org, oid) == 1


def test_the_walkthrough_company_comes_from_the_token_and_the_default_logo_is_the_default_companys_only(app):
    from flask import current_app
    from app.routes import walkthrough as wt
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    with current_app.test_request_context("/"):
        mine = SimpleNamespace(organization=SimpleNamespace(id=DEFAULT_ORGANIZATION_ID))
        theirs = SimpleNamespace(organization=SimpleNamespace(id="ORG-002"))
        assert wt._walkthrough_logo_url(mine, "cred") and "brayman" in wt._walkthrough_logo_url(mine, "cred")
        assert wt._walkthrough_logo_url(theirs, "cred") is None  # a second company never borrows the default company's logo


def test_one_company_never_sees_another_companys_scheduled_calls(app, world):
    """V2-062: schedule, technician list and Office page are scoped to the signed-in company."""
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Sched Tech", "sched.tech@example.invalid", True)
    oid = _call(world, "Sched", tech, started=False, hour=10)
    day = date(2026, 11, 2)
    assert [o.id for o in sw.calls_for_technician(org, tech.id, day)] == [oid]
    assert sw.calls_for_technician("default", tech.id, day) == []
    rows = sw.calendar_rows(org, day, day, admin_user.id, mine=False)
    assert rows, "the company calendar shows its own call"
    assert not [r for r in sw.calendar_rows("default", day, day, admin_user.id, mine=False)
                if oid in (r.get("id"), r.get("order_id"))]
    _fresh()
    assert _client_for(app, tech).get(f"/service/{oid}").status_code in (302, 403, 404)
