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
         "/operations/attention", "/service", "/service/new", "/accounting/", "/getting-started")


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


def test_second_company_screens_carry_no_brayman_identity(app, b_client):
    leaks = {}
    for url in PAGES:
        _fresh()
        r = b_client.get(url, follow_redirects=True)
        if r.status_code != 200:
            continue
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
