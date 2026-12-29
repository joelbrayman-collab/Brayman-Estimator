"""V2-006 close and reopen leave the money exactly as it was; a payment taken or reversed around them posts once."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

from app import db
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.services import accounting as acc
from app.services import customer_payments as cp
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.project_operating_lifecycle import close_project, reopen_project
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401  (fixtures)

pytestmark = pytest.mark.no_office_auth


def _money(inv_id):
    db.session.expire_all()
    inv = db.session.get(CustomerInvoice, inv_id)
    return (inv.total, inv.amount_paid, inv.balance_due, inv.status,
            CustomerPayment.query.filter_by(invoice_id=inv_id).count())


def test_close_and_reopen_do_not_move_billing_or_the_outstanding_balance(app, people, job):
    ben, project = people["ben"], job["project"]
    inv = acc.create_invoice(ORG, project, user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    db.session.commit()
    iid = inv.id
    first = cp.record_payment(ORG, iid, user=ben, amount="1,000.00", method="CHEQUE", reference="chq 1")
    before = _money(iid)
    assert before[1] == D("1000.00") and before[2] == before[0] - D("1000.00") and before[3] == "PARTLY_PAID"

    close_project(project, ben, confirm_open_punch=True)
    assert _money(iid) == before  # closing posts nothing and changes no balance
    # Money is still collected on a closed job: a payment posts once, and a bad amount posts nothing.
    for bad in ["0", "-5", "1_0", "1e3", "\u0661\u0660", "999999999999999999999"]:
        with pytest.raises(acc.AccountingError):
            cp.record_payment(ORG, iid, user=ben, amount=bad, method="CASH")
    assert _money(iid) == before
    cp.record_payment(ORG, iid, user=ben, amount="500.00", method="CASH")
    mid = _money(iid)
    assert mid[1] == D("1500.00") and mid[2] == before[0] - D("1500.00") and mid[4] == 2

    reopen_project(project, ben)
    assert _money(iid) == mid  # reopening posts nothing either
    # A reversal after reopen adjusts once; a second reversal of the same payment is refused.
    cp.reverse_payment(ORG, first.id, user=ben, reason="Cheque bounced")
    with pytest.raises(acc.AccountingError, match="already reversed"):
        cp.reverse_payment(ORG, first.id, user=ben, reason="again")
    after = _money(iid)
    assert after[1] == D("500.00") and after[2] == before[0] - D("500.00") and after[3] == "PARTLY_PAID"
    # Close and reopen once more: still the same figures.
    close_project(project, ben, confirm_open_punch=True)
    reopen_project(project, ben)
    assert _money(iid) == after
