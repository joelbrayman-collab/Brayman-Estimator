"""V2 M2-A acceptance: payment recording, reversal, structured schedule, holdback, and company isolation. Synthetic data."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import Client, Project
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment, PaymentMilestone
from app.models.organization import Organization
from app.services import accounting as acc
from app.services import customer_payments as cp
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401  (fixtures)

pytestmark = pytest.mark.no_office_auth


def _sent(invoice):
    invoice.status = "SENT"
    db.session.commit()
    return invoice


def test_payment_lifecycle_and_derived_status(app, people, job):
    ben = people["ben"]
    inv = _sent(acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30"))
    assert inv.total == Decimal("3988.23")
    p1 = cp.record_payment(ORG, inv.id, user=ben, amount="1,000.00", method="CHEQUE", reference="chq 1042")
    assert inv.amount_paid == Decimal("1000.00") and inv.status == "PARTLY_PAID" and inv.balance_due == Decimal("2988.23")
    cp.record_payment(ORG, inv.id, user=ben, amount="2988.23", method="E_TRANSFER")
    assert inv.status == "PAID" and inv.balance_due == Decimal("0.00")
    with pytest.raises(acc.AccountingError, match="more than the balance"):
        cp.record_payment(ORG, inv.id, user=ben, amount="0.01", method="CASH")
    cp.reverse_payment(ORG, p1.id, user=ben, reason="Cheque bounced")
    assert inv.amount_paid == Decimal("2988.23") and inv.status == "PARTLY_PAID"
    assert db.session.get(CustomerPayment, p1.id).is_reversed  # kept, never deleted
    with pytest.raises(acc.AccountingError, match="already reversed"):
        cp.reverse_payment(ORG, p1.id, user=ben, reason="again")
    assert sum(p.amount for p in cp.payments_for(ORG, inv, include_reversed=False)) == inv.amount_paid


def test_refusals(app, people, job):
    ben = people["ben"]
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="10")
    with pytest.raises(acc.AccountingError, match="Send the invoice"):
        cp.record_payment(ORG, inv.id, user=ben, amount="10", method="CASH")
    _sent(inv)
    for amount, text in (("0", "more than zero"), ("-5", "more than zero"), ("abc", "cannot be read as a number")):
        with pytest.raises(acc.AccountingError, match=text):
            cp.record_payment(ORG, inv.id, user=ben, amount=amount, method="CASH")
    with pytest.raises(acc.AccountingError, match="how the customer paid"):
        cp.record_payment(ORG, inv.id, user=ben, amount="10", method="BITCOIN")
    with pytest.raises(acc.AccountingError, match="future"):
        cp.record_payment(ORG, inv.id, user=ben, amount="10", method="CASH", received_on=local_today() + timedelta(days=1))
    acc.void_invoice(ORG, inv, user=ben, reason="wrong customer")
    with pytest.raises(acc.AccountingError, match="void"):
        cp.record_payment(ORG, inv.id, user=ben, amount="10", method="CASH")
    with pytest.raises(acc.AccountingError, match="why"):
        cp.reverse_payment(ORG, 1, user=ben, reason=" ")


def test_other_company_cannot_touch_payments(app, people, job):
    ben = people["ben"]
    inv = _sent(acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="10"))
    pay = cp.record_payment(ORG, inv.id, user=ben, amount="100", method="CASH")
    other = Organization(id="ORG-OTHER", legal_name="Other Co (synthetic)", display_name="Other Co (synthetic)")
    db.session.add(other)
    db.session.commit()
    with pytest.raises(acc.AccountingError, match="Not found"):
        cp.record_payment("ORG-OTHER", inv.id, user=ben, amount="1", method="CASH")
    with pytest.raises(acc.AccountingError, match="Not found"):
        cp.reverse_payment("ORG-OTHER", pay.id, user=ben, reason="x")
    assert cp.payments_for("ORG-OTHER", inv) == []


def test_schedule_milestones_invoicing_and_holdback(app, people, job):
    ben, project, proposal = people["ben"], job["project"], job["proposal"]
    steps = [{"label": "Deposit", "basis": "PERCENT", "value": 30},
             {"label": "Framing complete", "basis": "PERCENT", "value": 50, "holdback_percent": 10},
             {"label": "Final", "basis": "PERCENT", "value": 20, "holdback_percent": 10}]
    rows = cp.plan_schedule(ORG, project, proposal.id, steps, user=ben)
    assert [r.position for r in rows] == [1, 2, 3]
    with pytest.raises(acc.AccountingError, match="in order"):
        cp.invoice_milestone(ORG, project, rows[1].id, user=ben)
    dep = cp.invoice_milestone(ORG, project, rows[0].id, user=ben)
    assert dep.subtotal == Decimal("3529.41") and dep.kind == "DEPOSIT"
    mid = cp.invoice_milestone(ORG, project, rows[1].id, user=ben)
    assert mid.subtotal == Decimal("5882.36") and cp.holdback_amount(ORG, mid) == Decimal("588.24")
    assert cp.due_now(ORG, mid) == mid.balance_due - Decimal("588.24")
    with pytest.raises(acc.AccountingError, match="already invoiced"):
        cp.invoice_milestone(ORG, project, rows[0].id, user=ben)
    # replanning keeps what was invoiced and refuses a schedule over 100 %
    with pytest.raises(acc.AccountingError, match="more than the contract"):
        cp.plan_schedule(ORG, project, proposal.id, [{"label": "Rest", "basis": "PERCENT", "value": 30}], user=ben)
    again = cp.plan_schedule(ORG, project, proposal.id, [{"label": "Rest", "basis": "PERCENT", "value": 20}], user=ben)
    assert [r.label for r in again] == ["Deposit", "Framing complete", "Rest"]
    assert PaymentMilestone.query.filter_by(organization_id=ORG).count() == 3


def test_schedule_input_validation(app, people, job):
    ben, project, proposal = people["ben"], job["project"], job["proposal"]
    for bad, text in (([{"label": "", "basis": "PERCENT", "value": 10}], "give it a name"),
                      ([{"label": "x", "basis": "WEIRD", "value": 10}], "above zero"),
                      ([{"label": "x", "basis": "PERCENT", "value": 0}], "above zero"),
                      ([{"label": "x", "basis": "PERCENT", "value": 10, "holdback_percent": 150}], "holdback"),
                      ([{"label": "x", "basis": "FIXED", "value": 999999}], "more than the contract")):
        with pytest.raises(acc.AccountingError, match=text):
            cp.plan_schedule(ORG, project, proposal.id, bad, user=ben)
    with pytest.raises(acc.AccountingError, match="accepted proposal"):
        cp.plan_schedule(ORG, project, 99999, [], user=ben)


def test_migration_is_single_chain_and_creates_tables(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    url = f"sqlite:///{tmp_path/'m.db'}"
    cfg = Config("migrations/alembic.ini") if __import__("os").path.exists("migrations/alembic.ini") else Config()
    cfg.set_main_option("script_location", "migrations")
    cfg.set_main_option("sqlalchemy.url", url)
    from alembic.script import ScriptDirectory
    _s = ScriptDirectory.from_config(cfg)
    assert len(_s.get_heads()) == 1 and "m2e5f8b1c4d6" in {r.revision for r in _s.walk_revisions()}  # single head, M2 still in the chain
    # The tables really come from the migration, not from create_all: upgrade an empty file to the M2-A revision.
    from app import create_app
    from tests.test_supplier_po_cancel_delivered import _config
    db_path = tmp_path / "m2a.db"
    mcfg = _config(db_path)
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}"})
    with application.app_context():
        command.upgrade(mcfg, "j9b2c5e8f1a3")
        names = set(sa.inspect(db.engine).get_table_names())
        assert {"customer_payments", "payment_milestones"} <= names
        pay_cols = {c["name"] for c in sa.inspect(db.engine).get_columns("customer_payments")}
        assert {"invoice_id", "amount", "method", "reversed_at"} <= pay_cols
        db.session.remove()


def test_invoice_screen_payment_workflow(app, people, job):
    ben = people["ben"]
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    client = app.test_client()
    from tests.auth_fixtures import login_office_user
    login_office_user(client, email="ben.office@example.invalid", password="office-test-password")
    page = client.get(f"/accounting/invoices/{inv.id}")
    assert page.status_code == 200 and b"Mark as sent" in page.data and b"Record a payment" not in page.data
    assert client.post(f"/accounting/invoices/{inv.id}/payments", data={"amount": "5", "method": "CASH"}, follow_redirects=True).status_code == 200
    assert db.session.get(CustomerInvoice, inv.id).amount_paid == 0  # draft refuses
    client.post(f"/accounting/invoices/{inv.id}/sent")
    page = client.get(f"/accounting/invoices/{inv.id}")
    assert b"Record a payment" in page.data and b"No payments recorded yet" in page.data
    invalid = client.post(f"/accounting/invoices/{inv.id}/payments", data={
        "amount": "1,50", "reference": "<demo>", "method": "EFT", "received_on": "2025-12-20",
        "after_payment_id": "0", "paid_basis": "0.00", "confirm_duplicate": "1"})
    assert b"data-payment-error" in invalid.data and b'value="1,50"' in invalid.data
    assert b'value="&lt;demo&gt;"' in invalid.data and b'value="EFT" selected' in invalid.data
    assert b'value="2025-12-20"' in invalid.data and b'checked' not in invalid.data.split(b'name="confirm_duplicate"')[1].split(b'>')[0]
    assert CustomerPayment.query.count() == 0
    r = client.post(f"/accounting/invoices/{inv.id}/payments", follow_redirects=True,
                    data={"amount": "1000", "method": "CHEQUE", "reference": "1042", "received_on": "2026-12-20"})
    assert b"Payment recorded" in r.data and b"1042" in r.data and b"$2,988.23" in r.data
    bad = client.post(f"/accounting/invoices/{inv.id}/payments", follow_redirects=True, data={"amount": "1", "method": "CASH", "received_on": "20-12-2026"})
    assert b"year-month-day" in bad.data
    pay = CustomerPayment.query.one()
    client.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Bounced"}, follow_redirects=True)
    assert db.session.get(CustomerInvoice, inv.id).amount_paid == 0
    assert client.post("/accounting/payments/999/reverse", data={"reason": "x"}).status_code == 404


def test_schedule_screen_plan_and_invoice_steps(app, people, job):
    from tests.auth_fixtures import login_office_user
    client = app.test_client()
    login_office_user(client, email="ben.office@example.invalid", password="office-test-password")
    url = f"/accounting/projects/{job['project'].id}/schedule/{job['proposal'].id}"
    from lxml import html

    def version():
        return html.fromstring(client.get(url).data).xpath('//input[@name="schedule_version"]/@value')[0]

    empty = version()
    assert b"Plan the steps" in client.get(url).data
    assert b"Plan the payment schedule" in client.get(f"/accounting/projects/{job['project'].id}/invoices/new").data
    data = {"action": "plan", "schedule_version": empty, "label": ["Deposit", "Framing", "Final", "", "", ""], "basis": ["PERCENT"] * 6,
            "value": ["30", "50", "20", "", "", ""], "holdback_percent": ["0", "10", "10", "0", "0", "0"]}
    r = client.post(url, data=data, follow_redirects=True)
    assert b"Payment schedule saved" in r.data and b"Not billed yet" in r.data and b"$11,764.71" in r.data
    current = version()
    assert current != empty
    assert b"schedule has changed" in client.post(url, data=data, follow_redirects=True).data
    over = dict(data, schedule_version=current, value=["30", "50", "40", "", "", ""])
    rejected = client.post(url, data=over, follow_redirects=True)
    assert b"more than the contract" in rejected.data
    form = html.fromstring(rejected.data).xpath('//form[@data-schedule-form]')[0]
    for key in ("label", "value", "holdback_percent"):
        assert form.xpath(f'.//input[@name="{key}"]/@value') == over[key]
    assert version() == current
    assert b"Your changes have not been saved" not in client.get(url).data
    first = PaymentMilestone.query.order_by(PaymentMilestone.position).first()
    stale = {"action": "invoice", "milestone_id": str(first.id), "schedule_version": empty}
    assert b"schedule has changed" in client.post(url, data=stale, follow_redirects=True).data
    assert PaymentMilestone.query.filter_by(state="INVOICED").count() == 0
    r = client.post(url, data={"action": "invoice", "schedule_version": current, "milestone_id": str(first.id)}, follow_redirects=True)
    assert b"made for that step" in r.data and b"3,529.41" in r.data
    assert b"Open invoice" in client.get(url).data
    second = PaymentMilestone.query.order_by(PaymentMilestone.position).all()[2]
    assert b"in order" in client.post(url, data={"action": "invoice", "schedule_version": version(), "milestone_id": str(second.id)}, follow_redirects=True).data
    assert client.get(f"/accounting/projects/{job['project'].id}/schedule/99999").status_code == 404


def test_duplicate_submission_is_refused_unless_confirmed(app, people, job):
    ben = people["ben"]
    inv = _sent(acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30"))
    cp.record_payment(ORG, inv.id, user=ben, amount="500.00", method="CHEQUE", reference="chq 77")
    with pytest.raises(acc.AccountingError, match="just recorded"):  # a double-click or browser resubmit
        cp.record_payment(ORG, inv.id, user=ben, amount="500.00", method="CHEQUE", reference="chq 77")
    assert len(cp.payments_for(ORG, inv)) == 1 and inv.amount_paid == Decimal("500.00")
    cp.record_payment(ORG, inv.id, user=ben, amount="500.00", method="CHEQUE", reference="chq 77", confirm_duplicate=True)
    assert inv.amount_paid == Decimal("1000.00")
    # a different cheque number is a different payment and needs no confirmation
    cp.record_payment(ORG, inv.id, user=ben, amount="500.00", method="CHEQUE", reference="chq 78")
    assert inv.amount_paid == Decimal("1500.00")


def test_stale_second_writer_cannot_overpay_or_double_reverse(app, people, job):
    """Two writers act on the same invoice from stale views: the second must see the first's effect, not overpay."""
    ben = people["ben"]
    inv = _sent(acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30"))
    total = inv.balance_due
    cp.record_payment(ORG, inv.id, user=ben, amount=str(total), method="EFT")
    db.session.expire_all()  # the second writer starts from a view loaded before the first committed
    with pytest.raises(acc.AccountingError, match="more than the balance"):
        cp.record_payment(ORG, inv.id, user=ben, amount="10.00", method="CASH", reference="late")
    pay = cp.payments_for(ORG, inv)[0]
    cp.reverse_payment(ORG, pay.id, user=ben, reason="Returned by bank")
    db.session.expire_all()
    with pytest.raises(acc.AccountingError, match="already reversed"):
        cp.reverse_payment(ORG, pay.id, user=ben, reason="duplicate click")
    assert inv.amount_paid == Decimal("0.00")


def test_aging_buckets_exclude_holdback_draft_and_other_company(app, people, job):
    ben = people["ben"]
    inv = _sent(acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30"))
    draft = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="PROGRESS", percent="10")
    inv.due_date = local_today() - timedelta(days=45)
    db.session.commit()
    cp.record_payment(ORG, inv.id, user=ben, amount="1000.00", method="EFT")
    out = cp.aging(ORG)
    assert [r["invoice"].id for r in out["rows"]] == [inv.id] and draft.id not in [r["invoice"].id for r in out["rows"]]
    assert out["buckets"]["D31_60"] == inv.balance_due == out["total"]
    assert sum(out["buckets"].values()) == out["total"]
    assert cp.aging("ORG-OTHER")["total"] == Decimal("0.00")
    inv.due_date = local_today() + timedelta(days=5)
    db.session.commit()
    assert cp.aging(ORG)["buckets"]["CURRENT"] == inv.balance_due


def test_void_releases_schedule_amount_and_keeps_invoice_history(app, people, job):
    ben, project, proposal = people["ben"], job["project"], job["proposal"]
    steps = [{"label": "Full", "basis": "PERCENT", "value": 100}]
    first, = cp.plan_schedule(ORG, project, proposal.id, steps, user=ben)
    old = cp.invoice_milestone(ORG, project, first.id, user=ben)
    acc.void_invoice(ORG, old, user=ben, reason="Wrong terms")
    assert first.state == "CANCELLED" and first.invoice_id == old.id
    first.state = "INVOICED"  # historical void without cancellation
    db.session.commit()
    new, = cp.plan_schedule(ORG, project, proposal.id, steps, user=ben)
    assert first.state == "CANCELLED" and new.position > first.position
    replacement = cp.invoice_milestone(ORG, project, new.id, user=ben)
    assert replacement.kind == "DEPOSIT" and replacement.subtotal == old.subtotal
    assert old.status == "VOID" and first.invoice_id == old.id
