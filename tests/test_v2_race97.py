"""Simultaneous Office invoice, payment and void presses from independent clients on a real file database (threads released at a
barrier). Exactly one invoice per press target, a payment and a void never both win, double voids and double reversals are single,
and the ledger (invoice totals, payments, paid status) stays consistent. Synthetic only."""
from __future__ import annotations

import threading
from decimal import Decimal as D

import pytest

from app import db
from app.models.accounting import CustomerInvoice, INVOICE_VOID
from app.models.customer_payment import CustomerPayment
from app.services import accounting as acc
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import job, people  # noqa: F401
from tests.test_v2_stale54 import _drawn, _login, _sent, app  # noqa: F401
from tests.test_v2_void88 import _open

pytestmark = pytest.mark.no_office_auth


def _fire(app, jobs):
    """jobs: [(path, data)] each from its own freshly signed-in client, released together. Returns the status codes."""
    gate, codes, errors = threading.Barrier(len(jobs)), [None] * len(jobs), []

    def go(i):
        with app.app_context():
            c = _login(app)
            gate.wait(15)
            try:
                codes[i] = c.post(jobs[i][0], data=jobs[i][1]).status_code
            except Exception as exc:  # reported, never swallowed
                errors.append(repr(exc)[:300])

    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in threads]
    [t.join(90) for t in threads]
    assert not errors, errors
    return codes


def _live(job, **kw):
    db.session.expire_all()
    return CustomerInvoice.query.filter(CustomerInvoice.project_id == job["project"].id,
                                        CustomerInvoice.status != INVOICE_VOID).filter_by(**kw).all()


def test_two_clients_billing_the_same_change_order_at_once_make_one_invoice(app, people, job):
    held = _open(_login(app), job, "data-invoice-from-change-order")
    url = f"/accounting/projects/{job['project'].id}/invoices/new"
    codes = _fire(app, [(url, {**held, "change_order_id": str(job["co"].id)})] * 2)
    assert all(code in (200, 302) for code in codes), codes
    assert len(_live(job, change_order_id=job["co"].id)) == 1


@pytest.mark.parametrize("kind,extra", [("DEPOSIT", {"percent": "30"}), ("FINAL", {})])
def test_two_clients_billing_the_same_proposal_kind_at_once_make_one_invoice(app, people, job, kind, extra):
    held = _open(_login(app), job, "data-invoice-from-proposal")
    url = f"/accounting/projects/{job['project'].id}/invoices/new"
    data = {**held, "proposal_id": str(job["proposal"].id), "kind": kind, **extra}
    codes = _fire(app, [(url, data)] * 2)
    assert all(code in (200, 302) for code in codes), codes
    assert len(_live(job, kind=kind)) == 1


def test_a_payment_and_a_void_at_the_same_moment_never_both_win(app, people, job):
    inv = _sent(people, job)
    inv_id = inv.id
    hidden = _drawn(_login(app), inv_id)
    codes = _fire(app, [(f"/accounting/invoices/{inv_id}/payments", {**hidden, "method": "CHEQUE", "amount": "500", "reference": "R1"}),
                        (f"/accounting/invoices/{inv_id}/void", {"reason": "created in error"})])
    db.session.expire_all()
    row = db.session.get(CustomerInvoice, inv_id)
    live = [p for p in CustomerPayment.query.filter_by(invoice_id=inv_id).all() if not p.is_reversed]
    assert not (row.status == INVOICE_VOID and live), (codes, row.status, [p.amount for p in live])   # a void invoice never holds money
    assert D(row.amount_paid) == sum((p.amount for p in live), D("0"))


def test_two_voids_at_once_void_it_once_and_leave_one_event(app, people, job):
    from app.models.accounting import AccountingEvent

    inv = _sent(people, job)
    codes = _fire(app, [(f"/accounting/invoices/{inv.id}/void", {"reason": "created in error"})] * 2)
    assert all(code in (200, 302) for code in codes), codes
    db.session.expire_all()
    assert db.session.get(CustomerInvoice, inv.id).status == INVOICE_VOID
    voids = [e for e in AccountingEvent.query.all() if (e.note or "") == "created in error" and e.record_key == inv.number]
    assert len(voids) == 1


def test_a_payment_reversed_twice_at_once_is_reversed_once_and_the_paid_total_is_exact(app, people, job):
    inv = _sent(people, job)
    inv_id = inv.id
    c = _login(app)
    c.post(f"/accounting/invoices/{inv_id}/payments", data={**_drawn(c, inv_id), "method": "CHEQUE", "amount": "500", "reference": "R9"})
    db.session.expire_all()
    (pay,) = CustomerPayment.query.filter_by(invoice_id=inv_id).all()
    pid = pay.id
    codes = _fire(app, [(f"/accounting/payments/{pid}/reverse", {"reason": "bounced"})] * 2)
    assert all(code in (200, 302) for code in codes), codes
    db.session.expire_all()
    assert CustomerPayment.query.filter_by(invoice_id=inv_id).count() == 1 and db.session.get(CustomerPayment, pid).is_reversed
    assert D(db.session.get(CustomerInvoice, inv_id).amount_paid) == D("0")
