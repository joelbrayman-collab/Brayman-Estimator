"""V2-006 F: a construction payment form drawn BEFORE the invoice's payments changed. Posted again with a changed amount or reference it is
refused with reload feedback; the exact replay and genuine entries from freshly drawn forms still work; a reversal also stales older forms;
two presses racing from one form record once. Uses the served form's own hidden fields. Synthetic only."""
from __future__ import annotations

import threading
from decimal import Decimal as D

import pytest
from lxml import html as lxml_html
from sqlalchemy.pool import NullPool

from app import create_app, db
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.services import accounting as acc
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG, ensure_default_organization
from tests.test_accounting_quickbooks import job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 's.db'}",
                              "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"check_same_thread": False, "timeout": 30}, "poolclass": NullPool},
                              "SECRET_KEY": "test-secret-stale54", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        yield application
        db.session.remove()


def _login(app):
    from tests.auth_fixtures import login_office_user
    c = app.test_client()
    login_office_user(c, email="ben.office@example.invalid", password="office-test-password")
    return c


def _drawn(c, inv_id):
    """The hidden fields the served payment form carries, as the browser would post them."""
    page = lxml_html.fromstring(c.get(f"/accounting/invoices/{inv_id}").data)
    form = page.xpath("//form[@data-record-payment]")[0]
    return {i.get("name"): i.get("value") for i in form.xpath(".//input[@type='hidden']") if i.get("name") != "csrf_token"}


def _sent(people, job):
    inv = acc.create_invoice(ORG, job["project"], user=people["ben"], proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    db.session.commit()
    return inv


def _post(c, inv_id, hidden, **fields):
    return c.post(f"/accounting/invoices/{inv_id}/payments", data={**hidden, "method": "CHEQUE", **fields}, follow_redirects=True)


def _paid(inv_id):
    db.session.expire_all()
    return D(db.session.get(CustomerInvoice, inv_id).amount_paid)


STALE = b"changed after this page was opened"


def test_a_stale_form_with_a_changed_entry_is_refused_and_fresh_forms_still_post(app, people, job):
    inv = _sent(people, job)
    c = _login(app)
    page_a = _drawn(c, inv.id)                      # drawn before any payment
    page_b = _drawn(c, inv.id)                      # a second tab, same state
    assert b"Payment recorded" in _post(c, inv.id, page_a, amount="500", reference="77").data
    assert _paid(inv.id) == D("500.00")
    # the second tab, same stale page: a changed reference, a changed amount, and the same entry typed differently are all refused
    for fields in ({"amount": "500", "reference": "78"}, {"amount": "600", "reference": "77"}, {"amount": "1", "reference": ""}):
        r = _post(c, inv.id, page_b, **fields)
        assert STALE in r.data and b"Payment recorded" not in r.data
    assert CustomerPayment.query.count() == 1 and _paid(inv.id) == D("500.00")
    # exact replay of the first press: still a quiet no-op
    assert b"Payment recorded" in _post(c, inv.id, page_a, amount="500", reference="77").data
    assert CustomerPayment.query.count() == 1
    # a freshly drawn form carries the new state: a genuine second payment posts, and the next fresh form again
    assert b"Payment recorded" in _post(c, inv.id, _drawn(c, inv.id), amount="500", reference="78").data
    assert b"Payment recorded" in _post(c, inv.id, _drawn(c, inv.id), amount="250", reference="79").data
    assert CustomerPayment.query.count() == 3 and _paid(inv.id) == D("1250.00")
    # the refusal never touched the ledger: live payments equal the invoice
    assert sum((p.amount for p in CustomerPayment.query.all() if not p.is_reversed), D("0")) == _paid(inv.id)


def test_a_reversal_also_stales_older_forms_but_not_a_fresh_one(app, people, job):
    inv = _sent(people, job)
    c = _login(app)
    assert b"Payment recorded" in _post(c, inv.id, _drawn(c, inv.id), amount="500", reference="77").data
    old = _drawn(c, inv.id)                         # drawn with 500.00 paid
    pay = CustomerPayment.query.one()
    c.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "wrong invoice"}, follow_redirects=True)
    assert _paid(inv.id) == D("0.00")
    r = _post(c, inv.id, old, amount="300", reference="80")           # a new payment typed against a balance that was true before the reversal
    assert STALE in r.data and CustomerPayment.query.count() == 1 and _paid(inv.id) == D("0.00")
    assert b"Payment recorded" in _post(c, inv.id, _drawn(c, inv.id), amount="300", reference="80").data
    assert _paid(inv.id) == D("300.00") and CustomerPayment.query.count() == 2
    # a form with a forged or malformed state is refused too, with nothing recorded
    fresh = _drawn(c, inv.id)
    for bad in ({"after_payment_id": "x"}, {"after_payment_id": "9" * 40}, {"paid_basis": "1.00"}):
        r = _post(c, inv.id, {**fresh, **bad}, amount="1", reference="z")
        assert (STALE in r.data or b"out of date" in r.data) and CustomerPayment.query.count() == 2


def test_two_presses_racing_from_one_form_record_once(app, people, job):
    inv = _sent(people, job)
    inv_id = inv.id
    hidden = _drawn(_login(app), inv_id)
    # (a) the same press twice at once: one payment
    # (b) two different entries from the same form at once: exactly one is recorded, the other is refused
    for label, entries in (("same", [("500", "77"), ("500", "77")]), ("different", [("500", "81"), ("600", "82")])):
        db.session.expire_all()
        base_count = CustomerPayment.query.count()
        hidden = _drawn(_login(app), inv_id)
        gate, outcome = threading.Barrier(2), []

        def press(amount, reference):
            with app.app_context():
                c = _login(app)
                gate.wait(10)
                r = _post(c, inv_id, hidden, amount=amount, reference=reference)
                outcome.append((b"Payment recorded" in r.data, STALE in r.data))

        threads = [threading.Thread(target=press, args=e) for e in entries]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        db.session.expire_all()
        added = CustomerPayment.query.count() - base_count
        assert added == 1, (label, outcome, added)
        if label == "different":
            assert sorted(outcome) == [(False, True), (True, False)], outcome
        assert sum((p.amount for p in CustomerPayment.query.all() if not p.is_reversed), D("0")) == _paid(inv_id)
