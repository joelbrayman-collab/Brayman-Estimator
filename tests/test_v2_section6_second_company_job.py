"""V2 section 6: ONE invited, two-role second company runs a whole job through the real screens and services.
Synthetic data only; mail is captured by the fake delivery, nothing leaves the test.
invited owner + invited Field person -> customer, contact, site -> project -> estimate -> sign-off -> proposal link ->
customer accepts through the public CaliSIGN link -> approved change order -> schedule -> posted time and receipts ->
deposit / progress / final invoices -> source-based margin -> company A sees none of it."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from flask import g

from app import db
from app.models import Client, Project
from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION, TransactionalMessage
from app.models.user import UserMembership
from app.services import company_provisioning as cp
from app.services import proposal_acceptance as PA
from app.services import trade_profiles
from app.services.company_admin import add_contact, add_location
from app.services.estimates import create_estimate
from app.services.instance_authority import set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.password_reset import complete_password_reset, issue_link_without_email
from app.services.proposals import create_proposal_template
from tests.auth_fixtures import ensure_office_user
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401

pytestmark = pytest.mark.no_office_auth
PW = "A-long-synthetic-pass-2026!"
OWNER = ("cy@example.invalid", "Cy Admin")


def _fresh():
    g.pop("_login_user", None)


@pytest.fixture
def company(app):
    host = ensure_office_user()
    set_instance_owner(ORG, UserMembership.query.filter_by(user_id=host.id, organization_id=ORG).one().id, host)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(host, legal_name="Cedar Roofing Ltd (synthetic)", display_name="Cedar Roofing",
                               admin_name=OWNER[1], admin_email=OWNER[0], trade_key=key)
    path, _ = issue_link_without_email(out["admin"])
    complete_password_reset(path.split("#", 1)[1], PW, confirm_password=PW)
    from app.models.organization import Organization
    org = Organization.query.filter(Organization.id != ORG).one().id
    _fresh(); c = app.test_client()
    c.post("/login", data={"email": OWNER[0], "password": PW}); _fresh()
    return {"org": org, "owner": out["admin"], "office": c, "host": host}


def _accepted_job(app, company):
    org, office = company["org"], company["office"]
    customer = Client(organization_id=org, name="Marsh Family (synthetic)", email="marsh@example.invalid")
    db.session.add(customer); db.session.flush()
    contact = add_contact(org, customer.id, name="Pat Owner", role_title="Owner", email="pat@example.invalid")
    site = add_location(org, customer.id, label="Lake house", street_address="1 Test Lane", city="Ottawa",
                        province_state="ON", is_service=True)
    db.session.commit()
    _fresh()
    page = office.get(f"/projects/new?client_id={customer.id}&site_id={site.id}").get_data(as_text=True)
    assert "1 Test Lane" in page

    project = Project(organization_id=org, client_id=customer.id, name="Marsh Roof (synthetic)", status="Lead",
                      address="1 Test Lane, Ottawa ON")
    db.session.add(project); db.session.flush()
    estimate = create_estimate(project_id=project.id, estimate_number="EST-S6-1", title="Roof", organization_id=org)
    version = estimate.current_version
    from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
    from tests.proposal_issue_support import make_issuable
    add_manual_line(create_section(version, name="Roof"), line_type="Custom", description="Shingles", quantity=1,
                    unit="ls", unit_cost=10000, markup_percent=0)
    update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
    make_issuable(version)
    db.session.commit()
    create_proposal_template(organization_id=org, name="S6 Template", is_active=True, is_default=True,
                             default_intro_text="Intro", default_payment_terms="As stated on this proposal")
    _fresh()
    r = office.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", follow_redirects=True)
    assert "Estimate signed off and locked" in r.get_data(as_text=True), r.get_data(as_text=True)[:600]
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    assert proposal.organization_id == org
    _fresh()
    sent = office.post(f"/proposals/{proposal.id}/send-to-client", data={"recipient_contact_id": str(contact.id), "valid_days": "14"},
                       follow_redirects=True).get_data(as_text=True)
    assert 'data-proposal-link-url="true"' in sent, sent[:800]
    mail = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).one()
    assert mail.to_email == "pat@example.invalid"
    url = sent.split('data-proposal-link-url="true"')[0].rsplit('value="', 1)[1].split('"')[0]
    path = "/proposal/" + url.rsplit("/proposal/", 1)[1]
    public = app.test_client()
    viewed = public.get(path).get_data(as_text=True)
    assert "Accept Proposal" in viewed
    assert "Brayman" not in viewed, "the customer's proposal page carries another company's name"
    from app.services.transactional_email import _render
    subject, body = _render(TEMPLATE_PROPOSAL_INVITATION, {"organization_name": "Cedar Roofing", "organization_id": org,
                            "client_name": "Pat Owner", "project_name": project.name, "proposal_url": "https://x.invalid/p"})
    assert "Brayman" not in subject and "Brayman" not in body
    done = public.post(path + "/accept", data={"accept": "yes", "requested_start": "2099-03-15", "confirmed_name": "Pat Owner"})
    assert done.status_code in (200, 302), done.get_data(as_text=True)[:600]
    db.session.expire_all()
    proposal = db.session.get(PA.Proposal, proposal.id)
    assert proposal.status == "Accepted", proposal.status
    acceptance = PA.acceptance_for(proposal)
    assert acceptance is not None and acceptance.accepted_email and proposal.organization_id == org
    return {"org": org, "project": project, "proposal": proposal, "customer": customer, "contact": contact}


def _invite(office, name, email, field_only):
    from app.models.user import User
    _fresh()
    r = office.post("/settings/people/new", data={"display_name": name, "email": email,
                                                   "field_only": "yes" if field_only else ""}, follow_redirects=True)
    assert r.status_code == 200
    return User.query.filter_by(email=email).one()


def _sign_in(app, user):
    path, _ = issue_link_without_email(user)
    complete_password_reset(path.split("#", 1)[1], PW, confirm_password=PW)
    _fresh(); c = app.test_client()
    assert c.post("/login", data={"email": user.email, "password": PW}).status_code == 302
    _fresh()
    return c


def test_whole_job_from_invitation_to_margin_stays_in_the_second_company(app, company):
    from app.models.customer_payment import CustomerPayment  # noqa: F401
    from app.models.accounting import CustomerInvoice
    from app.models.field_operations import FieldReceipt
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status
    from app.services import accounting as acc
    from app.services.monitor import assemble_monitor_v1
    from app.services.schedule import create_schedule_item
    from app.services.time_entry import approve_time, submit_time
    from app.services.work_structure import add_project_activity, add_project_element

    job = _accepted_job(app, company)
    org, project, proposal, owner = job["org"], job["project"], job["proposal"], company["owner"]
    office = company["office"]

    # Two roles invited by the company's own administrator.
    fred = _invite(office, "Fred Field (synthetic)", "fred@example.invalid", True)
    olga = _invite(office, "Olga Office (synthetic)", "olga@example.invalid", False)
    from app.services.access_domains import membership_is_field_only
    assert membership_is_field_only(UserMembership.query.filter_by(user_id=fred.id).one())
    assert not membership_is_field_only(UserMembership.query.filter_by(user_id=olga.id).one())

    # An approved change order.
    co = create_change_order(project=project, title="Extra flashing", tax_percent=13, organization_id=org)
    add_change_order_item(co, description="Flashing", quantity=1, unit="ls", unit_price="200.00", organization_id=org)
    update_change_order_status(co, "Approved", organization_id=org)

    # Scheduling.
    element = add_project_element(project_id=project.id, display_name="Roofing", organization_id=org)
    activity = add_project_activity(project_work_element_id=element.id, display_name="Shingles", organization_id=org)
    item = create_schedule_item(project_id=project.id, project_work_element_id=element.id, scheduled_start=date(2099, 3, 15),
                                scheduled_end=date(2099, 3, 19), organization_id=org)
    assert item.organization_id == org
    fc = _sign_in(app, fred)
    assert fc.post(f"/api/v1/projects/{project.id}/field-events", json={"client_capture_uuid": str(__import__("uuid").uuid4())}).status_code == 404
    _fresh()  # not on the job yet, so the job is not his
    from app.services.schedule import assign_user
    assign_user(item.id, worker_user_id=fred.id, organization_id=org)

    # Posted (approved) time by the Field person, approved by the company's own administrator.
    entry = submit_time(project_id=project.id, project_work_activity_id=activity.id, hours="6", work_date=date.today(),
                        worker_user_id=fred.id, organization_id=org)
    approve_time(time_entry_id=entry.id, reviewer_user_id=owner.id, organization_id=org)

    # A receipt photographed by the Field person, reviewed and approved by the office.
    import io, uuid
    from tests.magnificent_seven_support import receipt_jpeg
    _fresh()
    cap = str(uuid.uuid4())
    ev = fc.post(f"/api/v1/projects/{project.id}/field-events", json={"client_capture_uuid": cap}); _fresh()
    assert ev.status_code in (200, 201), ev.get_data(as_text=True)[:300]
    og = fc.post(f"/api/v1/projects/{project.id}/field-events/{ev.get_json()['id']}/originals", data={
        "kind": "image", "client_original_uuid": str(uuid.uuid4()), "file": (io.BytesIO(receipt_jpeg()), "r.jpg")},
        content_type="multipart/form-data"); _fresh()
    assert og.status_code in (200, 201), og.get_data(as_text=True)[:300]
    reg = fc.post("/field/receipts/register", json={"client_capture_uuid": cap, "supplier": "BMR", "amount": "113.00"}); _fresh()
    assert reg.status_code == 201, reg.get_data(as_text=True)[:300]
    receipt = FieldReceipt.query.one()
    assert receipt.organization_id == org and receipt.submitted_by_user_id == fred.id
    from app.services.local_time import local_today
    rev = office.post(f"/accounting/receipts/{receipt.id}", data={"action": "review", "vendor_name": "BMR (synthetic)",
                      "receipt_date": local_today().isoformat(), "subtotal": "100.00", "tax_amount": "13.00", "total": "113.00"},
                      follow_redirects=True); _fresh()
    assert rev.status_code == 200
    app_r = office.post(f"/accounting/receipts/{receipt.id}", data={"action": "approve"}, follow_redirects=True); _fresh()
    db.session.expire_all()
    assert db.session.get(FieldReceipt, receipt.id).status in ("READY", "SYNCED", "READY_FOR_QUICKBOOKS"), db.session.get(FieldReceipt, receipt.id).status

    assert Decimal(proposal.total) > 0
    # Deposit, progress, final, and the change order, each inside this company.
    dep = acc.create_invoice(org, project, user=owner, proposal_id=proposal.id, kind="DEPOSIT", percent="30")
    prog = acc.create_invoice(org, project, user=owner, proposal_id=proposal.id, kind="PROGRESS", percent="40")
    final = acc.create_invoice(org, project, user=owner, proposal_id=proposal.id, kind="FINAL")
    co_inv = acc.create_invoice(org, project, user=owner, change_order_id=co.id)
    assert all(i.organization_id == org for i in (dep, prog, final, co_inv))
    assert sum(i.subtotal for i in (dep, prog, final)) + sum(i.tax_amount for i in (dep, prog, final)) == Decimal(proposal.total)

    # Source-based margin: revenue from the accepted proposal and approved change order, cost from approved time.
    monitor = assemble_monitor_v1(project, org)
    assert monitor["authorized_co_ids"] == [co.id]
    assert monitor["current_authorized_pre_tax_revenue"] is not None
    # Approved time exists but this company has set no costing rate yet: the page says so and invents no margin.
    assert monitor["with_approved_time"]["state"] == "NO_RATE" and monitor["with_approved_time"]["labour_hours"] == Decimal("6.00")
    assert monitor["estimated_gm"] == Decimal("1") - Decimal(monitor["original_estimated_direct_cost"]) / Decimal("11764.71")
    from datetime import datetime
    from app.models.labour_engine import DirectLabourCostRateStandard
    db.session.add(DirectLabourCostRateStandard(organization_id=org, version_number=1, rate_per_man_hour=Decimal("60.0000"),
                   evidence_class="ORG-APPROVED", approval_status="APPROVED", effective_from=datetime(2020, 1, 1)))
    db.session.commit()
    monitor = assemble_monitor_v1(project, org)
    timed = monitor["with_approved_time"]
    assert timed["state"] == "OK" and timed["labour_cost"] == Decimal("360.00") and timed["total"] == Decimal("360.00")
    assert timed["gm"] == Decimal("1") - Decimal("360.00") / Decimal("11964.71")
    other = assemble_monitor_v1(project, ORG)  # the first company cannot read this company's job
    assert other["authorized_co_ids"] == [] and other["current_authorized_pre_tax_revenue"] is None

    # Company A sees none of it.
    assert CustomerInvoice.query.filter_by(organization_id=ORG).count() == 0
    assert FieldReceipt.query.filter_by(organization_id=ORG).count() == 0
