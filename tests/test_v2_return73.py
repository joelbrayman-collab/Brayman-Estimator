"""Section 6 field correction flow on the SYNTHETIC seed: photos are approved at once while time and parts wait; the office rejects
a mistyped entry AFTER Work done with a reason and sends the call back; the technician sees why, enters it again and presses Work
done again; nothing is billed twice; and every step refuses the wrong person. Nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import io
from decimal import Decimal as D

from lxml import html as lxml_html

from tests.service_forms import submit
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_field_week_from_seed import PHONE, _ok, week  # noqa: F401


def _page(tech):
    return lxml_html.fromstring(tech.get("/field/today", headers=PHONE).data)


def test_photo_is_approved_at_once_time_and_part_wait_and_the_lesson_says_so(week):
    seed, out, app, office, tech, public = week
    from app.models.service_job import ServiceJobEntry
    from tests.test_v2_steps72 import _lesson_text
    one = out["call_id"]
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Look", "submission_token": "r73-a"}))
    _ok(tech.post(f"/field/service/{one}/entry/part", headers=PHONE, data={"description": "Igniter", "quantity": "1", "submission_token": "r73-b"}))
    _ok(tech.post(f"/field/service/{one}/entry/photo", headers=PHONE, content_type="multipart/form-data",
                  data={"photo": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64), "p.png"), "caption": "Before", "submission_token": "r73-c"}))
    rows = {e.kind: e.status for e in ServiceJobEntry.query.filter_by(work_order_id=one).all()}
    assert rows == {"TIME": "SUBMITTED", "PART": "SUBMITTED", "PHOTO": "APPROVED"}
    seen = {li.get("data-entry-kind"): li.get("data-entry-status") for li in _page(tech).xpath("//li[@data-entry-kind]")}
    assert seen == rows
    text = _lesson_text("f10-service-call")
    assert "A photo shows Approved at once" in text and "photos need no approval" in text
    assert "Send back to technician" in _lesson_text("c18-service-call")


def test_rejected_entry_after_work_done_is_sent_back_with_a_reason_corrected_once_and_billed_once(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry, ServiceJobInvoice
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_work_orders as sw
    one = out["call_id"]
    org = db.session.get(ServiceWorkOrder, one).organization_id
    # the technician mistypes 15 hours and presses Work done
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "15", "note": "Thermostat", "submission_token": "r73-t1"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    assert db.session.get(ServiceWorkOrder, one).status == "AWAITING_APPROVAL"
    bad = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    _ok(office.post(f"/service/{one}/pricing", data={"mode": "TIME_MATERIALS", **_state(one)}))
    # a rejection without a reason changes nothing; with a reason the entry is sent back and bills nothing
    r = office.post(f"/service/{one}/entries/{bad.id}/review", data={"decision": "reject", "note": ""}, follow_redirects=True)
    assert b"Say why it was rejected" in r.data
    for _ in range(2):
        _ok(office.post(f"/service/{one}/entries/{bad.id}/review", data={"decision": "reject", "note": "Should be 1.5 hours"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, bad.id).status == "REJECTED"
    # the technician cannot add a correction yet: the call is not theirs to work on
    refused = tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Thermostat", "submission_token": "r73-t2"}, follow_redirects=True)
    assert ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").count() == 1 and b"in progress" in refused.data.lower()
    # the Office page offers the control; a reason is required; a second press changes nothing
    page = lxml_html.fromstring(office.get(f"/service/{one}").data)
    assert page.xpath("//form[@data-send-back]//button[contains(.,'Send back to technician')]")
    assert b"Say what the technician should put right" in office.post(f"/service/{one}/send-back", data={"reason": ""}, follow_redirects=True).data
    assert db.session.get(ServiceWorkOrder, one).status == "AWAITING_APPROVAL"
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Hours were mistyped"}))
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Hours were mistyped"}))   # a double press
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, one).status == "IN_PROGRESS"
    from app.models.service_work_order import ServiceWorkOrderEvent
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=sw.SENT_BACK).count() == 1
    # the phone shows why, and the old entry as sent back with the office's reason
    html = tech.get("/field/today", headers=PHONE).data
    assert b"The office sent this back" in html and b"Hours were mistyped" in html and b"Should be 1.5 hours" in html
    # the technician enters it again (a double tap is one entry) and presses Work done again
    for _ in range(2):
        _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Thermostat", "submission_token": "r73-t2"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    assert b"The office sent this back" not in tech.get("/field/today", headers=PHONE).data
    entries = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").order_by(ServiceJobEntry.id).all()
    assert [e.status for e in entries] == ["REJECTED", "SUBMITTED"] and entries[1].hours == D("1.5")
    for e in entries[1:]:
        _ok(office.post(f"/service/{one}/entries/{e.id}/review", data={"decision": "approve"}))
    _ok(office.post(f"/service/{one}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(one)}))
    # once the customer has confirmed, it can no longer be sent back from here
    assert b"Only a call that is waiting for the customer" in office.post(f"/service/{one}/send-back", data={"reason": "Too late"}, follow_redirects=True).data
    _ok(office.post(f"/service/{one}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(one)}))
    _ok(office.post(f"/service/{one}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(one)}))  # double press
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=one).one()
    assert D(inv.subtotal) == D("112.50") and D(inv.total) == D("127.13")      # 1.5 h x 75, not 16.5 h; plus 13% HST
    # an invoiced entry cannot be rejected afterwards
    late = office.post(f"/service/{one}/entries/{entries[1].id}/review", data={"decision": "reject", "note": "No"}, follow_redirects=True)
    assert b"already invoiced" in late.data
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, entries[1].id).status == "APPROVED"


def test_only_the_right_people_can_send_a_call_back(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    one = out["call_id"]
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "x", "submission_token": "r73-p1"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    # the technician's phone has no Office route, a signed-out visitor is turned away, and nothing moves
    for who in (tech, public):
        r = who.post(f"/service/{one}/send-back", data={"reason": "Sneaky"})
        assert r.status_code in (302, 401, 403, 404), r.status_code
        r = who.post(f"/service/{one}/entries/1/review", data={"decision": "reject", "note": "Sneaky"})
        assert r.status_code in (302, 401, 403, 404)
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, one).status == "AWAITING_APPROVAL"
    # the technician cannot send it back to themselves from the phone either
    assert tech.post(f"/field/service/{one}/send-back", headers=PHONE, data={"reason": "x"}).status_code == 404
    # a call in progress cannot be "sent back"; a second company's office cannot see this call at all
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Fix it"}))
    again = office.post(f"/service/{one}/send-back", data={"reason": "Different reason"}, follow_redirects=True)
    assert b"Sent back to the technician" in again.data   # same state, no second event
    from app.services import service_work_orders as sw
    import pytest
    with pytest.raises(sw.ServiceError):
        sw.send_back("ORG-NOT-THIS-ONE", one, user=type("U", (), {"id": 1, "display_name": "x", "email": "x@x"})(), reason="x")
