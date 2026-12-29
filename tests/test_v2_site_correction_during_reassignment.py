"""V2-006 a site correction while the call changes hands (tests only, synthetic rendered forms, captured mail only): the office corrects
the site's address and hands the call, in progress, to a second crew person. The first person's phone loses the call and every old page
of theirs is refused; the second person sees the corrected address, a retried and a stale phone press count once, and the call reaches
one invoice, one payment and one close-out."""
from __future__ import annotations

import os
from decimal import Decimal as D

import pytest

from lxml import html as lxml_html

from app import db
from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.models.user import User
from tests.service_forms import current_state as _state, submit
from tests.test_v2_field_week_from_seed import PHONE, _Fresh, _approve_waiting_entries, _login, _ok, _start_on_phone, week  # noqa: F401
from tests.test_v2_service_address_to_crew import _dispatch, _edit_tab, _phone_card, _site


def _second_person(app, seed, office):  # noqa: D401 - kept for the fixture below
    from app.services.access_domains import set_field_only
    from tests.auth_fixtures import create_membership, create_user
    from app.models.user import UserMembership
    org = UserMembership.query.filter_by(user_id=User.query.filter_by(email=seed.OFFICE[0]).one().id).first().organization_id
    user = create_user(email="fiona.field@synthetic.test", password="Synthetic-Fiona-1!", display_name="Fiona Field", is_active=True)
    membership = create_membership(user, org, is_active=True)
    db.session.commit()
    assert set_field_only(membership, True, User.query.filter_by(email=seed.OFFICE[0]).one()) is True
    db.session.commit()
    phone = _Fresh(app.test_client())
    _login(phone.c, app, "fiona.field@synthetic.test")
    return user.id, phone


def _form(client, action_part, url="/field/today", headers=PHONE):
    page = lxml_html.fromstring(client.get(url, headers=headers).data)
    forms = page.xpath(f"//form[contains(@action,'{action_part}')]")
    assert forms, f"no form for {action_part}"
    f = forms[0]
    return f.get("action"), {i.get("name"): i.get("value") or "" for i in f.xpath(".//input[@name]") if i.get("type") != "file"}


def _hours(call_id):
    db.session.expire_all()
    return sum((D(str(e.hours)) for e in ServiceJobEntry.query.filter_by(work_order_id=call_id, kind="TIME").all()), D("0"))


@pytest.fixture()
def second_person(week):
    """A second Field person for the call to be handed to. The teardown removes them whether the test passed or failed, so the seed's
    reset guard (which accepts exactly its two sign-ins) still passes and the test can be run again at once."""
    seed, out, app, office, tech, public = week
    user_id, phone = _second_person(app, seed, office)
    try:
        yield user_id, phone
    finally:
        _remove_second_person(user_id)


def _remove_second_person(user_id):
    from app.models.user import UserMembership
    db.session.rollback()
    UserMembership.query.filter_by(user_id=user_id).delete()
    db.session.query(User).filter_by(id=user_id).delete()
    db.session.commit()


def test_a_site_correction_and_a_handover_reach_the_second_person_and_the_call_closes_once(week, second_person):
    seed, out, app, office, tech, public = week
    cid = out["bakery_id"]
    fiona_id, fiona = second_person
    if os.environ.get("V2_SIMULATE_FAILURE_AFTER_SECOND_PERSON"):
        raise AssertionError("simulated failure with the second person already created")
    site = _site(office, cid)
    call = _dispatch(office, app, seed, cid, site.id, "Replace the rear panel")
    oid = call.id
    _ok(_start_on_phone(tech, oid))
    # the first person's open page, kept from before anything changed
    old_action, old_time = _form(tech, f"/field/service/{oid}/entry/time")
    _ok(tech.post(old_action, headers=PHONE, data={**old_time, "hours": "1", "note": "Before handover"}))
    assert _hours(oid) == D("1")

    # the office has the handover page and the site Edit page open; it corrects the address, then hands the call over
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    af = page.xpath("//form[contains(@action,'/assign')]")[0]
    hand = {i.get("name"): i.get("value") or "" for i in af.xpath(".//input[@name]")}
    action, data = _edit_tab(office, cid, site.id)
    assert office.post(action, data={**data, "street_address": "42 Mill Road", "unit": "Unit 9"}).status_code == 302
    _ok(office.post(af.get("action"), data={**hand, "assign_to": str(fiona_id), "confirm_conflict": "1"}))
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, oid).assigned_user_id == fiona_id and db.session.get(ServiceWorkOrder, oid).location_id == site.id
    assert _state(oid)

    # the first person: the call is gone from the phone; the old page's press, a new press and the done press all change nothing
    page = tech.get("/field/today", headers=PHONE).get_data(as_text=True)
    assert f"/field/service/{oid}/" not in page and "42 Mill Road" not in page and "Unit 9" not in page
    tech.post(old_action, headers=PHONE, data={**old_time, "hours": "5", "note": "late, old page"})
    tech.post(old_action, headers=PHONE, data={**old_time, "hours": "5", "note": "late again", "submission_token": "old-2"})
    tech.post(f"/field/service/{oid}/done", headers=PHONE, data={})
    assert _hours(oid) == D("1") and db.session.get(ServiceWorkOrder, oid).status == "IN_PROGRESS"
    assert tech.get(f"/service/{oid}").status_code in (302, 403, 404)

    # the second person: corrected address in full, never the old one
    text, q = _phone_card(fiona, oid)
    assert all(p in text for p in ("42 Mill Road", "Unit 9", "Guelph", "N1H 6X1")) and "40 Mill Road" not in text and "Unit 4" not in text
    assert "42 Mill Road" in q and "40 Mill" not in q

    # her own time form pressed twice (a retry) is one entry; a form kept from before she finished is refused afterwards
    t_action, t_form = _form(fiona, f"/field/service/{oid}/entry/time")
    for _ in range(2):
        _ok(fiona.post(t_action, headers=PHONE, data={**t_form, "hours": "2", "note": "Fitted the panel"}))
    assert _hours(oid) == D("3")
    d_action, d_form = _form(fiona, f"/field/service/{oid}/done")
    _ok(fiona.post(d_action, headers=PHONE, data=d_form))
    _ok(fiona.post(d_action, headers=PHONE, data=d_form))                                   # pressed twice: still one move
    fiona.post(t_action, headers=PHONE, data={**t_form, "hours": "9", "note": "stale page after done", "submission_token": "fresh-after-done"})
    db.session.expire_all()
    assert _hours(oid) == D("3") and db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"
    from app.models.service_work_order import ServiceWorkOrderEvent
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=oid, action="work done").count() == 1

    # the office finishes it: approve once, bill (double press), pay (double press), close out once
    _approve_waiting_entries(office, oid)
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **_state(oid)}))
    _ok(office.post(f"/service/{oid}/customer-approval", data={"approved_by": "Baker", **_state(oid)}))
    for _ in range(2):
        _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "customer@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    for tok in ("sc-pay", "sc-pay"):
        _ok(submit(office, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "CASH", "submission_token": tok}))
    db.session.expire_all()
    assert ServiceJobPayment.query.filter_by(invoice_id=inv.id, status="RECEIVED").count() == 1
    assert db.session.get(ServiceJobInvoice, inv.id).status == "PAID"
    assert b"closed out" in office.post(f"/service/{oid}/closeout", data=_state(oid), follow_redirects=True).data.lower()
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, oid).status == "COMPLETED" and ServiceJobInvoice.query.filter_by(work_order_id=oid).count() == 1
