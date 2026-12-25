"""V2-015/016/017: a customer has several contacts and service sites; screens; company isolation. Synthetic data only."""
from __future__ import annotations

import pytest
from flask import g

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.user import UserMembership
from app.services import company_provisioning as cp
from app.services import trade_profiles
from app.services.instance_authority import set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.password_reset import complete_password_reset, issue_link_without_email
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth
PW = "A-long-synthetic-pass-2026!"


def _fresh():
    g.pop("_login_user", None)


@pytest.fixture
def world(app):
    owner = ensure_office_user()
    set_instance_owner(ORG, UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one().id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Bay Plumbing (synthetic)", display_name="Bay Plumbing",
                               admin_name="Bo Admin", admin_email="bo@example.invalid", trade_key=key)
    a = Client(organization_id=ORG, name="Alder Homes (A)"); b = Client(organization_id=out["organization"].id, name="Birch Towers (B)")
    db.session.add_all([a, b]); db.session.commit()
    path, _ = issue_link_without_email(out["admin"])
    complete_password_reset(path.split("#", 1)[1], PW, confirm_password=PW)
    _fresh(); ca = app.test_client(); login_office_user(ca); _fresh()
    cb = app.test_client(); cb.post("/login", data={"email": "bo@example.invalid", "password": PW}); _fresh()
    return {"a": a.id, "b": b.id, "ca": ca, "cb": cb}


def test_several_contacts_one_main_and_removal(world):
    ca, a = world["ca"], world["a"]
    _fresh(); r = ca.post(f"/clients/{a}/contacts", data={"name": "Pat Site", "role_title": "Site contact", "phone": "555-0101"}, follow_redirects=True)
    assert b"Contact added" in r.data and b"(main contact)" in r.data
    _fresh(); ca.post(f"/clients/{a}/contacts", data={"name": "Bill Payer", "role_title": "Billing", "email": "bill@example.invalid"})
    _fresh(); ca.post(f"/clients/{a}/contacts", data={"name": "Pam PM", "role_title": "Project manager", "is_primary": "yes"})
    rows = ClientContact.query.filter_by(client_id=a, is_active=True).order_by(ClientContact.id).all()
    assert [c.name for c in rows] == ["Pat Site", "Bill Payer", "Pam PM"] and [c.is_primary for c in rows] == [False, False, True]
    _fresh(); ca.post(f"/clients/{a}/contacts/{rows[0].id}/primary"); db.session.expire_all()
    assert [c.is_primary for c in ClientContact.query.filter_by(client_id=a).order_by(ClientContact.id)] == [True, False, False]
    _fresh(); ca.post(f"/clients/{a}/contacts/{rows[0].id}/remove"); db.session.expire_all()
    left = ClientContact.query.filter_by(client_id=a, is_active=True).order_by(ClientContact.id).all()
    assert len(left) == 2 and sum(c.is_primary for c in left) == 1      # a new main contact takes over
    _fresh(); page = ca.get(f"/clients/{a}/contacts-sites").data.decode()
    assert "Pat Site" not in page and "Bill Payer" in page
    _fresh(); r = ca.post(f"/clients/{a}/contacts", data={"name": "  "})
    assert r.status_code == 400 and b"Give the contact a name" in r.data


def test_several_sites_selectable_on_a_service_call(world):
    ca, a = world["ca"], world["a"]
    for label, street in (("Head office", "1 Main St"), ("Warehouse", "88 Dock Rd")):
        _fresh(); r = ca.post(f"/clients/{a}/sites", data={"label": label, "street_address": street, "access_notes": "Gate 4821"}, follow_redirects=True)
        assert b"Site added" in r.data
    _fresh(); page = ca.get(f"/clients/{a}/contacts-sites").data.decode()
    assert "Head office" in page and "88 Dock Rd" in page
    _fresh(); r = ca.post(f"/clients/{a}/sites", data={"label": ""}); assert r.status_code == 400 and b"Give the site a name" in r.data
    site = ClientLocation.query.filter_by(client_id=a, label="Warehouse").one()
    _fresh(); new = ca.get("/service/new").data.decode()
    assert "Warehouse" in new and "Head office" in new
    _fresh(); ca.post(f"/clients/{a}/sites/{site.id}/remove"); _fresh()
    assert "Warehouse" not in ca.get("/service/new").data.decode()


def test_other_company_cannot_see_or_change_these(world):
    ca, cb, a, b = world["ca"], world["cb"], world["a"], world["b"]
    _fresh(); ca.post(f"/clients/{a}/contacts", data={"name": "Secret Contact"}); ca.post(f"/clients/{a}/sites", data={"label": "Secret Site"})
    contact = ClientContact.query.filter_by(client_id=a).one(); site = ClientLocation.query.filter_by(client_id=a).one()
    _fresh(); assert cb.get(f"/clients/{a}/contacts-sites").status_code == 404
    _fresh(); assert cb.post(f"/clients/{a}/contacts", data={"name": "Intruder"}).status_code == 404
    _fresh(); assert cb.post(f"/clients/{a}/sites", data={"label": "Intruder"}).status_code == 404
    # B acts on its own customer but names A's contact or site
    _fresh(); r = cb.post(f"/clients/{b}/contacts/{contact.id}/remove"); assert r.status_code == 400
    _fresh(); r = cb.post(f"/clients/{b}/sites/{site.id}/remove"); assert r.status_code == 400
    _fresh(); r = cb.post(f"/clients/{b}/contacts/{contact.id}/primary"); assert r.status_code == 400
    db.session.expire_all()
    assert db.session.get(ClientContact, contact.id).is_active and db.session.get(ClientLocation, site.id).is_active
    _fresh(); assert b"Secret" not in cb.get("/service/new").data and b"Secret" not in cb.get("/clients/").data
    _fresh(); assert cb.get(f"/clients/{b}/contacts-sites").status_code == 200


def test_customer_list_and_edit_link_to_the_screen_and_search_isolated(world):
    ca, a = world["ca"], world["a"]
    _fresh(); lst = ca.get("/clients/").data.decode()
    assert "Alder Homes" in lst and "Birch Towers" not in lst and f"/clients/{a}/contacts-sites" in lst
    _fresh(); assert f"/clients/{a}/contacts-sites" in ca.get(f"/clients/{a}").data.decode()


def test_a_project_can_start_at_a_saved_site_and_other_companys_site_is_ignored(world):
    ca, cb, a, b = world["ca"], world["cb"], world["a"], world["b"]
    _fresh(); ca.post(f"/clients/{a}/sites", data={"label": "Warehouse", "street_address": "88 Dock Rd", "unit": "Bay 3", "city": "Kingston",
                                                    "province_state": "Ontario", "postal_code": "K7L 1A1", "access_notes": "Gate 4821"})
    site = ClientLocation.query.filter_by(client_id=a, label="Warehouse").one()
    _fresh(); page = ca.get(f"/clients/{a}/contacts-sites").data.decode()
    assert f"/projects/new?client_id={a}&amp;site_id={site.id}" in page or f"/projects/new?client_id={a}&site_id={site.id}" in page
    _fresh(); form = ca.get(f"/projects/new?client_id={a}&site_id={site.id}").data.decode()
    assert 'value="88 Dock Rd Bay 3"' in form and 'value="Kingston"' in form and 'value="K7L 1A1"' in form
    assert "data-starting-at-site" in form and "Warehouse" in form and "Gate 4821" in form
    assert f'value="{a}" selected' in form
    # company B asking for A's site (or A's customer) gets an empty form, never A's address
    _fresh(); other = cb.get(f"/projects/new?client_id={a}&site_id={site.id}").data.decode()
    assert "88 Dock Rd" not in other and "data-starting-at-site" not in other
    # a removed site is no longer offered
    _fresh(); ca.post(f"/clients/{a}/sites/{site.id}/remove"); _fresh()
    assert "88 Dock Rd" not in ca.get(f"/projects/new?client_id={a}&site_id={site.id}").data.decode()
