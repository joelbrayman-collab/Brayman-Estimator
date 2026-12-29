"""V2-006 F payments: a payment press replayed with a changed date, note or invoice, and the Office feedback after a replay of a
reversed payment, on service calls; and the construction invoice form's replay identity (double click, replay after a reversal,
deliberate second payment) with positive controls. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.services import accounting as acc
from app.services import customer_payments as cp
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401
from tests.test_change_order_review_workflow import client  # noqa: F401,E402

pytestmark = pytest.mark.no_office_auth


def _service(owner, worker):
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from tests.test_v2_service_job_end_to_end import ORG as O, _call
    order = _call(owner, worker, mode="FLAT_RATE", flat="100")
    sw.technician_advance(O, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(O, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    return order, sj.create_invoice(O, order.id, user=owner, tax_percent="0")


def test_service_payment_changed_date_note_or_invoice_is_refused_but_an_exact_repeat_is_not(app):
    from app.models.service_job import ServiceJobPayment
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from tests.test_v2_service_job_end_to_end import ORG as O, _linked_worker, _owner

    owner = _owner()
    order, inv = _service(owner, _linked_worker(owner))
    day = local_today() - timedelta(days=1)
    first = sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", received_on=day, note="cheque 12",
                              submission_token="p-1", expect_invoice_id=inv.id, expect_basis=sj.invoice_basis(O, inv))
    # positive control: the very same press again is a quiet no-op
    same = sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", received_on=day, note="cheque 12",
                             submission_token="p-1", expect_invoice_id=inv.id, expect_basis=sj.invoice_basis(O, inv))
    assert same.id == first.id and ServiceJobPayment.query.count() == 1
    # a date left blank is not a changed date
    assert sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", note="cheque 12", submission_token="p-1").id == first.id
    for kw in ({"received_on": day - timedelta(days=1)}, {"note": "cheque 13"}, {"note": ""}, {"expect_invoice_id": inv.id + 99}):
        args = {"received_on": day, "note": "cheque 12", "expect_invoice_id": inv.id, **kw}
        with pytest.raises(sw.ServiceError, match="already used for a different payment"):
            sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", submission_token="p-1", **args)
    assert ServiceJobPayment.query.count() == 1 and sj.live_invoice(O, order.id).amount_paid == D("40.00")
    # a replacement invoice: reverse, void, invoice again; the old press must not report itself against the new invoice
    sj.reverse_payment(O, order.id, first.id, user=owner, reason="wrong")
    sj.void_invoice(O, order.id, user=owner, reason="redo")
    new = sj.create_invoice(O, order.id, user=owner, tax_percent="0")
    assert new.id != inv.id
    with pytest.raises(sw.ServiceError, match="already used for a different payment"):
        sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", received_on=day, note="cheque 12",
                          submission_token="p-1", expect_invoice_id=new.id, expect_basis=sj.invoice_basis(O, new))
    assert ServiceJobPayment.query.count() == 1 and sj.live_invoice(O, order.id).amount_paid == D("0.00")
    ok = sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", received_on=day, note="cheque 12",
                           submission_token="p-2", expect_invoice_id=new.id, expect_basis=sj.invoice_basis(O, new))
    assert ok.id != first.id and sj.live_invoice(O, order.id).amount_paid == D("40.00")


def test_office_says_so_when_a_reversed_service_payment_is_replayed(app, people, job):
    from tests.service_forms import submit
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from tests.test_v2_payment_reversal_reentry import _client, _paid, _service_invoice

    order_id, inv_id, total = _service_invoice(people["ben"])
    c = _client(app)
    data = {"amount": "40", "method": "CASH", "submission_token": "t-1"}
    r = submit(c, f"/service/{order_id}/payments", data=data, follow_redirects=True)
    assert b"Payment recorded" in r.data
    again = submit(c, f"/service/{order_id}/payments", data=data, follow_redirects=True)      # a double click is still fine
    assert b"Payment recorded" in again.data and ServiceJobPayment.query.count() == 1
    pay = ServiceJobPayment.query.one()
    submit(c, f"/service/{order_id}/payments/{pay.id}/reverse", data={"reason": "wrong"}, follow_redirects=True)
    stale = submit(c, f"/service/{order_id}/payments", data=data, follow_redirects=True)
    assert b"already entered and has since been reversed" in stale.data and b"Payment recorded" not in stale.data
    assert ServiceJobPayment.query.count() == 1 and _paid(ServiceJobInvoice, inv_id) == D("0.00")


def _sent(people, job):
    inv = acc.create_invoice(ORG, job["project"], user=people["ben"], proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    db.session.commit()
    return inv


def test_construction_payment_form_replays_never_post_twice_and_deliberate_payments_still_post(app, people, job):
    from tests.auth_fixtures import login_office_user
    inv = _sent(people, job)
    c = app.test_client()
    login_office_user(c, email="ben.office@example.invalid", password="office-test-password")
    page = c.get(f"/accounting/invoices/{inv.id}").get_data(as_text=True)
    assert 'name="after_payment_id" value="0"' in page
    form = {"amount": "500", "method": "CHEQUE", "reference": "77", "after_payment_id": "0"}
    url = f"/accounting/invoices/{inv.id}/payments"
    assert b"Payment recorded" in c.post(url, data=form, follow_redirects=True).data
    # the same page posted again (double click, back and resubmit): no second payment, and no false error
    assert b"Payment recorded" in c.post(url, data=form, follow_redirects=True).data
    assert CustomerPayment.query.count() == 1 and db.session.get(CustomerInvoice, inv.id).amount_paid == D("500.00")
    # a changed entry from the same (now stale) page is refused: the ledger moved after the page was drawn (see stale54 for more)
    changed = c.post(url, data={**form, "reference": "78"}, follow_redirects=True)
    assert b"changed after this page was opened" in changed.data and CustomerPayment.query.count() == 1
    c.post(url, data={**form, "reference": "78", "after_payment_id": str(CustomerPayment.query.one().id)}, follow_redirects=True)
    assert CustomerPayment.query.count() == 2
    # a freshly drawn page carries the new id: an identical second payment is a deliberate one and needs its confirmation
    fresh = c.get(f"/accounting/invoices/{inv.id}").get_data(as_text=True)
    last = max(p.id for p in CustomerPayment.query.all())
    assert f'name="after_payment_id" value="{last}"' in fresh
    twin = c.post(url, data={**form, "reference": "78", "after_payment_id": str(last)}, follow_redirects=True)
    assert b"just recorded" in twin.data and CustomerPayment.query.count() == 2
    sure = c.post(url, data={**form, "reference": "78", "after_payment_id": str(last), "confirm_duplicate": "1"}, follow_redirects=True)
    assert b"Payment recorded" in sure.data and CustomerPayment.query.count() == 3
    # malformed identity is refused with nothing recorded
    for bad in ("x", "-1", "1_0", "9" * 40, " 3"):
        r = c.post(url, data={**form, "reference": "z" + bad, "after_payment_id": bad}, follow_redirects=True)
        assert b"out of date" in r.data
    assert CustomerPayment.query.count() == 3


def test_construction_replay_after_a_reversal_is_not_posted_again_and_a_fresh_entry_is(app, people, job):
    from tests.auth_fixtures import login_office_user
    inv = _sent(people, job)
    c = app.test_client()
    login_office_user(c, email="ben.office@example.invalid", password="office-test-password")
    url = f"/accounting/invoices/{inv.id}/payments"
    form = {"amount": "500", "method": "CHEQUE", "reference": "77", "after_payment_id": "0"}
    c.post(url, data=form, follow_redirects=True)
    pay = CustomerPayment.query.one()
    c.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "wrong invoice"}, follow_redirects=True)
    assert db.session.get(CustomerInvoice, inv.id).amount_paid == D("0.00")
    stale = c.post(url, data=form, follow_redirects=True)           # the old page pressed again
    assert b"already entered and has since been reversed" in stale.data and b"Payment recorded" not in stale.data
    assert CustomerPayment.query.count() == 1 and db.session.get(CustomerInvoice, inv.id).amount_paid == D("0.00")
    # entering the same payment again from a freshly drawn page is the legitimate correction and posts once
    fresh = {**form, "after_payment_id": str(pay.id)}
    assert b"Payment recorded" in c.post(url, data=fresh, follow_redirects=True).data
    c.post(url, data=fresh, follow_redirects=True)
    assert CustomerPayment.query.count() == 2 and db.session.get(CustomerInvoice, inv.id).amount_paid == D("500.00")
    # payments never cross invoices: the same press against another invoice is judged on that invoice alone
    other = acc.create_invoice(ORG, job["project"], user=people["ben"], proposal_id=job["proposal"].id, kind="DEPOSIT", percent="20")
    other.status = "SENT"
    db.session.commit()
    assert other.id != inv.id
    r = c.post(f"/accounting/invoices/{other.id}/payments", data={**form, "after_payment_id": "0"}, follow_redirects=True)
    assert b"Payment recorded" in r.data and db.session.get(CustomerInvoice, other.id).amount_paid == D("500.00")
    assert db.session.get(CustomerInvoice, inv.id).amount_paid == D("500.00")
    # a payment keeps the invoice ledger equal to the live rows
    for i in (inv, other):
        live = sum((p.amount for p in CustomerPayment.query.filter_by(invoice_id=i.id).all() if not p.is_reversed), D("0"))
        assert live == db.session.get(CustomerInvoice, i.id).amount_paid


def test_service_balance_and_profit_after_payment_corrections(app, people, job):
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.services import service_job as sj
    from tests.service_forms import submit
    from tests.test_v2_payment_reversal_reentry import _client, _paid, _service_invoice

    order_id, inv_id, total = _service_invoice(people["ben"])
    before = sj.profit(ORG, order_id)
    c = _client(app)
    pay = lambda amount, token: submit(c, f"/service/{order_id}/payments", follow_redirects=True,
                                       data={"amount": amount, "method": "CHEQUE", "submission_token": token})
    pay("300", "s-1")
    pay("300", "s-1")                                   # a double click
    first = ServiceJobPayment.query.one()
    submit(c, f"/service/{order_id}/payments/{first.id}/reverse", data={"reason": "Keyed 300, was 200"}, follow_redirects=True)
    stale = pay("300", "s-1")                           # the old page again: reversed, not posted, and says so
    assert b"has since been reversed" in stale.data and _paid(ServiceJobInvoice, inv_id) == D("0.00")
    pay("200", "s-2")
    pay("200", "s-2")
    live = sum((p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv_id).all() if p.status == "RECEIVED"), D("0"))
    assert live == D("200.00") == _paid(ServiceJobInvoice, inv_id)
    page = c.get(f"/service/{order_id}").get_data(as_text=True)
    assert f"{total - D('200.00')}" in page.replace(",", "")                     # the Office page shows what is still owing
    after = sj.profit(ORG, order_id)                                             # profit is from the invoice and approved work: payments never move it
    assert {k: after.get(k) for k in ("state", "revenue", "parts_cost", "hours")} == {k: before.get(k) for k in ("state", "revenue", "parts_cost", "hours")}
    assert after.get("profit") == before.get("profit") and after.get("margin") == before.get("margin")


# ------------------------------------------------------------------ payment84: a duplicate service payment is warned about and corrected
def test_an_identical_service_payment_with_a_new_page_id_is_warned_about_and_a_real_second_one_is_confirmed(app):
    from app.models.service_job import ServiceJobPayment
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from tests.test_v2_service_job_end_to_end import ORG as O, _linked_worker, _owner

    owner = _owner()
    order, inv = _service(owner, _linked_worker(owner))  # a $100 invoice
    sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", submission_token="pg-1")
    with pytest.raises(sw.ServiceError, match="just recorded"):  # a reload or a second tab: a new page id, the same payment
        sj.record_payment(O, order.id, user=owner, amount="40", method="CASH", submission_token="pg-2")
    assert ServiceJobPayment.query.count() == 1 and sj.live_invoice(O, order.id).amount_paid == D("40.00")
    # a different amount, method or day is a different payment and needs no tick
    sj.record_payment(O, order.id, user=owner, amount="10", method="CASH", submission_token="pg-3")
    sj.record_payment(O, order.id, user=owner, amount="40", method="CHEQUE", submission_token="pg-4")
    assert ServiceJobPayment.query.count() == 3 and sj.live_invoice(O, order.id).amount_paid == D("90.00")


def test_a_service_payment_entered_twice_is_corrected_by_reversing_the_duplicate_and_history_is_kept(app):
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from tests.test_v2_service_job_end_to_end import ORG as O, _linked_worker, _owner

    owner = _owner()
    order, inv = _service(owner, _linked_worker(owner))
    first = sj.record_payment(O, order.id, user=owner, amount="50", method="E_TRANSFER", submission_token="dp-1")
    dup = sj.record_payment(O, order.id, user=owner, amount="50", method="E_TRANSFER", submission_token="dp-2", confirm_duplicate=True)
    assert sj.live_invoice(O, order.id).amount_paid == D("100.00") and sj.live_invoice(O, order.id).status == "PAID"
    sj.reverse_payment(O, order.id, dup.id, user=owner, reason="Entered twice; the customer paid once")
    db.session.expire_all()
    live = sj.live_invoice(O, order.id)
    assert live.amount_paid == D("50.00") and live.status == "SENT"  # back to owing $50, not paid
    rows = {p.id: p for p in ServiceJobPayment.query.all()}
    assert rows[first.id].status == "RECEIVED" and rows[dup.id].status == "REVERSED" and rows[dup.id].reversed_reason
    with pytest.raises(sw.ServiceError, match="already reversed"):  # a second tab pressing Reverse again
        sj.reverse_payment(O, order.id, dup.id, user=owner, reason="again")
    assert sj.live_invoice(O, order.id).amount_paid == D("50.00")
    # the real $50 is still owed and can be recorded once, as a fresh payment
    sj.record_payment(O, order.id, user=owner, amount="50", method="CHEQUE", submission_token="dp-3")
    assert sj.live_invoice(O, order.id).status == "PAID"
    live_total = sum((p.amount for p in ServiceJobPayment.query.all() if p.status == "RECEIVED"), D("0"))
    assert live_total == D("100.00")


def test_the_service_payment_page_warns_in_plain_words_offers_the_tick_and_records_the_confirmed_second_payment(app, people, job):
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from tests.test_v2_payment_reversal_reentry import _client, _paid, _service_invoice, submit

    order_id, inv_id, total = _service_invoice(people["ben"])
    c = _client(app)
    assert "confirm_duplicate" in c.get(f"/service/{order_id}").get_data(as_text=True)
    submit(c, f"/service/{order_id}/payments", follow_redirects=True, data={"amount": "100", "method": "CHEQUE", "submission_token": "w-1"})
    r = submit(c, f"/service/{order_id}/payments", follow_redirects=True, data={"amount": "100", "method": "CHEQUE", "submission_token": "w-2"})
    assert b"just recorded" in r.data and b"Nothing was recorded" in r.data and _paid(ServiceJobInvoice, inv_id) == D("100.00")
    submit(c, f"/service/{order_id}/payments", follow_redirects=True,
           data={"amount": "100", "method": "CHEQUE", "submission_token": "w-3", "confirm_duplicate": "1"})
    assert _paid(ServiceJobInvoice, inv_id) == D("200.00") and ServiceJobPayment.query.filter_by(invoice_id=inv_id).count() == 2
