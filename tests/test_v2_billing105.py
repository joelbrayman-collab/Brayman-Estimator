"""Office service-call billing is tied to the page it came from: closeout (invoice and balance), invoice creation (entries, changes and
price), change answers on a cancelled call, and pricing after the call moved on. Synthetic only."""
from __future__ import annotations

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


def _worked(week, price="450"):
    """A call worked by the technician, entries approved, priced flat, waiting for the customer."""
    seed, out, app, office, tech, public = week
    one = out["call_id"]
    tech.post(f"/field/service/{one}/start", headers=PHONE, data={})
    tech.post(f"/field/service/{one}/entry/time", headers=PHONE, data={"hours": "1", "note": "Work", "submission_token": "b105"})
    url, form = _work_done_form(tech, one)
    tech.post(url, headers=PHONE, data=form)
    from app.models.service_job import ServiceJobEntry
    for e in ServiceJobEntry.query.filter_by(work_order_id=one).all():
        office.post(f"/service/{one}/entries/{e.id}/review", data={"decision": "approve"})
    if price:
        office.post(f"/service/{one}/pricing", data={"mode": "FLAT_RATE", "flat_rate": price, **current_state(one)})
    return one


def _confirm(office, one):
    url, form = _served(office, f"/service/{one}", "@data-customer-approval")
    office.post(url, data={**form, "approved_by": "Pat Lee"})
    assert _row(one).status == "CONFIRMED"


def _invoice(office, one):
    url, form = _served(office, f"/service/{one}", "@data-invoice-form")
    office.post(url, data={**form, "tax_percent": "13"})
    from app.models.service_job import ServiceJobInvoice
    return ServiceJobInvoice.query.filter_by(work_order_id=one).filter(ServiceJobInvoice.status != "VOID").one()


def test_closeout_is_tied_to_the_invoice_and_balance_it_showed(week):
    seed, out, app, office, tech, public = week
    from app.models.user import User
    from app.services import service_job as sj
    one = _worked(week)
    _confirm(office, one)
    inv = _invoice(office, one)
    org, user = _row(one).organization_id, User.query.filter_by(email=seed.OFFICE[0]).one()
    pay = sj.record_payment(org, one, user=user, amount="200.00", method="CASH")
    url, form = _served(office, f"/service/{one}", "@data-closeout")                       # tab 1 shows 308.50 owing and ticks "close anyway"
    assert "closeout_basis" in form
    sj.reverse_payment(org, one, pay.id, user=user, reason="Wrong customer")                # another tab: owing is now 508.50
    r = office.post(url, data={**form, "accept_owing": "1"}, follow_redirects=True)         # oldbalance160
    assert _row(one).status == "CONFIRMED" and not _events(one, "moved")[-1].to_status == "COMPLETED" and b"changed after you opened" in r.data
    r = office.post(url, data={"accept_owing": "1"}, follow_redirects=True)                 # no basis at all
    assert _row(one).status == "CONFIRMED"
    nurl, nform = _served(office, f"/service/{one}", "@data-closeout")
    office.post(nurl, data={**nform, "accept_owing": "1"})
    assert _row(one).status == "COMPLETED" and any("508.50" in (e.note or "") for e in _events(one, "moved"))


def test_an_invoice_form_served_before_an_approved_credit_cannot_create_the_invoice(week):
    seed, out, app, office, tech, public = week
    one = _worked(week)
    _confirm(office, one)
    old_url, old = _served(office, f"/service/{one}", "@data-invoice-form")                  # latecredit157
    curl, cform = _served(office, f"/service/{one}", "@data-change-form")
    office.post(curl, data={**cform, "description": "Credit", "amount": "-50"})
    from app.models.service_job import ServiceJobChange
    ch = ServiceJobChange.query.filter_by(work_order_id=one).one()
    office.post(f"/service/{one}/changes/{ch.id}/decide", data={"decision": "approve", "decided_by": "Pat Lee"})
    r = office.post(old_url, data={**old, "tax_percent": "13"}, follow_redirects=True)
    from app.models.service_job import ServiceJobInvoice
    assert ServiceJobInvoice.query.filter_by(work_order_id=one).count() == 0 and b"moved after you opened" in r.data
    office.post(old_url, data={"tax_percent": "13"})                                          # an HTTP post with no basis
    assert ServiceJobInvoice.query.filter_by(work_order_id=one).count() == 0
    inv = _invoice(office, one)                                                               # fresh page: 400 + 52 tax
    assert str(inv.subtotal) in ("400", "400.00") and str(inv.tax_amount) in ("52", "52.00") and str(inv.total) in ("452", "452.00")


def test_a_change_cannot_be_answered_after_the_call_is_cancelled_and_the_controls_are_gone(week):
    seed, out, app, office, tech, public = week
    one = _worked(week)
    curl, cform = _served(office, f"/service/{one}", "@data-change-form")
    office.post(curl, data={**cform, "description": "Credit", "amount": "-50"})
    from app.models.service_job import ServiceJobChange
    ch = ServiceJobChange.query.filter_by(work_order_id=one).one()
    old_page = office.get(f"/service/{one}").get_data(as_text=True)
    assert f"/changes/{ch.id}/decide" in old_page
    ccurl, ccform = _served(office, f"/service/{one}", "contains(@action,'/cancel')")
    office.post(ccurl, data={**ccform, "reason": "Customer called it off"})                   # a fresh second tab cancels the call
    assert _row(one).status == "CANCELLED"
    r = office.post(f"/service/{one}/changes/{ch.id}/decide", data={"decision": "approve", "decided_by": "Pat Lee"}, follow_redirects=True)
    from app import db
    db.session.expire_all()
    assert db.session.get(ServiceJobChange, ch.id).status == "PROPOSED" and b"closed" in r.data      # closedchange152
    assert f"/changes/{ch.id}/decide" not in office.get(f"/service/{one}").get_data(as_text=True)


def test_pricing_from_a_tab_served_before_the_call_was_confirmed_is_refused_and_a_fresh_walk_in_price_works(week):
    seed, out, app, office, tech, public = week
    one = _worked(week, price=None)
    old_url, old = _served(office, f"/service/{one}", "contains(@action,'/pricing')")           # unpriced153: served while awaiting approval
    assert old["seen_status"] == "AWAITING_APPROVAL"
    _confirm(office, one)
    r = office.post(old_url, data={**old, "mode": "FLAT_RATE", "flat_rate": "400"}, follow_redirects=True)
    assert _row(one).pricing_mode is None and b"changed since you opened" in r.data
    office.post(old_url, data={"mode": "FLAT_RATE", "flat_rate": "400"})                         # no state at all
    assert _row(one).pricing_mode is None
    nurl, nform = _served(office, f"/service/{one}", "contains(@action,'/pricing')")           # the valid walk-in: priced from a fresh page
    office.post(nurl, data={**nform, "mode": "FLAT_RATE", "flat_rate": "400"})
    assert str(_row(one).flat_rate_amount) in ("400", "400.00")


def test_the_price_lock_message_points_to_changes_to_the_price_and_a_credit_invoices_correctly(week):
    seed, out, app, office, tech, public = week
    one = _worked(week)
    _confirm(office, one)
    purl, pform = _served(office, f"/service/{one}", "contains(@action,'/pricing')")
    r = office.post(purl, data={**pform, "mode": "FLAT_RATE", "flat_rate": "660"}, follow_redirects=True)
    assert b"Changes to the price" in r.data and b"send the call back" not in r.data.lower() and b"Send the call back" not in r.data
    curl, cform = _served(office, f"/service/{one}", "@data-change-form")
    office.post(curl, data={**cform, "description": "Credit", "amount": "-50"})                  # credit151
    from app.models.service_job import ServiceJobChange
    ch = ServiceJobChange.query.filter_by(work_order_id=one).one()
    office.post(f"/service/{one}/changes/{ch.id}/decide", data={"decision": "approve", "decided_by": "Pat Lee"})
    inv = _invoice(office, one)
    assert str(inv.subtotal) in ("400", "400.00") and str(inv.tax_amount) in ("52", "52.00")
