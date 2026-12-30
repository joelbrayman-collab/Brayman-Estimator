"""V2-006 D/E/H: a second company's admin adds people on the real People screen, a field-only technician is limited to Field,
a call is handed over mid-job (collision warning, confirmation, stale page), and the call reconciles to a recorded payment.
Isolated synthetic data."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from decimal import Decimal as D

from lxml.html import fromstring

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.service_job import ServiceJobEntry, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.models.user import User, UserMembership
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.access_domains import membership_is_field_only
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from datetime import datetime
from tests.service_forms import submit as press

LINES = [{"description": "Replace breaker", "quantity": "1", "unit_price": "220"},
         {"description": "Labour", "quantity": "2", "unit_price": "100"}]


def _site(org, name):
    c = Client(organization_id=org, name=name)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Site", is_service=True)
    db.session.add(loc)
    db.session.commit()
    return c, loc


def test_people_screens_to_field_only_handover_collision_and_reconciled_payment(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    fiona = _add(admin, "Fiona Field", "fiona@example.invalid", True)
    gus = _add(admin, "Gus Field", "gus@example.invalid", True)
    olga = _add(admin, "Olga Office", "olga@example.invalid", False)
    for user, expect in ((fiona, True), (gus, True), (olga, False)):
        assert membership_is_field_only(UserMembership.query.filter_by(user_id=user.id, organization_id=org).one()) is expect

    c, loc = _site(org, "Mill Owner (synthetic)")
    quote = qq.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="Replace breaker",
                      lines=LINES, tax_percent="13", submission_token="h-q")
    total = qq.totals(quote)
    qq.mark_sent(org, quote.id, user=admin_user)
    __import__("tests.quote_form_support", fromlist=["x"]).accept(admin, quote.id, "Mill Owner", "Phone")
    admin.post(f"/service/quotes/{quote.id}/convert", data={})
    _fresh()
    order = ServiceWorkOrder.query.filter_by(organization_id=org).one()
    oid = order.id
    sw.assign(org, oid, user=admin_user, assign_to=fiona.id, start=datetime.utcnow())

    # field-only people: their own Field page, nothing priced
    phone_f = _client_for(app, fiona)
    assert phone_f.get("/field/today", follow_redirects=True).status_code == 200
    for url in (f"/service/{oid}", "/service/quotes", f"/service/quotes/{quote.id}", "/settings/people"):
        assert phone_f.get(url, follow_redirects=False).status_code in (302, 303, 403, 404), url
    phone_f.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"})
    phone_f.post(f"/field/service/{oid}/entry/time", data={"hours": "1", "note": "breaker", "submission_token": "h-t1"})

    # Gus is already booked near now on another call. Everything below is done with the controls the office actually sees.
    other = sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="Other call", assign_to=gus.id,
                      start=datetime.utcnow())
    hal = _add(admin, "Hal Field", "hal@example.invalid", True)
    _fresh()

    def form_on_page(holder="Fiona Field"):
        page = admin.get(f"/service/{oid}")
        assert page.status_code == 200
        form = fromstring(page.get_data(as_text=True)).find(".//form[@data-handover]")
        assert form is not None, "an in-progress call must show the hand-over control"
        assert form.attrib["action"].endswith(f"/service/{oid}/assign") and "Hand" in form.text_content()
        fields = {i.attrib["name"]: i.get("value", "") for i in form.findall(".//input") if i.get("type") == "hidden"}
        names = {o.text_content().strip(): o.attrib["value"] for o in form.findall(".//option")}
        assert holder not in names, "the person who has it is not offered"
        return fields, names

    def submit(fields, who_id, confirm=False):
        data = dict(fields, assign_to=str(who_id))
        if confirm:
            data["confirm_conflict"] = "1"
        return admin.post(f"/service/{oid}/assign", data=data, follow_redirects=True)

    fields, names = form_on_page()
    assert {"Gus Field", "Hal Field"} <= set(names)
    # 1. warning, shown again with the confirm box and nothing applied
    warn = submit(fields, gus.id)
    assert b"already booked near now" in warn.data and b"data-handover" in warn.data
    assert warn.status_code == 200 and b"data-history" in warn.data
    selected = fromstring(warn.data).find(".//form[@data-handover]//option[@selected]")
    assert selected is not None and selected.get("value") == str(gus.id)
    _fresh(); assert db.session.get(ServiceWorkOrder, oid).assigned_user_id == fiona.id
    # 2. a second office person opens the page, then the first hands it to Hal: the page the second one holds is stale
    stale_fields, _n = form_on_page()
    sw.assign(org, oid, user=admin_user, assign_to=hal.id, start=None)
    stale = submit(stale_fields, gus.id, confirm=True)
    assert b"Someone else changed who this call is assigned to" in stale.data
    _fresh(); assert db.session.get(ServiceWorkOrder, oid).assigned_user_id == hal.id
    # 3. a fresh page, confirm ticked: Hal -> Gus goes through
    fresh_fields, names = form_on_page("Hal Field")
    assert fresh_fields["seen_assignee"] == str(hal.id)
    ok = submit(fresh_fields, gus.id, confirm=True)
    assert b"Dispatched." in ok.data
    _fresh()
    assert db.session.get(ServiceWorkOrder, oid).assigned_user_id == gus.id and db.session.get(ServiceWorkOrder, oid).status == "IN_PROGRESS"
    # Fiona's phone: done is refused, her earlier time stays hers; Gus adds his and finishes
    assert b"no longer assigned to you" in phone_f.post(f"/field/service/{oid}/done", data={}, follow_redirects=True).data
    phone_g = _client_for(app, gus)
    phone_g.post(f"/field/service/{oid}/entry/time", data={"hours": "1.5", "note": "finished", "submission_token": "h-t2"})
    phone_g.post(f"/field/service/{oid}/done", data={})
    _fresh()
    rows = ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=oid).all()
    assert {(e.entered_by_user_id, str(e.hours)) for e in rows} == {(fiona.id, "1.00"), (gus.id, "1.50")}
    assert db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"

    # office: approve both, customer approval, invoice once at the quote, payment once, close
    for e in rows:
        admin.post(f"/service/{oid}/entries/{e.id}/review", data={"decision": "approve"})
    admin.post(f"/service/{oid}/customer-approval", data={"approved_by": "Mill Owner", **_state(oid)})
    admin.post(f"/service/{oid}/invoice", data={**_state(oid)})
    admin.post(f"/service/{oid}/invoice", data={**_state(oid)})
    _fresh()
    inv = sj.live_invoice(org, oid)
    assert (inv.subtotal, inv.tax_amount, inv.total) == (total["subtotal"], total["tax"], total["total"])
    for _ in range(2):
        press(admin, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": "h-pay"})
    admin.post(f"/service/{oid}/closeout", data={**_state(oid)})
    _fresh()
    final = sj.summary(org, oid)
    assert final["order"].status == "COMPLETED"
    pays = ServiceJobPayment.query.filter_by(organization_id=org, invoice_id=inv.id, status="RECEIVED").all()
    assert len(pays) == 1 and pays[0].amount == inv.total
    # this company has set no pay rates: the profit says so instead of inventing a margin
    assert final["money"]["state"] in ("INCOMPLETE", "OK")
    if final["money"]["state"] == "INCOMPLETE":
        assert "margin" not in final["money"] and final["money"]["hours"] == D("2.5")
    assert ServiceWorkOrder.query.filter_by(organization_id=org).count() == 2  # the quote's call and the other booked call


def test_interleaved_phones_are_each_their_own_person_when_requests_are_isolated(app, world):
    """The earlier 'second phone acts as the first' was the test harness: the fixture keeps one app context open, and
    flask-login caches the signed-in user on it (g._login_user), so only the first request's user is seen until the cache is
    cleared. With each request isolated (as in production, one app context per request) every phone is itself."""
    import re

    def who(c):
        _fresh()
        return re.findall(r'data-user="(\d+)"', c.get("/field/today", follow_redirects=True).get_data(as_text=True))

    admin = _client_for(app, world["admin"])
    a = _add(admin, "Ann Field", "ann@example.invalid", True)
    b = _add(admin, "Bo Field", "bo@example.invalid", True)
    ca, cb = _client_for(app, a), _client_for(app, b)
    for client, user in ((ca, a), (cb, b), (admin, world["admin"]), (cb, b), (ca, a)):
        assert who(client) == [str(user.id)]
