"""V2 Scenario C/E/F (automated, synthetic): a newly provisioned company bills a construction job on the real screens: deposit,
approved change order, progress and a final that is exactly what is left, payments with a wrong one reversed and entered again,
retry safety, and the money reconciles to the contract and change order to the cent. Field staff cannot touch any of it and
another company cannot see or move it."""
from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client, Project
from app.models.accounting import CustomerInvoice
from app.models.customer_payment import CustomerPayment
from app.models.user import UserMembership
from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status
from app.services import accounting as svc
from app.services import company_provisioning as cp
from app.services import create_estimate, trade_profiles
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
from app.services.instance_authority import set_instance_owner
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
from tests.auth_fixtures import ensure_office_user
from tests.proposal_issue_support import make_issuable
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh

pytestmark = pytest.mark.no_office_auth


def _post(c, url, **data):
    _fresh()
    from tests.service_forms import with_co_state

    return c.post(url, data=with_co_state(url, data), follow_redirects=False)


@pytest.fixture
def co(app):
    owner = ensure_office_user()
    m = UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one()
    set_instance_owner(ORG, m.id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Ridge Builders Ltd (synthetic)", display_name="Ridge Builders",
                               admin_name="Rae Admin", admin_email="rae@example.invalid", trade_key=key)
    db.session.commit()
    org = out["organization"].id
    admin = _client_for(app, out["admin"])
    office = _client_for(app, _add(admin, "Ola Office (synthetic)", "ola@example.invalid", False))
    field = _client_for(app, _add(admin, "Finn Field (synthetic)", "finn@example.invalid", True))
    customer = Client(name="Hill Family (synthetic)", email="hill@example.invalid", organization_id=org)
    db.session.add(customer)
    db.session.flush()
    project = Project(name="Hill Addition (synthetic)", client_id=customer.id, organization_id=org, status="Active",
                      address="2 Test Lane, Ottawa ON")
    db.session.add(project)
    db.session.commit()
    estimate = create_estimate(project_id=project.id, estimate_number="EST-RB-0001", title="Addition", organization_id=org)
    version = estimate.current_version
    section = create_section(version, name="Addition")
    add_manual_line(section, line_type="Custom", description="Framing", quantity=1, unit="ls", unit_cost=10000, markup_percent=0)
    update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
    make_issuable(version)
    template = create_proposal_template(organization_id=org, name="RB Template", company_name="x", is_default=True, is_active=True)
    proposal = create_proposal(estimate=estimate, version=version, template=template, title="Addition proposal",
                               status="Draft", valid_until=date(2026, 12, 31), organization_id=org)
    update_proposal_status(proposal, "Accepted")
    chg = create_change_order(project=project, title="Add window", markup_percent=10, tax_percent=13, organization_id=org)
    add_change_order_item(chg, description="Window", quantity=1, unit="ls", unit_price="1000.00", organization_id=org)
    update_change_order_status(chg, "Approved", organization_id=org)
    return {"org": org, "admin": admin, "office": office, "field": field, "project": project, "proposal": proposal, "co": chg}


def _invoices(co):
    return CustomerInvoice.query.filter_by(organization_id=co["org"]).order_by(CustomerInvoice.id).all()


def _make(co, **data):
    r = _post(co["office"], f"/accounting/projects/{co['project'].id}/invoices/new", **data)
    assert r.status_code in (200, 302), r.status_code  # a refusal shows the form again with the reason
    db.session.expire_all()


def test_a_construction_job_bills_to_the_cent_and_money_reconciles(app, co):
    o, pid, prop = co["office"], co["project"].id, co["proposal"].id
    contract = D(co["proposal"].total) - D(co["proposal"].tax_amount)
    assert contract == D("11764.71")
    _make(co, proposal_id=prop, kind="DEPOSIT", percent="30")
    _make(co, proposal_id=prop, kind="DEPOSIT", percent="30")  # the same form sent twice: one invoice
    assert len(_invoices(co)) == 1
    _make(co, change_order_id=co["co"].id)
    _make(co, change_order_id=co["co"].id)  # already invoiced: refused
    _make(co, proposal_id=prop, kind="PROGRESS", amount="9000")  # more than is left: refused
    _make(co, proposal_id=prop, kind="PROGRESS", percent="40")
    _make(co, proposal_id=prop, kind="FINAL")
    inv = _invoices(co)
    assert [i.kind for i in inv] == ["DEPOSIT", "CHANGE_ORDER", "PROGRESS", "FINAL"]
    proposal_part = [i for i in inv if i.kind != "CHANGE_ORDER"]
    assert sum((D(i.subtotal) for i in proposal_part), D("0")) == contract
    assert sum((D(i.tax_amount) for i in proposal_part), D("0")) == D(co["proposal"].tax_amount)  # HST also ties to the cent
    chg = next(i for i in inv if i.kind == "CHANGE_ORDER")
    assert D(chg.total) == D(co["co"].total)
    # sent, paid in part, a wrong amount reversed and entered again; duplicates and overpayment change nothing
    dep = inv[0]
    assert _post(o, f"/accounting/invoices/{dep.id}/sent").status_code == 302
    d = {"amount": "1000", "method": "CHEQUE", "reference": "5001", "received_on": str(local_today())}
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", **d).status_code == 302
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", **d).status_code == 302  # twin: stopped
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", **dict(d, amount="999999", reference="5002")).status_code == 302
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", **dict(d, received_on="2099-01-01", reference="5003")).status_code == 302
    db.session.expire_all()
    pays = CustomerPayment.query.filter_by(invoice_id=dep.id).all()
    assert len(pays) == 1 and pays[0].amount == D("1000.00")
    assert _post(o, f"/accounting/payments/{pays[0].id}/reverse", reason="Cheque was for 900").status_code == 302
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", **dict(d, amount="900", reference="5001")).status_code == 302
    db.session.expire_all()
    dep = db.session.get(CustomerInvoice, dep.id)
    live = sum((p.amount for p in CustomerPayment.query.filter_by(invoice_id=dep.id) if not p.is_reversed), D("0"))
    assert live == D("900.00") == D(dep.amount_paid) and dep.balance_due == D(dep.total) - D("900.00")
    assert CustomerPayment.query.filter_by(invoice_id=dep.id).count() == 2  # the reversed one stays in history
    # contract and change order, billed in total, tie to what the customer owes
    billed = sum((D(i.total) for i in _invoices(co)), D("0"))
    assert billed == D(co["proposal"].total) + D(co["co"].total)
    assert not CustomerInvoice.query.filter_by(organization_id=ORG).count()  # the default company has none of it


def test_a_voided_invoice_frees_its_share_but_one_with_money_on_it_cannot_be_voided(app, co):
    o, prop = co["office"], co["proposal"].id
    _make(co, proposal_id=prop, kind="DEPOSIT", percent="30")
    dep = _invoices(co)[0]
    assert _post(o, f"/accounting/invoices/{dep.id}/sent").status_code == 302
    assert _post(o, f"/accounting/invoices/{dep.id}/payments", amount="500", method="CASH", received_on=str(local_today())).status_code == 302
    db.session.expire_all()
    _post(o, f"/accounting/invoices/{dep.id}/void", reason="Wrong customer")
    db.session.expire_all()
    assert db.session.get(CustomerInvoice, dep.id).status != "VOID"  # live money on it: reverse the payment first
    pay = CustomerPayment.query.filter_by(invoice_id=dep.id).one()
    _post(o, f"/accounting/payments/{pay.id}/reverse", reason="Wrong customer")
    _post(o, f"/accounting/invoices/{dep.id}/void", reason="Wrong customer")
    db.session.expire_all()
    assert db.session.get(CustomerInvoice, dep.id).status == "VOID"
    _make(co, proposal_id=prop, kind="DEPOSIT", percent="30")  # its share is free again
    assert len([i for i in _invoices(co) if i.status != "VOID"]) == 1


def test_field_staff_and_another_company_cannot_touch_the_money(app, co):
    prop = co["proposal"].id
    _make(co, proposal_id=prop, kind="DEPOSIT", percent="30")
    dep = _invoices(co)[0]
    _post(co["office"], f"/accounting/invoices/{dep.id}/sent")
    _post(co["office"], f"/accounting/invoices/{dep.id}/payments", amount="100", method="CASH", received_on=str(local_today()))
    db.session.expire_all()
    pay = CustomerPayment.query.filter_by(invoice_id=dep.id).one()
    n_inv, n_pay = len(_invoices(co)), CustomerPayment.query.count()
    f = co["field"]
    for url, data in ((f"/accounting/projects/{co['project'].id}/invoices/new", {"proposal_id": prop, "kind": "PROGRESS", "percent": "10"}),
                      (f"/accounting/invoices/{dep.id}/payments", {"amount": "5", "method": "CASH"}),
                      (f"/accounting/payments/{pay.id}/reverse", {"reason": "x"}),
                      (f"/accounting/invoices/{dep.id}/void", {"reason": "x"})):
        r = _post(f, url, **data)
        assert r.status_code in (302, 403, 404), (url, r.status_code)
    # the default company's office (a different company) gets nothing either
    from tests.auth_fixtures import login_office_user
    other = app.test_client()
    _fresh(); assert login_office_user(other).status_code == 302
    for url, data in ((f"/accounting/invoices/{dep.id}", None), (f"/accounting/invoices/{dep.id}/payments", {"amount": "5", "method": "CASH"}),
                      (f"/accounting/payments/{pay.id}/reverse", {"reason": "x"}), (f"/accounting/invoices/{dep.id}/void", {"reason": "x"})):
        _fresh(); r = other.get(url) if data is None else other.post(url, data=data)
        assert r.status_code == 404, (url, r.status_code, r.headers.get('Location'))
    _fresh(); other.post(f"/accounting/projects/{co['project'].id}/invoices/new", data={"proposal_id": prop, "kind": "PROGRESS", "percent": "10"})
    db.session.expire_all()
    assert (len(_invoices(co)), CustomerPayment.query.count()) == (n_inv, n_pay)
    assert db.session.get(CustomerInvoice, dep.id).status != "VOID" and not CustomerPayment.query.get(pay.id).is_reversed


def test_closeout_without_work_packages_is_refused_in_plain_words_and_stays_in_its_company(app, co):
    from app.models.closeout import ProjectCloseoutRecord
    from app.services import package_controls as PC
    pid, a = co["project"].id, co["admin"]
    _fresh(); page = a.get(f"/projects/{pid}/package-controls")
    assert page.status_code == 200
    _fresh(); r = a.post(f"/projects/{pid}/package-controls", data={"note": "Done"}, follow_redirects=True)
    assert r.status_code == 200 and b"Traceback" not in r.data and b"Internal Server Error" not in r.data
    db.session.expire_all()
    first = ProjectCloseoutRecord.query.filter_by(project_id=pid).count()
    _fresh(); a.post(f"/projects/{pid}/package-controls", data={"note": "Done"}, follow_redirects=True)  # the same press again
    db.session.expire_all()
    assert first == 0 == ProjectCloseoutRecord.query.filter_by(project_id=pid).count()  # nothing to close out yet: nothing recorded
    assert {x.organization_id for x in ProjectCloseoutRecord.query.all()} <= {co["org"]}
    assert PC.calibration_proposals(ORG) == []  # the default company sees none of this company's factors
    _fresh(); assert co["field"].get(f"/projects/{pid}/package-controls").status_code in (302, 403, 404)
    from tests.auth_fixtures import login_office_user
    other = app.test_client(); _fresh(); login_office_user(other); _fresh()
    assert other.get(f"/projects/{pid}/package-controls").status_code == 404
    _fresh(); other.post(f"/projects/{pid}/package-controls", data={"note": "x"})
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == first
