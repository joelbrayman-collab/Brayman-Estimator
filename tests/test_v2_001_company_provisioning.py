"""V2-001: the platform owner creates a second company and its administrator; isolation between companies. Synthetic data."""
from __future__ import annotations

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.user import User, UserMembership
from app.services import company_provisioning as cp
from app.services import trade_profiles
from app.services.instance_authority import is_instance_owner, set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.password_reset import complete_password_reset
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth
NEW = dict(legal_name="Northern Plumbing Ltd (synthetic)", display_name="Northern Plumbing", admin_name="Pia Admin",
           admin_email="pia@example.invalid", trade_key="plumbing")


@pytest.fixture
def owner(app):
    user = ensure_office_user()
    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=ORG).one()
    set_instance_owner(ORG, membership.id, user)
    trade_profiles.seed_starter_profiles()
    db.session.commit()
    return user


def _fresh():
    from flask import g
    g.pop("_login_user", None)


def _keys():
    from app.models.trade_profile import TradeProfile
    return [t.key for t in TradeProfile.query.order_by(TradeProfile.key).all()]


def test_owner_creates_a_second_company_with_its_own_administrator(app, owner):
    key = NEW["trade_key"] if NEW["trade_key"] in _keys() else _keys()[0]
    out = cp.provision_company(owner, **dict(NEW, trade_key=key))
    org, admin = out["organization"], out["admin"]
    assert org.id == "ORG-002" and org.lifecycle_status == "ACTIVE" and org.legal_name == NEW["legal_name"]
    assert UserMembership.query.filter_by(user_id=admin.id).count() == 1
    assert UserMembership.query.filter_by(user_id=admin.id).one().organization_id == org.id
    assert is_instance_owner(admin, org.id) and not is_instance_owner(admin, ORG)
    assert trade_profiles.primary_profile(org.id).key == key
    assert trade_profiles.primary_profile(ORG) is None or trade_profiles.primary_profile(ORG).key != "__none__"
    assert out["set_password_path"].startswith("/reset-password#")
    # the administrator chooses their own password from the one-time link, once
    credential = out["set_password_path"].split("#", 1)[1]
    complete_password_reset(credential, "A-long-new-pass-2026!", confirm_password="A-long-new-pass-2026!")
    with pytest.raises(Exception):
        complete_password_reset(credential, "Another-long-pass-2027!", confirm_password="Another-long-pass-2027!")
    assert cp.provision_company(owner, **dict(NEW, legal_name="Third Co", admin_email="t@example.invalid", trade_key=key))["organization"].id == "ORG-003"


def test_refusals(app, owner):
    key = _keys()[0]
    ok = dict(NEW, trade_key=key)
    for change, text in (({"legal_name": " "}, "legal name"), ({"admin_name": ""}, "administrator's name"),
                         ({"admin_email": "nope"}, "email address"), ({"trade_key": "nonsense"}, "trades in the list"),
                         ({"currency": "EUR"}, "dollars")):
        with pytest.raises(cp.ProvisioningError, match=text):
            cp.provision_company(owner, **dict(ok, **change))
    cp.provision_company(owner, **ok)
    with pytest.raises(cp.ProvisioningError, match="already has a sign-in"):
        cp.provision_company(owner, **dict(ok, legal_name="Different Co"))
    with pytest.raises(cp.ProvisioningError, match="already exists"):
        cp.provision_company(owner, **dict(ok, admin_email="other@example.invalid", legal_name=NEW["legal_name"].upper()))
    assert Organization.query.count() == 2   # nothing half-made by the refusals


def test_only_the_platform_owner_can_create_companies(app, owner):
    key = _keys()[0]
    other = cp.provision_company(owner, **dict(NEW, trade_key=key))
    b_admin = other["admin"]
    with pytest.raises(cp.ProvisioningError, match="Only the platform owner"):
        cp.provision_company(b_admin, **dict(NEW, trade_key=key, legal_name="X Co", admin_email="x@example.invalid"))
    plain = User(email="plain@example.invalid", display_name="Plain", password_hash="x", is_active=True)
    db.session.add(plain); db.session.flush()
    db.session.add(UserMembership(user_id=plain.id, organization_id=ORG, is_active=True)); db.session.commit()
    with pytest.raises(cp.ProvisioningError):
        cp.provision_company(plain, **dict(NEW, trade_key=key, legal_name="Y Co", admin_email="y@example.invalid"))


def test_screens_owner_sees_them_others_get_404_and_nothing_leaks_between_companies(app, owner):
    key = _keys()[0]
    c = app.test_client(); login_office_user(c)
    assert b"Create a company" in c.get("/platform/companies").data
    r = c.post("/platform/companies/new", data=dict(NEW, trade_key=key))
    html = r.data.decode()
    assert "is ready" in html and "/reset-password#" in html and "ORG-002" in html
    assert "Northern Plumbing" in c.get("/platform/companies").data.decode()
    bad = c.post("/platform/companies/new", data=dict(NEW, trade_key=key))
    assert b"already has a sign-in" in bad.data
    # the new company's administrator signs in after choosing a password; the platform area does not exist for them
    admin = User.query.filter_by(email=NEW["admin_email"]).one()
    from app.services.password_reset import issue_link_without_email
    path, _ = issue_link_without_email(admin)
    complete_password_reset(path.split("#", 1)[1], "A-long-new-pass-2026!", confirm_password="A-long-new-pass-2026!")
    b = app.test_client()
    _fresh()
    login_office_user(b, email=NEW["admin_email"], password="A-long-new-pass-2026!")
    _fresh()
    assert b.get("/platform/companies").status_code == 404
    _fresh()
    assert b.post("/platform/companies/new", data=dict(NEW, trade_key=key)).status_code == 404
    _fresh()
    assert b.post("/platform/companies/ORG-002/trades", data={"trade_key": "electrical"}).status_code == 404
    # company A's customer is invisible to company B
    db.session.add(Client(organization_id=ORG, name="Alder Homes (A only)")); db.session.commit()
    _fresh()
    assert b"Alder Homes (A only)" not in b.get("/clients").data
    # anonymous
    _fresh()
    assert app.test_client().get("/platform/companies").status_code in (302, 401)


def test_setup_checklist_reads_the_company_own_data(app, owner):
    key = _keys()[0]
    out = cp.provision_company(owner, **dict(NEW, trade_key=key, address="1 Main St", region="Ottawa"))
    org = out["organization"].id
    state = {s["key"]: s["done"] for s in cp.setup_progress(org)}
    assert state == {"company": True, "trade": True, "brand": False, "team": False, "customer": False, "address": False}
    client = Client(organization_id=org, name="First Customer"); db.session.add(client); db.session.flush()
    db.session.add(ClientLocation(organization_id=org, client_id=client.id, label="House", is_service=True)); db.session.commit()
    state = {s["key"]: s["done"] for s in cp.setup_progress(org)}
    assert state["customer"] and state["address"]
    # company A's own data did not count for company B, and B's did not count for A
    assert {s["key"]: s["done"] for s in cp.setup_progress(ORG)}["customer"] is False
    _fresh()
    c = app.test_client(); login_office_user(c)
    page = c.get(f"/platform/companies/{org}/setup").data.decode()
    assert 'data-step="customer" data-done="yes"' in page and 'data-step="team" data-done="no"' in page
    assert c.get("/platform/companies/ORG-999/setup").status_code == 404


def test_owner_adds_secondary_trade_once_without_changing_primary(app, owner):
    from app.models.trade_profile import TradeProfile
    _keys()
    cp.provision_company(owner, **NEW)
    before = [t.key for t in trade_profiles.enabled_profiles(ORG)]
    c = app.test_client()
    _fresh()
    login_office_user(c)
    url = "/platform/companies/ORG-002/trades"
    assert c.post("/platform/companies/ORG-999/trades", data={"trade_key": "steel"}).status_code == 404
    assert c.get(url).status_code == 405
    TradeProfile.query.filter_by(key="steel").one().is_active = False
    db.session.commit()
    for key in ("", "bogus", "steel"):
        assert b"Choose an available trade" in c.post(url, data={"trade_key": key}, follow_redirects=True).data
    assert [t.key for t in trade_profiles.enabled_profiles("ORG-002")] == ["plumbing"]
    for _ in range(2):
        page = c.post(url, data={"trade_key": "electrical", "primary": "1", "org_id": ORG}, follow_redirects=True)
        assert page.data.count(b'data-trade="electrical"') == 1
        assert trade_profiles.primary_profile("ORG-002").key == "plumbing"
        assert [t.key for t in trade_profiles.enabled_profiles(ORG)] == before
    app.config["WTF_CSRF_ENABLED"] = True
    assert c.post(url, data={"trade_key": "general_contractor"}).status_code == 400


def test_optional_trades_validate_before_creation_and_preserve_primary(app, owner):
    with pytest.raises(cp.ProvisioningError):
        cp.provision_company(owner, **NEW, additional_trades=["electrical", "invalid-trade"])
    assert not User.query.filter_by(email=NEW["admin_email"]).first()
    assert not Organization.query.filter_by(legal_name=NEW["legal_name"]).first()
    result = cp.provision_company(owner, **NEW, additional_trades=["electrical", "plumbing", "electrical"])
    org = result["organization"].id
    assert trade_profiles.primary_profile(org).key == "plumbing"
    assert [t.key for t in trade_profiles.enabled_profiles(org)] == ["plumbing", "electrical"]
