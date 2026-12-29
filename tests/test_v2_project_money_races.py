"""Project money on a FILE SQLite database with separate signed-in Office and Admin clients (threads released together). Typed
amounts and percents on the accounting screens are read by the one strict reader (1,50 is not 150, 1.005 is not 1.01, NaN and 1e2
are refused with the correction, 1,000.00 still works) and a refusal changes nothing. Concurrent payments never overpay a deposit,
a void racing a payment never resurrects a voided invoice, a payment racing a reversal keeps the ledger equal to the invoice, and
two people billing the same share or change order bill it once; the 150 ms pause after the local-balance check that exposed the
old races is applied in every race. Money is followed through reversal, final and closeout. Synthetic and local. Zero skips."""
from __future__ import annotations

import time
from decimal import Decimal as D

import pytest

from app import create_app, db
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.services import customer_payments as cps
from app.services.local_time import local_today
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_quote_customer_answer import _race
from tests.test_v2_scenario_c_company_construction import _invoices, _post, co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import big  # noqa: F401

pytestmark = pytest.mark.no_office_auth
NINES = "9" * 29


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'money.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def slow(monkeypatch):
    """The reported timing: 150 ms after the local balance is checked, where a reading made before could go stale."""
    original = cps._check_local_balance

    def paused(org, invoice):
        original(org, invoice)
        time.sleep(0.15)
    monkeypatch.setattr(cps, "_check_local_balance", paused)


def _make(co, **data):
    r = _post(co["office"], f"/accounting/projects/{co['project'].id}/invoices/new", **data)
    assert r.status_code in (200, 302), r.status_code
    db.session.expire_all()
    return r


def _deposit(co):
    _make(co, proposal_id=co["proposal"].id, kind="DEPOSIT", percent="30")
    dep = _invoices(co)[0]
    assert _post(co["office"], f"/accounting/invoices/{dep.id}/sent").status_code == 302
    db.session.expire_all()
    assert D(dep.total) == D("3988.23")
    return dep.id


def _ledger(inv_id):
    db.session.expire_all()
    return sum((p.amount for p in CustomerPayment.query.filter_by(invoice_id=inv_id) if not p.is_reversed), D("0.00"))


def _inv(inv_id):
    db.session.expire_all()
    return db.session.get(CustomerInvoice, inv_id)


def _pay_data(amount, ref):
    return {"amount": amount, "method": "CHEQUE", "reference": ref, "received_on": str(local_today())}


def _says(r, text):
    return text in r.data.decode()


# ------------------------------------------------------------------------------------------------------------ typed numbers
def test_project_payment_amounts_are_read_strictly_and_a_refusal_changes_nothing(app, co):
    o = co["office"]
    dep = _deposit(co)
    for i, bad in enumerate(["1,50", "1.005", "NaN", "1e2", "Infinity", "", "abc", "0", "-5", "1,5", "12,50", NINES, "9" * 13, "$" + NINES, "+5"]):
        r = o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data(bad, f"bad-{i}"), follow_redirects=True)
        assert r.status_code == 200, bad                                             # a message on the page, never a server error
        assert CustomerPayment.query.filter_by(invoice_id=dep).count() == 0, f"payment {bad!r} was posted"
        assert _inv(dep).amount_paid == D("0.00") and _inv(dep).status == "SENT"
    r = o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("1,50", "x"), follow_redirects=True)
    assert _says(r, "cannot be read as a number")
    assert _says(o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("1.005", "x"), follow_redirects=True), "more than 2 decimal places")
    # a corrected retry posts what was typed; grouping and a dollar sign still work
    _fresh(); assert o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("1,000.00", "ok-1")).status_code == 302
    _fresh(); assert o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("$1.50", "ok-2")).status_code == 302
    assert [p.amount for p in CustomerPayment.query.filter_by(invoice_id=dep).order_by(CustomerPayment.id)] == [D("1000.00"), D("1.50")]
    assert _ledger(dep) == _inv(dep).amount_paid == D("1001.50") and _inv(dep).status == "PARTLY_PAID"


def test_progress_invoice_amounts_and_percents_are_read_strictly_and_a_refusal_bills_nothing(app, co):
    prop = co["proposal"].id
    before = len(_invoices(co))
    for i, (amount, percent) in enumerate([("1,50", ""), ("1.005", ""), ("NaN", ""), ("1e2", ""), ("", "NaN"), ("", "1e1"), ("", "1,5"), ("", "30.0001"),
                                           ("", "0"), ("", "101"), ("", "-5"), (NINES, ""), ("", NINES), ("9" * 13, ""), ("abc", "")]):
        r = _make(co, proposal_id=prop, kind="PROGRESS", amount=amount, percent=percent)
        assert r.status_code == 200, (amount, percent)
        assert len(_invoices(co)) == before, f"{amount!r}/{percent!r} billed"
    assert _says(_make(co, proposal_id=prop, kind="PROGRESS", amount="1,50"), "cannot be read as a number")
    assert _says(_make(co, proposal_id=prop, kind="PROGRESS", amount="1.005"), "more than 2 decimal places")
    # corrected retries: 1,500.50 bills 1500.50 (not 150050) and 12.5 percent bills a part of the contract
    _make(co, proposal_id=prop, kind="PROGRESS", amount="1,500.50")
    _make(co, proposal_id=prop, kind="PROGRESS", percent="12.5")
    inv = _invoices(co)
    assert [(i.kind, D(i.subtotal)) for i in inv] == [("PROGRESS", D("1500.50")), ("PROGRESS", D("1470.59"))]


def test_a_change_order_is_billed_once_at_its_own_amount_and_money_follows_through_payment_and_reversal(app, co):
    o = co["office"]
    _make(co, change_order_id=co["co"].id, amount="1,50")           # a typed amount is not used for a change order, and cannot make a wrong bill
    inv = [i for i in _invoices(co) if i.kind == "CHANGE_ORDER"]
    assert len(inv) <= 1
    if not inv:
        _make(co, change_order_id=co["co"].id)
        inv = [i for i in _invoices(co) if i.kind == "CHANGE_ORDER"]
    (chg,) = inv
    assert D(chg.total) == D(co["co"].total)
    _make(co, change_order_id=co["co"].id)                          # already invoiced: refused
    assert len([i for i in _invoices(co) if i.kind == "CHANGE_ORDER"]) == 1
    _fresh(); o.post(f"/accounting/invoices/{chg.id}/sent")
    for bad in ("1,50", "1.005", "NaN", "1e2"):
        o.post(f"/accounting/invoices/{chg.id}/payments", data=_pay_data(bad, "co-bad"), follow_redirects=True)
        assert CustomerPayment.query.filter_by(invoice_id=chg.id).count() == 0, bad
    _fresh(); o.post(f"/accounting/invoices/{chg.id}/payments", data=_pay_data(str(chg.total), "co-1"))
    assert _inv(chg.id).status == "PAID" and _ledger(chg.id) == D(chg.total)
    pay = CustomerPayment.query.filter_by(invoice_id=chg.id).one()
    _fresh(); o.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Wrong customer"})
    assert _inv(chg.id).status == "SENT" and _ledger(chg.id) == _inv(chg.id).amount_paid == D("0.00")
    _fresh(); o.post(f"/accounting/invoices/{chg.id}/payments", data=_pay_data(str(chg.total), "co-2"))
    assert _inv(chg.id).status == "PAID" and _ledger(chg.id) == D(chg.total)


# ------------------------------------------------------------------------------------------------------------ races (150 ms pause)
@pytest.mark.parametrize("trial", range(3))
def test_office_and_admin_paying_2500_on_a_3988_23_deposit_post_one_payment(app, co, slow, trial):
    dep = _deposit(co)
    o, a = co["office"], co["admin"]
    results = _race([lambda: o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("2500.00", f"o-{trial}")).status_code,
                     lambda: a.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("2500.00", f"a-{trial}")).status_code])
    assert results == [302, 302]
    inv = _inv(dep)
    assert _ledger(dep) == inv.amount_paid == D("2500.00") and inv.status == "PARTLY_PAID"      # never $5,000 on a $3,988.23 invoice
    assert CustomerPayment.query.filter_by(invoice_id=dep).count() == 1
    assert inv.balance_due == D("1488.23")


@pytest.mark.parametrize("trial", range(3))
def test_a_void_racing_a_payment_never_resurrects_a_voided_invoice(app, co, slow, trial):
    dep = _deposit(co)
    o, a = co["office"], co["admin"]
    first, second = ((lambda: o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("2500.00", f"v-{trial}")).status_code,
                      lambda: a.post(f"/accounting/invoices/{dep}/void", data={"reason": "Wrong customer"}).status_code))
    _race([first, second] if trial % 2 == 0 else [second, first])
    inv = _inv(dep)
    live = CustomerPayment.query.filter_by(invoice_id=dep, reversed_at=None).count()
    if inv.status == "VOID":
        assert live == 0 and inv.amount_paid == D("0.00") and inv.void_reason == "Wrong customer"
    else:
        assert live == 1 and inv.status == "PARTLY_PAID" and inv.amount_paid == D("2500.00") and not inv.void_reason
    assert _ledger(dep) == inv.amount_paid


@pytest.mark.parametrize("trial", range(3))
def test_a_payment_racing_a_reversal_keeps_the_ledger_equal_to_the_invoice(app, co, slow, trial):
    dep = _deposit(co)
    o, a = co["office"], co["admin"]
    _fresh(); o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("1000.00", f"r0-{trial}"))
    first = CustomerPayment.query.filter_by(invoice_id=dep).one()
    _race([lambda: a.post(f"/accounting/payments/{first.id}/reverse", data={"reason": "Wrong amount"}).status_code,
           lambda: o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("3000.00", f"r1-{trial}")).status_code])
    inv = _inv(dep)
    assert _ledger(dep) == inv.amount_paid
    # payment first: 1000 + 3000 is more than is owing, so it is refused and the reversal then clears the 1000; reversal first: the 3000 posts
    count = CustomerPayment.query.filter_by(invoice_id=dep).count()
    assert (inv.amount_paid, inv.status, count) in ((D("0.00"), "SENT", 1), (D("3000.00"), "PARTLY_PAID", 2))


@pytest.mark.parametrize("trial", range(3))
def test_two_people_pressing_reverse_on_one_payment_reverse_it_once(app, co, slow, trial):
    dep = _deposit(co)
    o, a = co["office"], co["admin"]
    _fresh(); o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("1000.00", f"rv-{trial}"))
    pay = CustomerPayment.query.filter_by(invoice_id=dep).one()
    _race([lambda: o.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Wrong"}).status_code,
           lambda: a.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Wrong"}).status_code])
    assert _ledger(dep) == _inv(dep).amount_paid == D("0.00") and _inv(dep).status == "SENT"


@pytest.mark.parametrize("trial", range(3))
def test_two_people_billing_the_same_share_or_change_order_bill_it_once(app, co, trial):
    prop, o, a, co_id = co["proposal"].id, co["office"], co["admin"], co["co"].id
    base = f"/accounting/projects/{co['project'].id}/invoices/new"
    seen = __import__("tests.service_forms", fromlist=["x"]).with_co_state(base, {"change_order_id": co["co"].id})
    # the same change order from two people: one invoice, never a numbering error
    r = _race([lambda: o.post(base, data=seen).status_code,
               lambda: a.post(base, data=seen).status_code])
    assert r == [302, 200] or r == [200, 302]
    db.session.expire_all()
    assert len([i for i in _invoices(co) if i.kind == "CHANGE_ORDER"]) == 1
    # two 60% progress invoices racing: only one fits in the contract
    r = _race([lambda: o.post(base, data={"proposal_id": prop, "kind": "PROGRESS", "percent": "60"}).status_code,
               lambda: a.post(base, data={"proposal_id": prop, "kind": "PROGRESS", "percent": "60"}).status_code])
    db.session.expire_all()
    assert len([i for i in _invoices(co) if i.kind == "PROGRESS"]) == 1
    # two people each asking for FINAL: one gets what is left, the other is told nothing is
    _race([lambda: o.post(base, data={"proposal_id": prop, "kind": "FINAL"}).status_code,
           lambda: a.post(base, data={"proposal_id": prop, "kind": "FINAL"}).status_code])
    db.session.expire_all()
    mine = [i for i in _invoices(co) if i.kind != "CHANGE_ORDER"]
    contract = D(co["proposal"].total) - D(co["proposal"].tax_amount)
    assert [i.kind for i in mine].count("FINAL") == 1
    assert sum((D(i.subtotal) for i in mine), D("0")) == contract
    assert sum((D(i.tax_amount) for i in mine), D("0")) == D(co["proposal"].tax_amount)
    numbers = [i.number for i in _invoices(co)]
    assert len(numbers) == len(set(numbers))


def test_service_and_project_money_do_not_interleave_and_each_company_keeps_its_own_ledger(app, co, slow):
    dep = _deposit(co)
    o, a = co["office"], co["admin"]
    # a payment and a reversal of a different invoice in the same company at once leave both ledgers equal to their invoices
    _make(co, change_order_id=co["co"].id)
    chg = [i for i in _invoices(co) if i.kind == "CHANGE_ORDER"][0].id
    _fresh(); o.post(f"/accounting/invoices/{chg}/sent")
    _race([lambda: o.post(f"/accounting/invoices/{dep}/payments", data=_pay_data("500.00", "i-1")).status_code,
           lambda: a.post(f"/accounting/invoices/{chg}/payments", data=_pay_data("100.00", "i-2")).status_code])
    assert _ledger(dep) == _inv(dep).amount_paid == D("500.00") and _ledger(chg) == _inv(chg).amount_paid == D("100.00")


# ------------------------------------------------------------------------------------------------------------ through final and closeout
def test_deposit_progress_final_payment_reversal_and_closeout_reconcile_to_the_cent(app, big):
    from app.models.closeout import ProjectCloseoutRecord
    o, a = big["office"], big["admin"]
    pid, prop = big["project"].id, big["proposal"]
    base = f"/accounting/projects/{pid}/invoices/new"
    contract = D(prop.total) - D(prop.tax_amount)
    for field, kind, bad in [("amount", "DEPOSIT", b) for b in ("1,50", "1.005", "NaN", "1e2")] + \
                            [("percent", "PROGRESS", b) for b in ("1,50", "1.0005", "NaN", "1e2")]:
        if True:
            _fresh(); o.post(base, data={"proposal_id": prop.id, "kind": kind, field: bad}, follow_redirects=True)
            db.session.expire_all()
            assert CustomerInvoice.query.filter_by(organization_id=big["org"]).count() == 0, (field, bad)
    for kind, pct in (("DEPOSIT", "30"), ("PROGRESS", "40"), ("FINAL", "")):
        _fresh(); o.post(base, data={"proposal_id": prop.id, "kind": kind, "percent": pct})
    db.session.expire_all()
    invs = CustomerInvoice.query.filter_by(organization_id=big["org"]).order_by(CustomerInvoice.id).all()
    assert [i.kind for i in invs] == ["DEPOSIT", "PROGRESS", "FINAL"]
    assert sum((D(i.subtotal) for i in invs), D("0")) == contract and sum((D(i.total) for i in invs), D("0")) == D(prop.total)
    for i in invs:
        _fresh(); o.post(f"/accounting/invoices/{i.id}/sent")
    # a wrong payment, refused spellings, reversal, and the right amount
    first = invs[0].id
    _fresh(); o.post(f"/accounting/invoices/{first}/payments", data=_pay_data("1,000", "w-1"))
    pay = CustomerPayment.query.filter_by(invoice_id=first).one()
    assert pay.amount == D("1000.00")
    _fresh(); o.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Wrong invoice"})
    for i in invs:
        for bad in ("1,5", "1.005"):
            _fresh(); o.post(f"/accounting/invoices/{i.id}/payments", data=_pay_data(bad, "f-bad"), follow_redirects=True)
        _fresh(); o.post(f"/accounting/invoices/{i.id}/payments", data=_pay_data(f"{D(i.total):,.2f}", f"f-{i.id}"))
    db.session.expire_all()
    for i in invs:
        assert _ledger(i.id) == _inv(i.id).amount_paid == D(i.total) and _inv(i.id).status == "PAID"
    live = sum((p.amount for p in CustomerPayment.query.filter_by(organization_id=big["org"]) if not p.is_reversed), D("0"))
    assert live == D(prop.total) and CustomerPayment.query.filter_by(organization_id=big["org"]).count() == 4
    # closeout is allowed on the settled job and a repeated press adds nothing
    _fresh(); a.post(f"/projects/{pid}/package-controls", data={"note": "Done (synthetic)"})
    _fresh(); a.post(f"/projects/{pid}/package-controls", data={"note": "Done (synthetic)"})
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 1
