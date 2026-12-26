"""V2-082: deposit, progress and final invoices add up to the proposal to the cent, including after a reversal and
replacement; issued invoices are never rewritten. Synthetic data only."""
from __future__ import annotations

from decimal import Decimal as D, ROUND_HALF_UP

import pytest

from app import db
from app.services import accounting as acc
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth
CENT = D("0.01")


def _contract(job, pre_tax="102269.31", rate="13"):
    """Set the synthetic proposal to a price where independent rounding of 30/40/remainder drifts by a cent."""
    p = job["proposal"]
    tax = (D(pre_tax) * D(rate) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    p.total, p.tax_amount, p.tax_percent = D(pre_tax) + tax, tax, D(rate)
    db.session.commit()
    return p, D(pre_tax), tax


def _sum(invoices):
    return sum((i.subtotal for i in invoices), D(0)), sum((i.tax_amount for i in invoices), D(0)), sum((i.total for i in invoices), D(0))


def test_30_40_remainder_add_up_to_the_proposal(app, people, job):
    ben, project = people["ben"], job["project"]
    p, pre, tax = _contract(job)
    inv = [acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="DEPOSIT", percent="30"),
           acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", percent="40"),
           acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="FINAL")]
    assert _sum(inv) == (pre, tax, pre + tax)
    assert tax == D("13295.01") and sum(i.tax_amount for i in inv) == D("13295.01")  # not 13295.00


def test_30_50_and_remainder_add_up(app, people, job):
    ben, project = people["ben"], job["project"]
    p, pre, tax = _contract(job)
    inv = [acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="DEPOSIT", percent="30"),
           acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", percent="50"),
           acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="FINAL")]
    assert _sum(inv) == (pre, tax, pre + tax)


def test_reversal_and_replacement_still_add_up_and_issued_records_stay_put(app, people, job):
    ben, project = people["ben"], job["project"]
    p, pre, tax = _contract(job)
    dep = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="DEPOSIT", percent="30")
    prog = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", percent="40")
    first = (prog.number, prog.subtotal, prog.tax_amount, prog.total)
    acc.void_invoice(ORG, prog, user=ben, reason="Wrong percent")
    assert (prog.number, prog.subtotal, prog.tax_amount, prog.total) == first  # the voided record is kept as issued
    prog2 = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", percent="50")
    final = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="FINAL")
    live = [dep, prog2, final]
    assert _sum(live) == (pre, tax, pre + tax)
    assert dep.tax_amount == (dep.subtotal * D("0.13")).quantize(CENT, rounding=ROUND_HALF_UP)  # earlier ones unchanged
    with pytest.raises(acc.AccountingError, match="more than is left"):
        acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", percent="1")


def test_an_amount_that_completes_the_contract_takes_the_remaining_tax(app, people, job):
    ben, project = people["ben"], job["project"]
    p, pre, tax = _contract(job)
    first = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="DEPOSIT", amount="12,345.67")
    rest = acc.create_invoice(ORG, project, user=ben, proposal_id=p.id, kind="PROGRESS", amount=str(pre - first.subtotal))
    assert _sum([first, rest]) == (pre, tax, pre + tax)
