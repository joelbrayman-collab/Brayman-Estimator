"""Stale tabs around the correction cycle (technician Work done, Office send back, customer confirmation) on the SYNTHETIC seed.
An old page cannot reopen, confirm or finish revised work; a fresh page works; a repeated press of the same page stays safe.
Each form is read from the page the screen actually serves, and posted exactly as served. Nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from lxml import html as lxml_html

from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_field_week_from_seed import PHONE, _ok, week  # noqa: F401


def _served(client, url, selector, headers=None):
    """The hidden fields of the form the page serves that matches `selector` (an xpath on the form)."""
    page = lxml_html.fromstring(client.get(url, headers=headers or {}).data)
    forms = page.xpath(f"//form[{selector}]")
    assert forms, f"{url} serves no form {selector}"
    f = forms[0]
    data = {el.get("name"): el.get("value") or "" for el in f.xpath(".//input[@name]") if el.get("type") not in ("submit", "radio", "checkbox")}
    return f.get("action"), data


def _work_done_form(tech, one):
    return _served(tech, "/field/today", f"contains(@action,'/field/service/{one}/done')", PHONE)


def test_cycle_counts_each_work_done_and_send_back(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_work_orders as sw
    one = out["call_id"]
    org = db.session.get(ServiceWorkOrder, one).organization_id
    assert sw.cycle(org, one) == 0
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    assert sw.cycle(org, one) == 1
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Recheck"}))
    assert sw.cycle(org, one) == 2


def test_stale_office_and_technician_forms_after_a_correction_do_nothing_and_fresh_ones_work(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry
    from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent
    from app.services import service_work_orders as sw
    one = out["call_id"]
    org = db.session.get(ServiceWorkOrder, one).organization_id
    status = lambda: (db.session.expire_all(), db.session.get(ServiceWorkOrder, one).status)[1]
    # round 1: the technician enters 15 hours by mistake; the phone tab for Work done is opened and kept
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "15", "note": "Thermostat", "submission_token": "c74-1"}))
    old_done_url, old_done = _work_done_form(tech, one)
    assert old_done["seen_cycle"] == "0"
    _ok(tech.post(old_done_url, headers=PHONE, data=old_done))
    assert status() == "AWAITING_APPROVAL"
    # a second press of the SAME Work done page is safe: still waiting, one 'work done' event
    tech.post(old_done_url, headers=PHONE, data=old_done)
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action="work done").count() == 1
    # the Office opens two tabs on the awaiting call: one to send it back, one to confirm it
    _ok(office.post(f"/service/{one}/pricing", data={"mode": "TIME_MATERIALS", **_state(one)}))
    back_url, back_form = _served(office, f"/service/{one}", "@data-send-back")
    conf_url, conf_form = _served(office, f"/service/{one}", "@data-customer-approval")
    assert back_form["seen_cycle"] == conf_form["seen_cycle"] == "1"
    bad = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME").one()
    _ok(office.post(f"/service/{one}/entries/{bad.id}/review", data={"decision": "reject", "note": "Should be 1.5"}))
    # the send-back page is used, then pressed again (a double press): one send-back, no error state
    _ok(office.post(back_url, data={**back_form, "reason": "Hours were mistyped"}))
    _ok(office.post(back_url, data={**back_form, "reason": "Hours were mistyped"}))
    assert status() == "IN_PROGRESS"
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=sw.SENT_BACK).count() == 1
    # the technician's OLD Work done page cannot send the call on again before the correction exists
    r = tech.post(old_done_url, headers=PHONE, data=old_done, follow_redirects=True)
    assert status() == "IN_PROGRESS" and b"changed after you opened" in r.data
    # the technician corrects it from a fresh page
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Thermostat", "submission_token": "c74-2"}))
    new_done_url, new_done = _work_done_form(tech, one)
    assert new_done["seen_cycle"] == "2"
    _ok(tech.post(new_done_url, headers=PHONE, data=new_done))
    assert status() == "AWAITING_APPROVAL"
    # the OLD Office tabs cannot reopen or confirm the revised work
    r = office.post(back_url, data={**back_form, "reason": "Stale send back"}, follow_redirects=True)
    assert status() == "AWAITING_APPROVAL" and b"changed after you opened" in r.data
    r = office.post(conf_url, data={**conf_form, "approved_by": "Dr. Synthetic"}, follow_redirects=True)
    assert status() == "AWAITING_APPROVAL" and b"changed after you opened" in r.data
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action=sw.SENT_BACK).count() == 1
    # fresh pages work: approve the corrected entry, then confirm from the new page, and a repeated confirm changes nothing
    fixed = ServiceJobEntry.query.filter_by(work_order_id=one, kind="TIME", status="SUBMITTED").one()
    _ok(office.post(f"/service/{one}/entries/{fixed.id}/review", data={"decision": "approve"}))
    conf_url2, conf_form2 = _served(office, f"/service/{one}", "@data-customer-approval")
    assert conf_form2["seen_cycle"] == "3"
    _ok(office.post(conf_url2, data={**conf_form2, "approved_by": "Dr. Synthetic"}))
    assert status() == "CONFIRMED"
    again = office.post(conf_url2, data={**conf_form2, "approved_by": "Dr. Synthetic"}, follow_redirects=True)
    assert status() == "CONFIRMED"
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=one, action="moved", to_status="CONFIRMED").count() == 1


def test_a_stale_confirm_cannot_confirm_after_a_second_return_and_a_direct_post_is_not_blocked(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    one = out["call_id"]
    status = lambda: (db.session.expire_all(), db.session.get(ServiceWorkOrder, one).status)[1]
    _ok(tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "x", "submission_token": "c74-3"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))
    conf_url, conf_form = _served(office, f"/service/{one}", "@data-customer-approval")
    _ok(office.post(f"/service/{one}/send-back", data={"reason": "Again"}))
    _ok(tech.post(f"/field/service/{one}/done", headers=PHONE))               # a direct post with no cycle is not judged
    assert status() == "AWAITING_APPROVAL"
    r = office.post(conf_url, data={**conf_form, "approved_by": "Dr. Synthetic"}, follow_redirects=True)
    assert status() == "AWAITING_APPROVAL" and b"changed after you opened" in r.data
    r = office.post(conf_url, data={**conf_form, "seen_cycle": "banana", "approved_by": "Dr. Synthetic"}, follow_redirects=True)
    assert status() == "AWAITING_APPROVAL"
    r = office.post(f"/service/{one}/customer-approval", data={"approved_by": "Dr. Synthetic"}, follow_redirects=True)   # no number: refused
    assert status() == "AWAITING_APPROVAL" and b"tied to the work and the price" in r.data
    new_url, new_form = _served(office, f"/service/{one}", "@data-customer-approval")                              # a fresh page confirms
    _ok(office.post(new_url, data={**new_form, "approved_by": "Dr. Synthetic"}))
    assert status() == "CONFIRMED"
