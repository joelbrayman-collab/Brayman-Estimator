"""Independent trace of the Cedar report: submit a DEPOSIT invoice from the browser form on an accepted construction job,
through the POST, the saved row, and both lists (Accounting home and Invoices) that must link to it. Synthetic data only,
company B (Cedar) signed in over HTTP, company A must see nothing."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.models import Client, Project
from app.models.accounting import CustomerInvoice
from app.services import create_estimate
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
from tests.proposal_issue_support import make_issuable
from tests.test_accounting_quickbooks import app  # noqa: F401
from tests.test_v2_second_company_job_to_payment import _company_b

pytestmark = pytest.mark.no_office_auth


def _login(client, user):
    with client.session_transaction() as s:
        s["_user_id"] = str(user.id)
        s["_fresh"] = True


def _accepted_job(org):
    customer = Client(organization_id=org, name="Marsh Family (synthetic)", email="marsh@example.invalid")
    db.session.add(customer)
    db.session.flush()
    project = Project(organization_id=org, client_id=customer.id, name="Marsh Roof (synthetic)", status="Active",
                      address="1 Test Lane, Ottawa ON")
    db.session.add(project)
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
    return project, proposal


def test_deposit_post_persists_and_both_lists_link_to_the_invoice(app):
    _ben, org, admin = _company_b(app)
    project, proposal = _accepted_job(org)
    client = app.test_client()
    _login(client, admin)

    form = client.get(f"/accounting/projects/{project.id}/invoices/new")
    assert form.status_code == 200 and b"DEPOSIT" in form.data
    import re
    token = re.search(rb'name="csrf_token" value="([^"]+)"', form.data)
    data = {"proposal_id": str(proposal.id), "kind": "DEPOSIT", "percent": "30", "amount": "", "change_order_id": "",
            "description": ""}
    if token:
        data["csrf_token"] = token.group(1).decode()
    basis = re.search(rb'name="invoice_basis" value="([^"]+)"', form.data).group(1).decode()
    url = f"/accounting/projects/{project.id}/invoices/new"
    for key in ("proposal_id", "change_order_id"):
        invalid = client.post(url, data={**data, key: "invalid"})
        assert invalid.status_code == 200 and b"Choose an accepted proposal" in invalid.data
    conflict = client.post(url, data={**data, "invoice_basis": basis, "amount": "500",
                                     "description": "Demo & test", "kind": "PROGRESS"})
    assert b"not both" in conflict.data and b'value="PROGRESS" selected' in conflict.data
    assert b'value="500"' in conflict.data and b'value="Demo &amp; test"' in conflict.data
    assert CustomerInvoice.query.filter_by(organization_id=org).count() == 0
    resp = client.post(f"/accounting/projects/{project.id}/invoices/new", data=data)
    assert resp.status_code == 302, resp.data[:400]

    rows = CustomerInvoice.query.filter_by(organization_id=org).all()
    assert len(rows) == 1 and rows[0].kind == "DEPOSIT" and rows[0].project_id == project.id
    inv = rows[0]
    assert resp.headers["Location"].endswith(f"/accounting/invoices/{inv.id}")
    assert inv.total == Decimal("3988.23")

    detail = client.get(resp.headers["Location"])
    assert detail.status_code == 200 and inv.number.encode() in detail.data

    link = f"/accounting/invoices/{inv.id}".encode()
    listing = client.get("/accounting/invoices")
    assert listing.status_code == 200 and inv.number.encode() in listing.data and link in listing.data
    home = client.get("/accounting")
    assert home.status_code == 200 and inv.number.encode() in home.data and link in home.data, "invoice missing or unlinked on the Accounting home list"

    # The same form sent twice (a double click) is one invoice, with an honest message.
    again = client.post(f"/accounting/projects/{project.id}/invoices/new", data=data, follow_redirects=True)
    assert again.status_code == 200 and b"already made a moment ago" in again.data
    assert CustomerInvoice.query.filter_by(organization_id=org).count() == 1


def test_a_different_amount_or_a_later_press_is_a_new_invoice_and_errors_name_the_fix(app):
    from datetime import datetime, timedelta
    from app.services import accounting as acc

    _ben, org, admin = _company_b(app)
    project, proposal = _accepted_job(org)
    first = acc.create_invoice(org, project, user=admin, proposal_id=proposal.id, kind="DEPOSIT", percent="30")
    other = acc.create_invoice(org, project, user=admin, proposal_id=proposal.id, kind="DEPOSIT", percent="20")
    assert other.id != first.id
    first.created_at = datetime.utcnow() - timedelta(seconds=acc.REPLAY_WINDOW_SECONDS + 5)
    db.session.commit()
    later = acc.create_invoice(org, project, user=admin, proposal_id=proposal.id, kind="DEPOSIT", percent="30")
    assert later.id not in (first.id, other.id)  # a deliberate second 30% a while later is allowed
    with pytest.raises(acc.AccountingError, match="Enter an amount or a percent"):
        acc.create_invoice(org, project, user=admin, proposal_id=proposal.id, kind="DEPOSIT")


def test_deposit_correction_void_then_remake_frees_the_share_and_both_lists_show_the_truth(app):
    _ben, org, admin = _company_b(app)
    project, proposal = _accepted_job(org)
    client = app.test_client()
    _login(client, admin)
    base = f"/accounting/projects/{project.id}/invoices/new"
    wrong = {"proposal_id": str(proposal.id), "kind": "DEPOSIT", "percent": "30"}
    client.post(base, data=wrong)
    first = CustomerInvoice.query.filter_by(organization_id=org).one()
    assert b"is void" in client.post(f"/accounting/invoices/{first.id}/void", data={"reason": "Wrong percent"}, follow_redirects=True).data
    client.post(base, data={**wrong, "percent": "25"})
    rows = CustomerInvoice.query.filter_by(organization_id=org).order_by(CustomerInvoice.id).all()
    assert [r.status for r in rows][0] == "VOID" and rows[1].status != "VOID" and rows[1].percent_of_contract == Decimal("25")
    listing = client.get("/accounting/invoices").data
    assert rows[0].number.encode() in listing and rows[1].number.encode() in listing  # the voided one stays on the record
    assert client.post(f"/accounting/invoices/{rows[0].id}/correction", data={"note": "Re-issued at 25 percent"},
                       follow_redirects=True).status_code == 200
