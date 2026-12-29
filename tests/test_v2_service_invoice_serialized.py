"""Service invoice actions are serialised per company and bound to the invoice the form was served for. On a FILE SQLite database
with separate signed-in Office sessions (threads released together): two served payment forms cannot both post against one balance,
a payment and a void never leave money on a void invoice, one approved call never gets two live invoices or a numbering error, an old
payment/void/send form from before a void-and-reissue cannot touch the replacement, a stale send sends nothing, a form with no
reference is refused, and exact retries stay safe. Everything is captured locally; nothing is sent. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state

from decimal import Decimal as D

import pytest
from lxml import html as lxml_html

from tests.service_forms import submit
from tests.test_v2_field_week_from_seed import (  # noqa: F401
    _a_time_and_materials_call_ready_to_invoice, _login, _ok, _profit_text, week)
from tests.test_v2_quote_customer_answer import _race
from tests.test_v2_quote_recipient import _captured

EMAIL = "bakery@synthetic.test"


def _inv(oid, which="live"):
    from app import db
    from app.models.service_job import ServiceJobInvoice
    db.session.expire_all()
    q = ServiceJobInvoice.query.filter_by(work_order_id=oid).order_by(ServiceJobInvoice.id)
    return [i for i in q.all() if (which == "all" or i.status != "VOID")] if which != "void" else [i for i in q.all() if i.status == "VOID"]


def _ledger(inv_id):
    from app import db
    from app.models.service_job import ServiceJobPayment
    db.session.expire_all()
    return sum((p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv_id, status="RECEIVED")), D("0.00"))


def _paid(inv_id):
    from app import db
    from app.models.service_job import ServiceJobInvoice
    db.session.expire_all()
    return db.session.get(ServiceJobInvoice, inv_id).amount_paid


def _make(week, rate="100"):
    """Scenario A's call, invoiced at `rate` (100/h gives $259.90 with HST)."""
    seed, out, app, office, tech, public = week
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": rate, "billed_to_email": EMAIL, **_state(oid)}))
    (inv,) = _inv(oid)
    return oid, inv.id


def _sessions(week, n=2):
    seed, out, app, *_ = week
    cs = [app.test_client() for _ in range(n)]
    for c in cs:
        _login(c, app, seed.OFFICE[0])
    return cs


def _form(client, oid, kind):
    """The form exactly as the call page serves it: (action, every field it carries)."""
    page = lxml_html.fromstring(client.get(f"/service/{oid}").data)
    xp = {"pay": "//form[@data-payment-form]", "void": "//form[contains(@action,'/invoice/void')]",
          "send": "//form[@data-invoice-send]", "reverse": "//form[contains(@action,'/reverse')]"}[kind]
    form = page.xpath(xp)[0]
    data = {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}
    for sel in form.xpath(".//select[@name]"):
        data[sel.get("name")] = sel.xpath("./option")[0].get("value")
    return form.get("action"), data


def _pay_data(client, oid, amount):
    action, data = _form(client, oid, "pay")
    return action, {**data, "amount": amount, "method": "CHEQUE"}


def _post(client, action, data):
    r = client.post(action, data=dict(data), follow_redirects=False)
    return r.status_code


def _flash(client, oid):
    return client.get(f"/service/{oid}").data


@pytest.mark.parametrize("trial", range(4))
def test_two_served_payment_forms_for_160_against_259_90_post_one_payment_and_the_ledger_matches_the_invoice(week, trial):
    oid, inv_id = _make(week)
    a, b = _sessions(week)
    (act_a, form_a), (act_b, form_b) = _pay_data(a, oid, "160.00"), _pay_data(b, oid, "160.00")
    assert form_a["submission_token"] != form_b["submission_token"]                       # two real, separate forms
    results = _race([lambda: _post(a, act_a, form_a), lambda: _post(b, act_b, form_b)])
    assert results == [302, 302]
    assert _ledger(inv_id) == _paid(inv_id) == D("160.00")                                # one payment; never $320 on a $160 invoice
    from app.models.service_job import ServiceJobPayment
    assert ServiceJobPayment.query.filter_by(invoice_id=inv_id).count() == 1
    assert D("259.90") - _paid(inv_id) == D("99.90")


@pytest.mark.parametrize("trial", range(3))
def test_parallel_payments_that_would_each_fit_still_serialise_and_the_loser_reloads(week, trial):
    oid, inv_id = _make(week)
    a, b, c = _sessions(week, 3)
    forms = [(x, *_pay_data(x, oid, "50.00")) for x in (a, b, c)]
    _race([(lambda x=x, act=act, d=d: _post(x, act, d)) for x, act, d in forms])
    assert _ledger(inv_id) == _paid(inv_id) == D("50.00")                                 # the form served before the first payment is stale
    # the loser reloads, sees the new balance and pays on purpose
    act, data = _pay_data(a, oid, "50.00")
    _ok(a.post(act, data=data))
    assert _ledger(inv_id) == _paid(inv_id) == D("100.00")


def test_void_and_reissue_leave_the_old_payment_void_and_send_forms_unable_to_touch_the_replacement(week):
    seed, out, app, office, tech, public = week
    oid, old_id = _make(week)
    pay_act, pay_form = _pay_data(office, oid, "50.00")                                    # served for the OLD invoice
    void_act, void_form = _form(office, oid, "void")
    send_act, send_form = _form(office, oid, "send")
    assert (pay_form["invoice_id"], void_form["invoice_id"], send_form["invoice_id"]) == (str(old_id),) * 3
    _ok(office.post(void_act, data={**void_form, "reason": "Wrong rate"}))
    _ok(submit(office, f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "125", "billed_to_email": "other@synthetic.test"}))
    (new,) = _inv(oid)
    assert new.id != old_id and new.total == D("316.40") and new.billed_to_email == "other@synthetic.test"
    before = (_paid(new.id), _captured("other@synthetic.test"), _captured(EMAIL))
    # the old payment form: refused, nothing on the replacement
    assert _post(office.c, pay_act, pay_form) == 302
    assert (_paid(new.id), _ledger(new.id)) == (D("0.00"), D("0.00"))
    # replaying the old Void does not void the replacement (an exact retry of something that already happened)
    r = office.post(void_act, data={**void_form, "reason": "Wrong rate"}, follow_redirects=True)
    assert [i.id for i in _inv(oid)] == [new.id] and _inv(oid)[0].status != "VOID"
    # the old Send form sends nothing to the replacement's recipient or the old one
    office.post(send_act, data=dict(send_form), follow_redirects=True)
    assert (_paid(new.id), _captured("other@synthetic.test"), _captured(EMAIL)) == before
    # the replacement's own forms work
    act, data = _pay_data(office, oid, "100.00")
    assert data["invoice_id"] == str(new.id)
    _ok(office.post(act, data=data))
    assert _ledger(new.id) == _paid(new.id) == D("100.00")
    _ok(office.post(*[_form(office, oid, "send")[0]], data=_form(office, oid, "send")[1]))
    assert _captured("other@synthetic.test") == 1
    assert [i for i in _inv(oid, "void")][0].amount_paid == D("0.00")


@pytest.mark.parametrize("trial", range(4))
def test_concurrent_void_and_payment_never_leave_money_on_a_void_invoice(week, trial):
    oid, inv_id = _make(week)
    a, b = _sessions(week)
    void_act, void_form = _form(a, oid, "void")
    pay_act, pay_form = _pay_data(b, oid, "160.00")
    _race([lambda: _post(a, void_act, {**void_form, "reason": "Wrong rate"}), lambda: _post(b, pay_act, pay_form)])
    from app import db
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    db.session.expire_all()
    inv = db.session.get(ServiceJobInvoice, inv_id)
    received = ServiceJobPayment.query.filter_by(invoice_id=inv_id, status="RECEIVED").count()
    if inv.status == "VOID":
        assert received == 0 and inv.amount_paid == D("0.00")                           # void won: the payment was refused
    else:
        assert received == 1 and inv.amount_paid == D("160.00") == _ledger(inv_id)       # payment won: the void was refused
    assert not (inv.status == "VOID" and _ledger(inv_id) != 0)


@pytest.mark.parametrize("trial", range(4))
def test_concurrent_create_invoice_on_one_approved_call_makes_one_invoice_and_no_numbering_error(week, trial):
    seed, out, app, office, tech, public = week
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    form = page.xpath("//form[@data-invoice-form]")[0]
    data = {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}
    data.update(bill_rate="100", tax_percent="13", billed_to_email=EMAIL)
    cs = _sessions(week, 4)
    results = _race([(lambda c=c: _post(c, form.get("action"), data)) for c in cs])
    assert results == [302] * 4                                                           # nobody got a database error page
    invoices = _inv(oid, "all")
    assert len(invoices) == 1 and len({i.number for i in invoices}) == 1
    assert invoices[0].total == D("259.90")


def test_numbers_are_never_reused_when_calls_are_invoiced_one_after_another_and_after_a_void(week):
    oid, first = _make(week)
    seed, out, app, office, tech, public = week
    act, data = _form(office, oid, "void")
    _ok(office.post(act, data={**data, "reason": "x"}))
    _ok(submit(office, f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "125", "billed_to_email": EMAIL}))
    numbers = [i.number for i in _inv(oid, "all")]
    assert len(numbers) == len(set(numbers)) == 2


@pytest.mark.parametrize("trial", range(3))
def test_a_payment_racing_a_reversal_leaves_the_ledger_equal_to_the_invoice(week, trial):
    seed, out, app, office, tech, public = week
    oid, inv_id = _make(week)
    act, data = _pay_data(office, oid, "100.00")
    _ok(office.post(act, data=data))
    a, b = _sessions(week)
    rev_act, rev_form = _form(a, oid, "reverse")
    pay_act, pay_form = _pay_data(b, oid, "100.00")
    _race([lambda: _post(a, rev_act, {**rev_form, "reason": "Wrong customer"}), lambda: _post(b, pay_act, pay_form)])
    from app import db
    db.session.expire_all()
    assert _ledger(inv_id) == _paid(inv_id)
    assert _paid(inv_id) in (D("0.00"), D("100.00"), D("200.00"))
    # and the profit follows the live invoice, not the payments
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    assert sj.profit(ORG, oid)["revenue"] == D("230.00")                                  # 2 h x 100 + 2 parts at 15.00
    assert _profit_text(office, oid).startswith("Profit $")


def test_a_stale_send_sends_nothing_and_an_exact_retry_does_not_send_twice(week):
    seed, out, app, office, tech, public = week
    oid, inv_id = _make(week)
    act, form = _form(office, oid, "send")
    pay_act, pay_form = _pay_data(office, oid, "100.00")
    _ok(office.post(pay_act, data=pay_form))                                              # the balance changed after the send form was served
    office.post(act, data=dict(form), follow_redirects=True)
    assert _captured(EMAIL) == 0                                                          # the stale send went nowhere
    act, form = _form(office, oid, "send")
    _ok(office.post(act, data=dict(form)))
    assert _captured(EMAIL) == 1
    office.post(act, data=dict(form), follow_redirects=True)                              # the same form again (double tap)
    assert _captured(EMAIL) == 1
    act, form = _form(office, oid, "send")                                                # a deliberate resend from the fresh page
    _ok(office.post(act, data=dict(form)))
    assert _captured(EMAIL) == 2


def test_a_form_without_an_invoice_reference_is_refused_and_changes_nothing(week):
    seed, out, app, office, tech, public = week
    oid, inv_id = _make(week)
    pay_act, pay_form = _pay_data(office, oid, "100.00")
    _ok(office.post(pay_act, data=dict(pay_form)))
    (inv,) = _inv(oid)
    from app.models.service_job import ServiceJobPayment
    pay = ServiceJobPayment.query.filter_by(invoice_id=inv.id).one()
    before = (inv.amount_paid, inv.status, _captured(EMAIL))
    for what in ("pay", "void", "send", "reverse"):
        for drop in (("invoice_id", "basis"), ("invoice_id",), ("basis",)):
            if what == "reverse" and drop == ("basis",):
                continue
            try:
                act, data = _form(office, oid, what)
            except IndexError:                                                              # the void button is not served while a payment stands
                act, data = f"/service/{oid}/invoice/void", {"invoice_id": str(inv.id), "basis": "x"}
            data = {**data, "amount": "10.00", "method": "CASH", "reason": "x", "invoice_id": data.get("invoice_id", ""), "basis": data.get("basis", "")}
            for k in drop:
                data[k] = ""
            if what == "send" and drop == ("basis",):
                pass
            office.post(act, data=data, follow_redirects=True)
    (inv,) = _inv(oid)
    assert (inv.amount_paid, inv.status, _captured(EMAIL)) == before == (D("100.00"), "SENT", 0)
    from app import db
    db.session.expire_all()
    assert db.session.get(ServiceJobPayment, pay.id).status == "RECEIVED"
    # a wrong invoice number is refused as well
    act, data = _pay_data(office, oid, "10.00")
    office.post(act, data={**data, "invoice_id": str(inv.id + 999)}, follow_redirects=True)
    assert _paid(inv.id) == D("100.00")


def test_an_exact_retry_of_a_served_payment_form_posts_once_even_after_the_invoice_changed(week):
    seed, out, app, office, tech, public = week
    oid, inv_id = _make(week)
    act, data = _pay_data(office, oid, "100.00")
    _ok(office.post(act, data=dict(data)))
    _ok(office.post(act, data=dict(data)))                                                # the same form again: the first payment, once
    assert _ledger(inv_id) == _paid(inv_id) == D("100.00")
    act2, data2 = _pay_data(office, oid, "159.90")
    _ok(office.post(act2, data=data2))
    assert _ledger(inv_id) == _paid(inv_id) == D("259.90")
    _ok(office.post(act, data=dict(data)))                                                # a late retry after the invoice is paid: still once
    assert _ledger(inv_id) == D("259.90")
    assert _profit_text(office, oid).startswith("Profit $")
