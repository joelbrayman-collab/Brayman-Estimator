"""What an address is used for, on the served Contacts and sites page: Service, Billing only, or Billing and service, as visible
choices; each saved correctly; the service eligibility on quotes and calls follows; a correction is safe (refused while open work
uses the address); only the company's office users may change it; nothing crosses companies. Zero skips."""
from __future__ import annotations

import pytest
from lxml import html as lxml_html

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.services import quick_quotes as qq, service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_001_company_provisioning import _fresh, owner  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for
from tests.test_v2_new_company_service_setup import newco  # noqa: F401
from tests.test_v2_field_week_from_seed import _form_data, _options

pytestmark = pytest.mark.no_office_auth


def _page(c, cid):
    _fresh()
    r = c.get(f"/clients/{cid}/contacts-sites")
    assert r.status_code == 200
    return lxml_html.fromstring(r.data)


def _add_site(c, cid, label, use):
    page = _page(c, cid)
    form = page.xpath("//form[@data-add-site]")[0]
    data = _form_data(form)
    data.update(label=label, street_address="1 Test Rd", city="Ottawa")
    if use is not None:
        data["use"] = use
    _fresh()
    return c.post(form.get("action"), data=data, follow_redirects=True)


def _customer(org, name="Site Test Co"):
    c = Client(organization_id=org, name=name, email=f"{name.split()[0].lower()}@example.invalid")
    db.session.add(c)
    db.session.commit()
    return c


def _loc(org, cid, label):
    return ClientLocation.query.filter_by(organization_id=org, client_id=cid, label=label).one()


def test_the_page_offers_service_billing_only_and_both_and_each_choice_is_saved(newco):
    org, admin = newco["org"], newco["admin"]
    c = _customer(org)
    radios = _page(admin, c.id).xpath("//form[@data-add-site]//input[@name='use']")
    assert [r.get("value") for r in radios] == ["service", "billing", "both"] and radios[0].get("checked") is not None   # service is the visible default
    for label, use, flags in (("Shop", "service", (False, True)), ("Head office", "billing", (True, False)), ("Depot", "both", (True, True))):
        assert b"Site added." in _add_site(admin, c.id, label, use).data
        loc = _loc(org, c.id, label)
        assert (loc.is_billing, loc.is_service) == flags
    table = {r.get("data-site"): r.xpath(".//*[@data-site-use]")[0].get("data-site-use") for r in _page(admin, c.id).xpath("//tr[@data-site]")}
    assert sorted(table.values()) == ["billing", "both", "service"]
    # a made-up choice saves nothing
    r = _add_site(admin, c.id, "Bogus", "everything")
    assert b"Choose what this address is used for" in r.data and ClientLocation.query.filter_by(client_id=c.id, label="Bogus").count() == 0


def test_service_eligibility_follows_the_choice_on_the_quote_and_call_screens(newco):
    org, admin, user = newco["org"], newco["admin"], newco["admin_user"]
    c = _customer(org)
    for label, use in (("Shop", "service"), ("Head office", "billing"), ("Depot", "both")):
        _add_site(admin, c.id, label, use)
    _fresh()
    page = lxml_html.fromstring(admin.get("/service/quotes/new").data)
    offered = " ".join(_options(page, "location_id"))
    assert "Shop" in offered and "Depot" in offered and "Head office" not in offered
    bill = _loc(org, c.id, "Head office")
    for make in (lambda: qq.create(org, user=user, client_id=c.id, location_id=bill.id, summary="x",
                                    lines=[{"description": "x", "quantity": "1", "unit_price": "1"}], submission_token="su-1"),
                 lambda: sw.create(org, user=user, client_id=c.id, location_id=bill.id, summary="x")):
        with pytest.raises(sw.ServiceError) as e:
            make()
        assert "Contacts and sites" in str(e.value) and "Work is done here" not in str(e.value)   # points at a screen that exists
    assert qq.create(org, user=user, client_id=c.id, location_id=_loc(org, c.id, "Depot").id, summary="ok",
                     lines=[{"description": "x", "quantity": "1", "unit_price": "1"}], submission_token="su-2").id


def test_a_correction_through_the_served_form_is_safe(newco):
    org, admin, user = newco["org"], newco["admin"], newco["admin_user"]
    c = _customer(org)
    _add_site(admin, c.id, "Head office", "billing")
    _add_site(admin, c.id, "Shop", "service")
    bill, shop = _loc(org, c.id, "Head office"), _loc(org, c.id, "Shop")

    def change(loc, use):
        form = _page(admin, c.id).xpath(f"//tr[@data-site='{loc.id}']//form[@data-change-site-use]")[0]
        data = _form_data(form)
        data["use"] = use
        _fresh()
        db.session.expire_all()
        return admin.post(form.get("action"), data=data, follow_redirects=True)

    # the billing-only address was a mistake: make it service as well, and it is offered
    assert b"Address use changed." in change(bill, "both").data
    db.session.expire_all()
    assert (bill.is_billing, bill.is_service) == (True, True)
    # open quote on the shop: it cannot be turned into billing-only under the quote
    q = qq.create(org, user=user, client_id=c.id, location_id=shop.id, summary="Open quote",
                  lines=[{"description": "x", "quantity": "1", "unit_price": "1"}], submission_token="su-3")
    refused = change(shop, "billing")
    assert b"still using this as its service address" in refused.data
    db.session.expire_all()
    assert (shop.is_billing, shop.is_service) == (False, True)
    # once that work is finished (declined), the correction is allowed
    qq.record_decline(org, q.id, user=user, reason="not going ahead")
    assert b"Address use changed." in change(shop, "billing").data
    db.session.expire_all()
    assert (shop.is_billing, shop.is_service) == (True, False)
    # an unfinished call also holds it
    call = sw.create(org, user=user, client_id=c.id, location_id=bill.id, summary="Open call")
    assert b"still using this" in change(bill, "billing").data
    db.session.expire_all()
    assert bill.is_service is True and call.location_id == bill.id
    assert b"Address use changed." in change(bill, "service").data      # keeping it a service address is always fine


def test_only_the_companys_office_can_change_it_and_no_other_company_can(newco, owner):
    org, admin, app = newco["org"], newco["admin"], newco["app"]
    c = _customer(org)
    _add_site(admin, c.id, "Shop", "service")
    shop = _loc(org, c.id, "Shop")
    field = _client_for(app, _add(admin, "Finn Field (synthetic)", "finn@example.invalid", True))
    for who in (field, app.test_client()):
        for url, data in ((f"/clients/{c.id}/sites", {"label": "Evil", "use": "billing"}), (f"/clients/{c.id}/sites/{shop.id}/use", {"use": "billing"})):
            _fresh()
            r = who.post(url, data=data)
            assert r.status_code in (302, 401, 403, 404) and "/clients/" not in (r.headers.get("Location") or "")
    db.session.expire_all()
    assert (shop.is_billing, shop.is_service) == (False, True) and ClientLocation.query.filter_by(client_id=c.id, label="Evil").count() == 0
    # another company's office cannot reach this company's customer or site, and this company cannot reach theirs
    other = _customer(ORG, "Other Company Co")
    db.session.add(ClientLocation(organization_id=ORG, client_id=other.id, label="Their shop", is_service=True))
    db.session.commit()
    theirs = _loc(ORG, other.id, "Their shop")
    _fresh()
    assert admin.get(f"/clients/{other.id}/contacts-sites").status_code == 404
    _fresh()
    assert admin.post(f"/clients/{other.id}/sites/{theirs.id}/use", data={"use": "billing"}).status_code == 404
    _fresh()
    assert admin.post(f"/clients/{c.id}/sites/{theirs.id}/use", data={"use": "billing"}, follow_redirects=True).status_code in (200, 400)   # their site id under our customer: not found
    db.session.expire_all()
    assert (theirs.is_billing, theirs.is_service) == (False, True)


def test_setup_and_training_name_the_actions_that_are_on_the_screen(newco):
    from app.services import onboarding
    from app.training import v2_service_lessons
    import inspect
    text = inspect.getsource(onboarding) + inspect.getsource(v2_service_lessons)
    assert "Settings → Import customers" not in text and "Work is done here" not in text and "Email to customer" not in text
    assert "Customers → Import or export from a spreadsheet" in text and "Contacts and sites" in text
    # and those words really are on the screens they point to
    _fresh()
    assert b"Import or export from a spreadsheet" in newco["admin"].get("/clients/").data


def test_invalid_names_preserve_the_intended_site_use_and_main_contact(newco):
    c = _customer(newco["org"])
    admin = newco["admin"]
    for use in ("billing", "both"):
        response = _add_site(admin, c.id, "   ", use)
        assert response.status_code == 400
        page = lxml_html.fromstring(response.data)
        assert page.xpath("//form[@data-add-site]//input[@name='use' and @checked]/@value") == [use]
    form = _page(admin, c.id).xpath("//form[@data-add-contact]")[0]
    response = admin.post(form.get("action"), data={"name": "  ", "is_primary": "yes"})
    assert response.status_code == 400
    assert lxml_html.fromstring(response.data).xpath("//input[@name='is_primary' and @checked]")
