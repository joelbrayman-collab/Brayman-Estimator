"""Synthetic invoice imports must not change local payment history."""
import io
from decimal import Decimal

import pytest

from app import db
from app.services import accounting as acc, customer_payments as cp
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth


@pytest.fixture
def invoice(app, job, people):
    invoice = acc.create_invoice(ORG, job["project"], user=people["ben"],
                                 proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    invoice.status = "EXPORTED"
    db.session.commit()
    return invoice


def _report(inv, balance, *, total=None, copies=1):
    row = f"{inv.number},{total or inv.total},{balance}\n"
    return ("Num,Amount,Open balance\n" + row * copies).encode()


def _import(inv, user, balance, **kwargs):
    return acc.reconcile(ORG, filename="invoice.csv", content=_report(inv, balance, **kwargs), user=user)


def test_conflicting_report_preserves_ledger_and_reversal(app, invoice, people):
    ben = people["ben"]
    row = cp.record_payment(ORG, invoice.id, user=ben, amount="1000", method="CHEQUE")
    for _ in range(2):
        result = _import(invoice, ben, "0")
        assert result["payment_conflicts"] == [
            dict(number=invoice.number, local="1000.00", quickbooks=str(invoice.total), invoice_paid="1000.00")
        ]
        assert result["matched"] == result["paid"] == []
        db.session.expire_all()
        assert invoice.amount_paid == Decimal("1000")
        assert invoice.status == "PARTLY_PAID"
        assert len(cp.payments_for(ORG, invoice)) == 1
    assert _import(invoice, ben, invoice.balance_due)["partly_paid"] == [invoice.number]
    cp.reverse_payment(ORG, row.id, user=ben, reason="Synthetic correction")
    assert _import(invoice, ben, "0")["payment_conflicts"]
    assert invoice.amount_paid == 0 and invoice.status == "SENT"
    assert len(cp.payments_for(ORG, invoice)) == 1


def test_quickbooks_only_payment_survives_local_edit_attempt(invoice, people):
    ben = people["ben"]
    assert _import(invoice, ben, invoice.total - 100)["partly_paid"] == [invoice.number]
    with pytest.raises(acc.AccountingError, match="Reconcile"):
        cp.record_payment(ORG, invoice.id, user=ben, amount="35", method="CHEQUE")
    assert invoice.amount_paid == 100 and cp.payments_for(ORG, invoice) == []
    assert _import(invoice, ben, invoice.total)["matched"] == [invoice.number]
    assert invoice.status == "SENT" and invoice.amount_paid == 0


def test_ambiguous_reports_do_not_post(invoice, people):
    ben = people["ben"]
    assert _import(invoice, ben, "0", copies=2)["duplicates"]
    assert _import(invoice, ben, "0", total="9999")["differs"]
    for invalid in ("-1", "NaN", "100000", "bad"):
        assert _import(invoice, ben, invalid)["invalid_balances"] == [invoice.number]
    assert invoice.amount_paid == 0 and invoice.status == "EXPORTED"
    assert invoice.payment_checked_at is None


def test_office_can_see_conflict(app, invoice, people):
    cp.record_payment(ORG, invoice.id, user=people["ben"], amount="1000", method="CHEQUE")
    client = app.test_client()
    login_office_user(client, email="ben.office@example.invalid", password="office-test-password")
    response = client.post("/accounting/reconcile",
                           data={"report": (io.BytesIO(_report(invoice, "0")), "invoices.csv")})
    assert b"data-payment-conflicts" in response.data
    assert b"Local payments $1000.00" in response.data
    assert b"QuickBooks paid $3988.23" in response.data
