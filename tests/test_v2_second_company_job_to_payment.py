"""V2 section 6: a second company's whole job, customer to reconciled payment, stays inside that company.
Synthetic data only. customer -> contact -> estimate -> accepted proposal -> deposit invoice -> bill-to contact -> sent ->
two payments -> QuickBooks Invoice List reconciles it PAID -> the first company sees none of it."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from flask import g

from app import db
from app.models import Client, Project
from app.models.accounting import AccountingEvent, CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.models.user import UserMembership
from app.services import accounting as acc
from app.services import company_provisioning as cp
from app.services import create_estimate
from app.services import customer_payments as pay
from app.services import trade_profiles
from app.services.company_admin import add_contact
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
from app.services.instance_authority import set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
from tests.auth_fixtures import ensure_office_user
from tests.proposal_issue_support import make_issuable
from tests.test_accounting_quickbooks import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _company_b(app):
    owner = ensure_office_user()
    set_instance_owner(ORG, UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one().id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Cedar Roofing Ltd (synthetic)", display_name="Cedar Roofing",
                               admin_name="Cy Admin", admin_email="cy@example.invalid", trade_key=key)
    from app.models.organization import Organization
    org = Organization.query.filter(Organization.id != ORG).one().id
    return owner, org, out["admin"]


def test_second_company_job_runs_through_a_reconciled_payment_inside_its_own_company(app):
    ben, org, admin = _company_b(app)
    customer = Client(organization_id=org, name="Marsh Family (synthetic)", email="marsh@example.invalid")
    db.session.add(customer); db.session.flush()
    project = Project(organization_id=org, client_id=customer.id, name="Marsh Roof (synthetic)", status="Active",
                      address="1 Test Lane, Ottawa ON")
    db.session.add(project); db.session.commit()
    billing = add_contact(org, customer.id, name="Bill Payer", role_title="Billing", email="bill@example.invalid")
    db.session.commit()

    estimate = create_estimate(project_id=project.id, estimate_number="EST-B-0001", title="Roof", organization_id=org)
    version = estimate.current_version
    add_manual_line(create_section(version, name="Roof"), line_type="Custom", description="Shingles", quantity=1,
                    unit="ls", unit_cost=10000, markup_percent=0)
    update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
    make_issuable(version)
    template = create_proposal_template(organization_id=org, name="B Template", company_name="Cedar Roofing",
                                        is_default=True, is_active=True)
    proposal = create_proposal(estimate=estimate, version=version, template=template, title="Roof proposal",
                               status="Draft", valid_until=date(2099, 12, 31), organization_id=org)
    update_proposal_status(proposal, "Accepted")

    # Invoice: numbered inside company B, billed to the chosen contact, then locked when sent.
    inv = acc.create_invoice(org, project, user=admin, proposal_id=proposal.id, kind="DEPOSIT", percent="30")
    assert inv.organization_id == org and inv.total == Decimal("3988.23")
    pay.set_bill_to(org, inv, user=admin, contact_id=billing.id)
    pay.mark_sent(org, inv, user=admin)
    with pytest.raises(acc.AccountingError, match="has been sent"):
        pay.set_bill_to(org, inv, user=admin, contact_id=billing.id)

    # Two payments, the second clears the balance; one more is refused.
    pay.record_payment(org, inv.id, user=admin, amount="1,000.00", method="CHEQUE", reference="chq 1")
    assert inv.status == "PARTLY_PAID" and inv.balance_due == Decimal("2988.23")
    pay.record_payment(org, inv.id, user=admin, amount="2988.23", method="E_TRANSFER")
    assert inv.status == "PAID" and inv.balance_due == Decimal("0.00") and inv.amount_paid == Decimal("3988.23")
    with pytest.raises(acc.AccountingError, match="more than the balance"):
        pay.record_payment(org, inv.id, user=admin, amount="0.01", method="CASH")

    # Reconcile with QuickBooks' Invoice List: ledger, invoice and QuickBooks agree.
    acc.export(org, "customers", user=admin)
    acc.export(org, "invoices", user=admin)
    report = ("Invoice List\nCedar test company\n\nDate,Transaction type,Num,Customer,Due date,Amount,Open balance\n"
              f"21/12/2026,Invoice,{inv.number},Marsh Family (synthetic),20/01/2027,\"3,988.23\",0.00\n").encode()
    result = acc.reconcile(org, filename="InvoiceList.csv", content=report, user=admin)
    assert result["matched"] == [inv.number] and result["paid"] == [inv.number] and result["payment_conflicts"] == []
    assert sum(p.amount for p in pay.payments_for(org, inv, include_reversed=False)) == inv.amount_paid
    assert inv.payment_checked_at is not None

    # A QuickBooks balance that disagrees with the ledger is flagged, never applied.
    stale = report.replace(b",0.00\n", b",500.00\n")
    assert acc.reconcile(org, filename="stale.csv", content=stale, user=admin)["payment_conflicts"][0]["number"] == inv.number
    assert inv.status == "PAID" and inv.amount_paid == Decimal("3988.23")

    # The first company sees none of it.
    assert CustomerInvoice.query.filter_by(organization_id=ORG).count() == 0
    assert CustomerPayment.query.filter_by(organization_id=ORG).count() == 0
    assert AccountingEvent.query.filter_by(organization_id=ORG).count() == 0
    other = acc.reconcile(ORG, filename="InvoiceList.csv", content=report, user=ben)
    assert other["matched"] == [] and other["unknown_in_calibraytai"][0]["number"] == inv.number
    with pytest.raises(acc.AccountingError):
        pay.record_payment(ORG, inv.id, user=ben, amount="1.00", method="CASH")
    assert inv.amount_paid == Decimal("3988.23")
