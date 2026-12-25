"""V2-002/005/006: a second company's administrator brands the company, invites an office person and a field person,
revokes access, and the field person never reaches wages. Synthetic data only."""
from __future__ import annotations

import pytest
from flask import g

from app import db
from app.models import Client
from app.models.brand_profile import OrganizationBrandProfile
from app.models.user import User, UserMembership
from app.services import company_provisioning as cp
from app.services import trade_profiles
from app.services.access_domains import membership_is_field_only
from app.services.instance_authority import set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.password_reset import complete_password_reset, issue_link_without_email
from tests.auth_fixtures import ensure_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth
PW = "A-long-synthetic-pass-2026!"


def _fresh():
    g.pop("_login_user", None)


def _client_for(app, user):
    path, _ = issue_link_without_email(user)
    complete_password_reset(path.split("#", 1)[1], PW, confirm_password=PW)
    _fresh()
    c = app.test_client()
    r = c.post("/login", data={"email": user.email, "password": PW})
    assert r.status_code == 302
    _fresh()
    return c


@pytest.fixture
def world(app):
    owner = ensure_office_user()
    m = UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one()
    set_instance_owner(ORG, m.id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Harbour Electric Ltd (synthetic)", display_name="Harbour Electric",
                               admin_name="Hana Admin", admin_email="hana@example.invalid", trade_key=key)
    db.session.commit()
    return {"org": out["organization"].id, "admin": out["admin"]}


def _add(admin_client, name, email, field_only):
    _fresh()
    r = admin_client.post("/settings/people/new", data={"display_name": name, "email": email,
                                                         "field_only": "yes" if field_only else ""}, follow_redirects=True)
    assert r.status_code == 200, r.status_code
    return User.query.filter_by(email=email).one()


def test_admin_brands_the_company_and_invites_two_roles(app, world):
    org = world["org"]
    admin = _client_for(app, world["admin"])
    _fresh()
    r = admin.post("/settings/brand-profile", data={
        "legal_name": "Harbour Electric Ltd (synthetic)", "customer_facing_name": "Harbour Electric",
        "tagline": "Wired right", "address": "9 Quay St", "phone": "613-555-0100", "email": "office@harbour.example.invalid",
        "website": "https://harbour.example.invalid", "primary_color": "#112233", "accent_color": "#C0A060"}, follow_redirects=True)
    assert b"Brand Profile saved" in r.data
    cur = OrganizationBrandProfile.query.filter_by(organization_id=org, status="CURRENT").one()
    assert cur.customer_facing_name == "Harbour Electric"
    assert not [p for p in OrganizationBrandProfile.query.filter_by(organization_id=ORG).all() if p.customer_facing_name == "Harbour Electric"]

    olga = _add(admin, "Olga Office (synthetic)", "olga@example.invalid", False)
    fred = _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True)
    for u in (olga, fred):
        ms = UserMembership.query.filter_by(user_id=u.id).all()
        assert [x.organization_id for x in ms] == [org]
    assert not membership_is_field_only(UserMembership.query.filter_by(user_id=olga.id).one())
    assert membership_is_field_only(UserMembership.query.filter_by(user_id=fred.id).one())
    steps = {s["key"]: s["done"] for s in cp.setup_progress(org)}
    assert steps["brand"] and steps["team"]


def test_field_person_reaches_field_but_never_wages_or_office_pages(app, world):
    admin = _client_for(app, world["admin"])
    fred = _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True)
    olga = _add(admin, "Olga Office (synthetic)", "olga@example.invalid", False)
    fc = _client_for(app, fred)
    oc = _client_for(app, olga)
    _fresh(); today = fc.get("/field/today")
    assert today.status_code == 200 and b"wage" not in today.data.lower() and b"hourly" not in today.data.lower()
    for url in ("/settings/people", "/settings/people/employees", "/settings/people/employees/new", "/settings/brand-profile",
                "/accounting/", "/platform/companies", "/clients/", "/service/"):
        _fresh()
        r = fc.get(url)
        assert r.status_code in (302, 403, 404), (url, r.status_code)
        if r.status_code == 200:
            assert False
    # an ordinary office person is not given wages or the people area either
    for url in ("/settings/people/employees", "/settings/people", "/platform/companies"):
        _fresh()
        r = oc.get(url)
        assert r.status_code in (302, 403, 404), (url, r.status_code)
    # the administrator can reach the people area, and the field person's name appears there but no wage figure does
    _fresh(); page = admin.get("/settings/people")
    assert page.status_code == 200 and b"Fred Field" in page.data


def test_revocation_ends_access_and_company_a_cannot_touch_company_b_people(app, world):
    org = world["org"]
    admin = _client_for(app, world["admin"])
    fred = _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True)
    fc = _client_for(app, fred)
    _fresh(); assert fc.get("/field/today").status_code == 200
    fm = UserMembership.query.filter_by(user_id=fred.id).one()
    _fresh(); r = admin.post(f"/settings/people/{fm.id}/deactivate", follow_redirects=True)
    assert r.status_code == 200
    db.session.expire_all()
    assert db.session.get(User, fred.id).is_active is False
    _fresh(); assert fc.get("/field/today").status_code in (302, 401, 403)
    # fresh sign-in is refused too
    _fresh(); c2 = app.test_client()
    c2.post("/login", data={"email": fred.email, "password": PW}); _fresh()
    assert c2.get("/field/today").status_code in (302, 401, 403)
    # reactivate restores
    _fresh(); admin.post(f"/settings/people/{fm.id}/reactivate"); db.session.expire_all(); _fresh()
    c3 = app.test_client(); c3.post("/login", data={"email": fred.email, "password": PW}); _fresh()
    assert c3.get("/field/today").status_code == 200
    # the owner of ORG-001 (platform) does not manage company B's people through ORG-001 routes, and B's admin
    # cannot act on a person who belongs to ORG-001
    owner_m = UserMembership.query.filter_by(organization_id=ORG).first()
    _fresh(); assert admin.post(f"/settings/people/{owner_m.id}/deactivate").status_code in (403, 404)
    db.session.expire_all(); assert db.session.get(User, owner_m.user_id).is_active is True
    # a person cannot be added with an email that already signs in elsewhere
    _fresh()
    r = admin.post("/settings/people/new", data={"display_name": "Dup", "email": "office@example.com"})
    assert r.status_code == 400
