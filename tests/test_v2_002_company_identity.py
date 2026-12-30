"""V2-002: a second company never sees Brayman identity in its own screens, emails or signing. Synthetic data only."""
from __future__ import annotations

import re

import pytest
from flask import g

from app import db
from app.models.user import UserMembership
from app.services import company_provisioning as cp
from app.services import trade_profiles
from app.services.instance_authority import set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.password_reset import complete_password_reset, issue_link_without_email
from tests.auth_fixtures import ensure_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth
PW = "A-long-synthetic-pass-2026!"
PAGES = ("/", "/clients/", "/projects/", "/schedule", "/settings/people", "/settings/brand-profile", "/field/today", "/more",
         "/operations/attention", "/service", "/service/new", "/accounting", "/getting-started", "/projects/new", "/training")


def _fresh():
    g.pop("_login_user", None)


@pytest.fixture
def b_client(app):
    owner = ensure_office_user()
    set_instance_owner(ORG, UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one().id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Cedar Roofing Ltd (synthetic)", display_name="Cedar Roofing",
                               admin_name="Cy Admin", admin_email="cy@example.invalid", trade_key=key)
    path, _ = issue_link_without_email(out["admin"])
    complete_password_reset(path.split("#", 1)[1], PW, confirm_password=PW)
    _fresh(); c = app.test_client()
    c.post("/login", data={"email": "cy@example.invalid", "password": PW}); _fresh()
    return c


def test_second_company_screens_carry_no_brayman_identity(app, b_client, monkeypatch):
    leaks = {}
    for url in PAGES:
        if url == "/training":
            monkeypatch.setitem(app.config, "TRAINING_ENVIRONMENT", True)
        _fresh()
        r = b_client.get(url, follow_redirects=True)
        assert r.status_code == 200, url
        assert r.request.path != "/login", url
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", r.data.decode(), flags=re.S)
        hits = sorted(set(re.findall(r"[^<>\n]{0,40}Brayman[^<>\n]{0,40}", text)))
        if hits:
            leaks[url] = hits[:4]
    assert leaks == {}, leaks


def _orgs(app):
    from app.models.organization import Organization
    b = Organization.query.filter(Organization.id != ORG).order_by(Organization.id).first()
    return b.id


def test_brayman_office_copy_list_never_reaches_another_companys_customers(app, b_client):
    from app.models.transactional_message import TEMPLATE_SIGNING_INVITATION, TEMPLATE_PASSWORD_RESET
    from app.services.transactional_email import office_copy_addresses
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    b = _orgs(app)
    assert office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "cust@example.invalid", ORG) == ("joel@example.invalid", "ben@example.invalid")
    assert office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "cust@example.invalid", b) == ()
    # no company named: the signed-in company decides (company B signed in -> nobody copied)
    from flask import g
    with app.test_request_context("/"):
        g.organization_id = b
        assert office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "cust@example.invalid") == ()
        g.organization_id = ORG
        assert len(office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "cust@example.invalid")) == 2


def test_signing_alerts_and_text_group_stay_inside_each_company(app, b_client):
    from app.services.calisign import sms_default_people
    from app.services.signing_mail import signing_alert_recipients
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    app.config["CO_SIGNING_ALERT_EMAILS"] = "alerts@example.invalid"
    app.config["CO_TEXT_GROUP_NUMBERS"] = "Joel Test=613 555 0101, Ben Test=613 555 0102"
    b = _orgs(app)
    a_list = signing_alert_recipients(ORG)
    assert "joel@example.invalid" in a_list and "alerts@example.invalid" in a_list
    b_list = signing_alert_recipients(b)
    assert b_list == ["cy@example.invalid"], b_list
    from flask import g
    with app.test_request_context("/"):
        g.organization_id = b
        assert sms_default_people("Someone") == []
        g.organization_id = ORG
        assert len(sms_default_people("Someone")) == 2


def test_countersign_and_reviewer_names_come_from_the_signing_company(app, b_client):
    from types import SimpleNamespace
    from app.services.change_order_review import _organization_name
    from app.services.signing import ORG_COUNTERSIGN_EMAIL, ORG_COUNTERSIGN_NAME, _countersign_identity
    b = _orgs(app)
    assert _countersign_identity(SimpleNamespace(organization_id=ORG)) == (ORG_COUNTERSIGN_NAME, ORG_COUNTERSIGN_EMAIL)  # issued documents unchanged
    name, email = _countersign_identity(SimpleNamespace(organization_id=b))
    assert name == "Cedar Roofing countersign" and "brayman" not in (name + email).lower()
    assert _organization_name(b) == "Cedar Roofing"


def test_brayman_titles_and_wording_stay_for_org_001_and_change_for_others(app, b_client):
    from app.shell import _product_name
    from flask import g
    with app.test_request_context("/"):
        g.organization_id = ORG
        assert _product_name() == "Brayman Construction Platform"
        g.organization_id = _orgs(app)
        assert _product_name() == "CalibraytAI"


def _company_b(app):
    from app.models.organization import Organization
    return Organization.query.filter(Organization.id != ORG).order_by(Organization.created_at).first().id


def test_start_date_page_and_flash_name_the_company_and_claim_no_copy_it_does_not_make(app, b_client):
    """V2-002: a second company's start-date page and success message never say 'Brayman' or claim a copy."""
    from types import SimpleNamespace
    from unittest.mock import patch
    from app.models import Client, Project
    from app.services import start_date_confirmation as SD

    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    org = _company_b(app)
    client_row = Client(organization_id=org, name="Cedar Customer (synthetic)"); db.session.add(client_row); db.session.flush()
    project = Project(organization_id=org, client_id=client_row.id, name="Cedar Roof (synthetic)"); db.session.add(project); db.session.commit()
    pending = {"start": None, "start_display": "Sunday, March 15, 2099", "email": "cust@example.invalid",
               "key": f"{project.id}:2099-03-15", "client_name": "Cedar Customer", "project_name": project.name, "changed": False}
    assert SD.copied_addresses(org, "cust@example.invalid") == ()
    assert SD.copied_addresses(ORG, "cust@example.invalid") == ("joel@example.invalid", "ben@example.invalid")
    with patch.object(SD, "pending_start_date", return_value=pending), \
         patch.object(SD, "send_start_date_to_client", return_value=SimpleNamespace(status="ACCEPTED")):
        _fresh(); page = b_client.get(f"/schedule/projects/{project.id}/start-date").get_data(as_text=True)
        assert "Cedar Roofing" in page and "Brayman" not in page and "is copied" not in page and "Also copied" not in page
        import re
        review = re.search(r'name="reviewed_start" value="([^"]+)"', page).group(1)
        _fresh()
        done = b_client.post(f"/schedule/projects/{project.id}/start-date", data={"reviewed_start": review},
                             follow_redirects=True).get_data(as_text=True)
    assert "Start date emailed to Cedar Customer" in done
    assert "Brayman" not in done and "was copied" not in done and "Also copied" not in done


def test_brayman_start_date_page_lists_exactly_who_is_copied(app):
    from app.services import start_date_confirmation as SD
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid"
    assert SD.copied_addresses(ORG, "cust@example.invalid") == ("joel@example.invalid",)
    app.config["OUTGOING_DOCUMENT_CC"] = ""
    assert SD.copied_addresses(ORG, "cust@example.invalid") == ()


def test_mobile_change_order_review_uses_the_documents_company_and_its_own_copy_list(app, b_client):
    from app.models import Client, Project
    from app.services.change_order_review import build_review_token
    from app.project_controls.services import create_change_order

    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    org = _company_b(app)
    cl = Client(organization_id=org, name="Cedar Customer (synthetic)", email="cust@example.invalid"); db.session.add(cl); db.session.flush()
    pr = Project(organization_id=org, client_id=cl.id, name="Cedar Roof (synthetic)"); db.session.add(pr); db.session.commit()
    co = create_change_order(project=pr, title="Extra flashing", tax_percent=13, organization_id=org)
    token = build_review_token(co, reviewer_email="cy@example.invalid", reviewer_name="Cy")
    page = app.test_client().get(f"/co-review/{token}").get_data(as_text=True)
    assert "Cedar Roofing" in page
    assert "Brayman" not in page and "joel@example.invalid" not in page and "ben@example.invalid" not in page
    assert "Ben and Joel" not in page


def test_second_company_sidebar_and_favicon_never_show_brayman_until_it_uploads_its_own_logo(app, b_client):
    """Cursor IV-002: the mobile sidebar and the browser icon showed Brayman's mark for a company without a logo."""
    for url in ("/", "/field/today", "/more", "/service"):
        _fresh()
        r = b_client.get(url, follow_redirects=True)
        assert r.status_code == 200, url
        assert r.request.path != "/login", url
        html = r.data.decode()
        assert "brayman-construction-logo" not in html, url
        assert "calibraytai-app-icon-32.png" in html or "/field/" in url, url
    _fresh()
    home = b_client.get("/").get_data(as_text=True)
    assert "calibraytai-logo-v1-dark.png" in home and 'rel="icon"' in home
    # the first company keeps its own mark
    from tests.auth_fixtures import login_office_user
    _fresh(); owner_client = app.test_client()
    login_office_user(owner_client); _fresh()
    mine = owner_client.get("/").get_data(as_text=True)
    assert "brayman-construction-logo" in mine


def test_rendered_countersign_alert_uses_the_signing_company(app, b_client):
    from app.services.signing_mail import _organization_name
    from app.services.transactional_email import TEMPLATE_SIGNING_ALERT, _render, _render_html

    company = _orgs(app)
    variables = dict(organization_id=company, organization_name=_organization_name(company),
                     signer_name="Synthetic Client", document_label="Change order",
                     outcome="signed", needs_countersignature=True,
                     record_url="https://example.invalid/review")
    subject, body = _render(TEMPLATE_SIGNING_ALERT, variables)
    html, _ = _render_html(TEMPLATE_SIGNING_ALERT, variables, subject)
    assert "Cedar Roofing" in subject and "Cedar Roofing countersigns" in body
    assert variables["record_url"] in body
    assert "brayman" not in (subject + body + (html or "")).lower()
