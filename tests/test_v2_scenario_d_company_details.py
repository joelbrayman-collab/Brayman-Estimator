"""V2 Scenario D gap: a company created without an address and region can have them added later by the platform owner on the
setup screen, so the setup step "Confirm your company details" can actually be finished without a developer. Nobody else can."""
from __future__ import annotations

import pytest

from app import db
from app.models.organization import Organization
from app.services import company_provisioning as cp
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_v2_001_company_provisioning import _fresh, _keys, owner  # noqa: F401
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import PW, _add, _client_for

pytestmark = pytest.mark.no_office_auth


def test_the_owner_adds_the_address_and_region_later_and_the_setup_step_completes(app, owner):
    out = cp.provision_company(owner, legal_name="Cedar Steel Ltd (synthetic)", display_name="Cedar Steel",
                               admin_name="Cass Admin", admin_email="cass@example.invalid", trade_key=_keys()[0])
    db.session.commit()
    org = out["organization"].id
    other_before = (db.session.get(Organization, ORG).primary_address, db.session.get(Organization, ORG).default_region)
    assert {s["key"]: s["done"] for s in cp.setup_progress(org)}["company"] is False
    c = app.test_client(); login_office_user(c)
    _fresh(); assert b"data-company-details" in c.get(f"/platform/companies/{org}/setup").data
    for bad in ({"address": "", "region": "Ottawa"}, {"address": "1 Mill Rd", "region": "  "}):
        _fresh(); c.post(f"/platform/companies/{org}/details", data=bad)
        db.session.expire_all()
        assert db.session.get(Organization, org).primary_address is None  # half an answer saves nothing
    _fresh(); r = c.post(f"/platform/companies/{org}/details", data={"address": "  1 Mill Rd,   Ottawa ON ", "region": "Ottawa"})
    assert r.status_code == 302
    db.session.expire_all()
    o = db.session.get(Organization, org)
    assert (o.primary_address, o.default_region) == ("1 Mill Rd, Ottawa ON", "Ottawa")
    assert {s["key"]: s["done"] for s in cp.setup_progress(org)}["company"] is True
    _fresh(); assert c.post("/platform/companies/ORG-999/details", data={"address": "a", "region": "b"}).status_code == 404
    assert (db.session.get(Organization, ORG).primary_address, db.session.get(Organization, ORG).default_region) == other_before


def test_the_companys_own_administrator_and_staff_cannot_change_it(app, owner):
    out = cp.provision_company(owner, legal_name="Cedar Steel Ltd (synthetic)", display_name="Cedar Steel",
                               admin_name="Cass Admin", admin_email="cass@example.invalid", trade_key=_keys()[0])
    db.session.commit()
    org = out["organization"].id
    admin = _client_for(app, out["admin"])
    staff = _client_for(app, _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True))
    for who in (admin, staff, app.test_client()):
        _fresh(); r = who.post(f"/platform/companies/{org}/details", data={"address": "9 Evil St", "region": "Nowhere"})
        assert r.status_code in (302, 401, 403, 404)
        if r.status_code == 302:
            assert "/login" in r.headers["Location"]
    db.session.expire_all()
    assert db.session.get(Organization, org).primary_address is None
    with pytest.raises(cp.ProvisioningError):
        cp.update_company_details(out["admin"], org, address="x", region="y")
