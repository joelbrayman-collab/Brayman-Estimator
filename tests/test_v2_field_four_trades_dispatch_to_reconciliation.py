"""V2-006 A/B/H: four trades, each through the screens. Quick quote -> accepted -> ONE call (a repeat tap, the other
person's tap and a late tap all land on the same call) -> dispatched to a phone -> started -> interrupted (reassigned, then
customer says no) -> corrected (own wrong entry taken back, re-entered, office-rejected entry stays out) -> approved ->
invoiced once at the quote's price -> paid, a payment reversed and paid again -> closed. Reconciles to the quote, the invoice,
the payments and the profit. Isolated synthetic data; no Project anywhere."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import datetime
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.project import Project
from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.employee_rates import link_person_to_user
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _person, _profile, _worker_user  # noqa: F401
from tests.test_v2_005_second_company_roles import _client_for, _fresh
from tests.service_forms import submit

TRADES = [
    ("Plumbing", "Replace kitchen shutoff valve", [{"description": "Valve and fittings", "quantity": "1", "unit_price": "180"},
                                                  {"description": "Labour", "quantity": "2", "unit_price": "110"}]),
    ("Electrical", "Replace two outlets", [{"description": "Replace outlet", "quantity": "2", "unit_price": "75"},
                                          {"description": "Service call", "quantity": "1", "unit_price": "300"}]),
    ("HVAC", "Furnace igniter swap", [{"description": "Igniter", "quantity": "1", "unit_price": "140"},
                                     {"description": "Labour", "quantity": "2", "unit_price": "125"}]),
    ("Carpentry", "Re-hang a sticking door", [{"description": "Hinges and trim", "quantity": "1", "unit_price": "60"},
                                             {"description": "Labour", "quantity": "3", "unit_price": "90"}]),
]


def _party(trade):
    c = Client(organization_id=ORG, name=f"{trade} Customer (synthetic)")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Site", is_service=True)
    db.session.add(loc)
    db.session.flush()
    contact = ClientContact(organization_id=ORG, client_id=c.id, name="Pat Owner", email="pat@example.invalid")
    db.session.add(contact)
    db.session.commit()
    return c, loc, contact


def _linked(owner, email, name):
    worker = _worker_user(email)
    person = _person(owner, name=name)
    from app.services.local_time import local_today
    year = local_today().year
    _profile(person, owner, 26, year=year, effective_from=local_today().replace(month=1, day=1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    from app.models.user import UserMembership
    from app.services.access_domains import set_field_only
    set_field_only(UserMembership.query.filter_by(user_id=worker.id, organization_id=ORG).one(), True, owner)
    db.session.commit()
    return worker


@pytest.mark.parametrize("trade,summary,lines", TRADES)
def test_trade_from_quote_to_closed_call_reconciles(app, client, trade, summary, lines):
    owner = _owner()
    w1 = _linked(owner, f"{trade.lower()}-a@example.com", "Synthetic Worker A")
    w2 = _linked(owner, f"{trade.lower()}-b@example.com", "Synthetic Worker B")
    c, loc, contact = _party(trade)
    projects = Project.query.count()
    quote = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary=summary,
                      lines=lines, tax_percent="13", submission_token=f"{trade}-q")
    quote_total = qq.totals(quote)
    qq.mark_sent(ORG, quote.id, user=owner)
    qid = quote.id

    # --- the office screens: accept, then convert; a second tap and a late tap are the same call
    r = client.post(f"/service/quotes/{qid}/convert", data={}, follow_redirects=True)
    assert ServiceWorkOrder.query.filter_by(organization_id=ORG).count() == 0  # not accepted yet: nothing made
    r = __import__("tests.quote_form_support", fromlist=["x"]).accept(client, qid, "Pat Owner", "Phone", follow_redirects=True)
    assert b"Acceptance recorded." in r.data
    start = "2026-11-02T14:00"
    first = client.post(f"/service/quotes/{qid}/convert", data={"assign_to": str(w1.id), "start": start}, follow_redirects=True)
    second = client.post(f"/service/quotes/{qid}/convert", data={"assign_to": str(w1.id), "start": start}, follow_redirects=True)
    late = client.post(f"/service/quotes/{qid}/convert", data={}, follow_redirects=True)
    assert b"Nothing was made twice" in second.data and b"Nothing was made twice" in late.data
    _fresh()
    orders = ServiceWorkOrder.query.filter_by(organization_id=ORG).all()
    assert len(orders) == 1
    oid = orders[0].id
    assert orders[0].assigned_user_id == w1.id and orders[0].pricing_mode == "FLAT_RATE"
    assert orders[0].flat_rate_amount == quote_total["subtotal"]

    # --- a field-only phone never sees the price, the quote, the profit or the invoice screens
    probe = _client_for(app, w2)
    for url in (f"/service/{oid}", "/service/quotes", f"/service/quotes/{qid}", f"/service/{oid}/invoice.pdf"):
        denied = probe.get(url, follow_redirects=False)
        assert denied.status_code in (302, 303, 403, 404), (url, denied.status_code)
    assert probe.post(f"/service/quotes/{qid}/convert", data={}).status_code in (302, 303, 403, 404)

    # --- the phone: worker A sees it, starts it once; a stale or repeated tap is told plainly and changes nothing
    phone1 = _client_for(app, w1)
    today = phone1.get("/field/today", follow_redirects=True)
    assert today.status_code == 200 and orders[0].number.encode() in today.data
    phone1.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"})
    again = phone1.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"}, follow_redirects=True)
    assert b"changed since you opened it" in again.data or b"cannot move" in again.data
    _fresh()
    assert db.session.get(ServiceWorkOrder, oid).status == "IN_PROGRESS"
    started = [e for e in sw.history(ORG, db.session.get(ServiceWorkOrder, oid)) if e.action == "started"]
    assert len(started) == 1

    # --- correction: a mistyped 15 hours taken back by the person who typed it, re-entered as 1.5; the other worker cannot
    wrong = sj.add_time(ORG, oid, user=w1, hours="15", note="typo", work_date=datetime(2026, 11, 2).date(), submission_token=f"{trade}-t1")
    phone2 = _client_for(app, w2)
    nope = phone2.post(f"/field/service/{oid}/entry/{wrong.id}/withdraw", follow_redirects=True)
    assert b"only take back your own" in nope.data or b"no longer assigned" in nope.data
    _fresh()
    assert db.session.get(ServiceJobEntry, wrong.id).status == "SUBMITTED"
    phone1.post(f"/field/service/{oid}/entry/{wrong.id}/withdraw")
    phone1.post(f"/field/service/{oid}/entry/time", data={"hours": "1.5", "note": "valve", "submission_token": f"{trade}-t2"})
    phone1.post(f"/field/service/{oid}/entry/time", data={"hours": "1.5", "note": "valve", "submission_token": f"{trade}-t2"})  # double tap
    phone1.post(f"/field/service/{oid}/entry/part", data={"description": "Fittings", "quantity": "2", "submission_token": f"{trade}-p1"})
    _fresh()
    rows = ServiceJobEntry.query.filter_by(organization_id=ORG, work_order_id=oid).all()
    assert sorted(e.status for e in rows) == ["REJECTED", "SUBMITTED", "SUBMITTED"]
    assert sum(1 for e in rows if e.kind == "TIME" and e.status == "SUBMITTED") == 1

    # --- interruption 1: the office reassigns mid-job; the old phone's "done" is refused, the new one's is not
    client.post(f"/service/{oid}/assign", data={"assign_to": str(w2.id), "start": "2026-11-02T15:00", "confirm_conflict": "1"},
                follow_redirects=True)
    _fresh()
    moved = db.session.get(ServiceWorkOrder, oid)
    reassigned = moved.assigned_user_id == w2.id
    assert reassigned, "the office's reassignment must take effect"
    refused = phone1.post(f"/field/service/{oid}/done", data={}, follow_redirects=True)
    if reassigned:
        assert b"no longer assigned to you" in refused.data
        assert db.session.get(ServiceWorkOrder, oid).status == "IN_PROGRESS"
        # the work already entered stays against the person who did it
        assert {e.entered_by_user_id for e in ServiceJobEntry.query.filter_by(work_order_id=oid, status="SUBMITTED")} == {w1.id}
        # the new person adds their own time; then it is handed back so the original technician can close it
        phone2 = _client_for(app, w2)
        phone2.post(f"/field/service/{oid}/entry/time", data={"hours": "0.5", "note": "took over", "submission_token": f"{trade}-t3"})
        _fresh()
        w2_row = ServiceJobEntry.query.filter_by(work_order_id=oid, submission_token=f"{trade}-t3").one()
        assert w2_row.entered_by_user_id == w2.id
        client.post(f"/service/{oid}/entries/{w2_row.id}/review", data={"decision": "reject", "note": "not billed"})
        client.post(f"/service/{oid}/assign", data={"assign_to": str(w1.id), "start": "2026-11-02T16:00"})
    _fresh()
    phone1 = _client_for(app, w1)
    phone1.post(f"/field/service/{oid}/done", data={})
    _fresh()
    assert db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"

    # --- interruption 2: the customer is not satisfied -> back to work, then done again
    client.post(f"/service/{oid}/move", data={"to": "IN_PROGRESS", "note": "customer not satisfied", **_state(oid)}, follow_redirects=True)
    _fresh()
    assert db.session.get(ServiceWorkOrder, oid).status == "IN_PROGRESS"
    phone1.post(f"/field/service/{oid}/done", data={})
    _fresh()
    assert db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"

    # --- office: review each entry once, customer approves, ONE invoice at the quote's price and tax
    for e in ServiceJobEntry.query.filter_by(work_order_id=oid, status="SUBMITTED").all():
        form = {"decision": "approve"}
        if e.kind == "PART":
            form.update(unit_cost="12.00", unit_price="20.00")
        client.post(f"/service/{oid}/entries/{e.id}/review", data=form, follow_redirects=True)
    client.post(f"/service/{oid}/customer-approval", data={"approved_by": "Pat Owner", **_state(oid)}, follow_redirects=True)
    client.post(f"/service/{oid}/invoice", data={**_state(oid)}, follow_redirects=True)
    client.post(f"/service/{oid}/invoice", data={**_state(oid)}, follow_redirects=True)  # double tap
    _fresh()
    invoices = ServiceJobInvoice.query.filter_by(organization_id=ORG, work_order_id=oid).all()
    live = [i for i in invoices if getattr(i, "voided_at", None) is None]
    assert len(live) == 1
    inv = live[0]
    assert (inv.subtotal, inv.tax_amount, inv.total) == (quote_total["subtotal"], quote_total["tax"], quote_total["total"])

    # --- money: half paid (twice-tapped with one token), a wrong payment reversed, the rest paid
    half = (inv.total / 2).quantize(D("0.01"))
    for _ in range(2):
        submit(client, f"/service/{oid}/payments", data={"amount": str(half), "method": "E_TRANSFER", "submission_token": f"{trade}-pay1"})
    _fresh()
    pays = ServiceJobPayment.query.filter_by(organization_id=ORG, invoice_id=inv.id).all()
    assert len(pays) == 1
    submit(client, f"/service/{oid}/payments/{pays[0].id}/reverse", data={"reason": "Wrong customer's transfer"}, follow_redirects=True)
    submit(client, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": f"{trade}-pay2"})
    _fresh()
    held = [p for p in ServiceJobPayment.query.filter_by(organization_id=ORG, invoice_id=inv.id).all() if p.status == "RECEIVED"]
    assert len(held) == 1 and held[0].amount == inv.total
    client.post(f"/service/{oid}/closeout", data={**_state(oid)}, follow_redirects=True)
    _fresh()

    # --- reconciliation: quote = call = invoice = payments = profit basis; one of each; no Project
    final = sj.summary(ORG, oid)
    assert final["order"].status == "COMPLETED"
    assert qq.get(ORG, qid).status == "CONVERTED" and qq.get(ORG, qid).work_order_id == oid
    assert ServiceWorkOrder.query.filter_by(organization_id=ORG).count() == 1
    assert final["invoice"].id == inv.id
    check = sj.closeout_check(ORG, oid)
    assert not check["owing"] or check["owing"] == 0
    money = final["money"]
    assert money["revenue"] == quote_total["subtotal"]
    assert money["hours"] == D("1.5")  # the withdrawn 15 h bills nothing and costs nothing
    assert money["state"] == "OK" and money["labour_cost"] == D("46.80")
    assert Project.query.count() == projects
