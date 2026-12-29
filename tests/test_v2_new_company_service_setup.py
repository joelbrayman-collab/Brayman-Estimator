"""SCN-D end to end for a NEWLY PROVISIONED service company, through the screens its own people use: setup progress, people and a
dated labour rate, customers and pricebook from CSV, then a first quote -> one mobile call -> invoice with NO Project anywhere.
Also: a billing-only address is not a service address (setup progress AND the quote/call site choice), the construction path and
role limits are unchanged, and the first company never sees any of it. Synthetic, local, captured email only. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import io
import re
from datetime import date
from decimal import Decimal as D

import pytest
from lxml import html as lxml_html

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientContact, ClientLocation
from app.models.quick_quote import QuickQuote
from app.models.service_job import ServiceJobInvoice
from app.models.service_work_order import ServiceWorkOrder
from app.models.user import User
from app.services import company_provisioning as cp, onboarding, service_job as sj
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_001_company_provisioning import _fresh, owner  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for
from tests.test_v2_field_week_from_seed import PHONE, _form_data, _options, _press_send, _today_at
from tests.service_forms import submit

pytestmark = pytest.mark.no_office_auth

CUSTOMERS = "name,email,address,city,postal_code,contact_name\nPine Dental,pine@example.invalid,5 Pine Rd,Ottawa,K1A 0B1,Dr. Pine\n"
PRICEBOOK = "Code,Name,Category,Unit,Cost,Markup\nOUT-1,Duplex outlet,Material,ea,4.50,40\n"


@pytest.fixture()
def newco(app, owner):
    out = cp.provision_company(owner, legal_name="Bright Electric Ltd (synthetic)", display_name="Bright Electric",
                               admin_name="Bea Admin", admin_email="bea@example.invalid", trade_key="electrical",
                               region="Ottawa", address="1 Volt St, Ottawa ON")
    db.session.commit()
    org = out["organization"].id
    admin = _client_for(app, out["admin"])
    return {"org": org, "admin": admin, "admin_user": out["admin"], "app": app}


def _steps(org):
    return {s["key"]: s["done"] for s in cp.setup_progress(org)}


def _upload(c, kind, text):
    _fresh()
    r = c.post(f"/settings/data/{kind}/import", data={"file": (io.BytesIO(text.encode()), f"{kind}.csv")}, content_type="multipart/form-data")
    form = lxml_html.fromstring(r.data).xpath("//form[@data-import-confirm]")[0]
    data = _form_data(form)
    data["confirm"] = "yes"
    _fresh()
    return c.post(form.get("action"), data=data)


def test_a_billing_only_address_does_not_finish_the_service_address_step_or_become_a_site(newco):
    org, admin = newco["org"], newco["admin"]
    c = Client(organization_id=org, name="Bill Only Co", email="bill@example.invalid")
    db.session.add(c)
    db.session.flush()
    bill = ClientLocation(organization_id=org, client_id=c.id, label="Head office", is_billing=True, is_service=False)
    db.session.add(bill)
    db.session.commit()
    steps = _steps(org)
    assert steps["customer"] and steps["address"] is False                       # an invoice address is not where work happens
    _fresh()
    page = lxml_html.fromstring(admin.get("/service/quotes/new").data)
    assert "Head office" not in " ".join(_options(page, "location_id"))        # not offered as a site
    from app.services import quick_quotes as qq, service_work_orders as sw
    with pytest.raises(sw.ServiceError, match="billing address only"):
        qq.create(org, user=newco["admin_user"], client_id=c.id, location_id=bill.id, summary="x",
                  lines=[{"description": "x", "quantity": "1", "unit_price": "1"}], submission_token="bo-1")
    with pytest.raises(sw.ServiceError, match="billing address only"):
        sw.create(org, user=newco["admin_user"], client_id=c.id, location_id=bill.id, summary="x")
    # a real service address finishes the step
    db.session.add(ClientLocation(organization_id=org, client_id=c.id, label="Shop", is_service=True))
    db.session.commit()
    assert _steps(org)["address"] is True
    # an inactive service address does not count
    for loc in ClientLocation.query.filter_by(organization_id=org, is_service=True):
        loc.is_active = False
    db.session.commit()
    assert _steps(org)["address"] is False


def test_new_company_goes_from_setup_to_a_paid_mobile_call_with_no_project(newco):
    app, org, admin = newco["app"], newco["org"], newco["admin"]
    before = _steps(org)
    assert (before["company"], before["trade"], before["team"], before["customer"], before["address"]) == (True, True, False, False, False)
    _fresh()
    assert admin.get("/getting-started").status_code == 200
    # people: one office user, one field-only crew member (their own sign-ins)
    _add(admin, "Ola Office (synthetic)", "ola@example.invalid", False)
    tech = _add(admin, "Finn Field (synthetic)", "finn@example.invalid", True)
    assert _steps(org)["team"] is True
    # crew member's cost profile with a DATED rate, then link to the person who signs in (the office screens)
    _fresh()
    r = admin.post("/settings/people/employees/new", data={"full_name": "Finn Field", "mobile_number": "613-555-0101", "hourly_wage": "26", "wsib_rate_per_100": ""}, follow_redirects=True)
    assert r.status_code == 200 and b"Loaded labour rate" in r.data
    from app.models.person import OrganizationPerson
    person = OrganizationPerson.query.filter_by(organization_id=org, full_name="Finn Field").one()
    _fresh()
    assert admin.post(f"/settings/people/employees/{person.id}/user-link", data={"user_id": str(tech.id)}, follow_redirects=True).status_code == 200
    _fresh()
    r = admin.post(f"/settings/people/employees/{person.id}", data={"hourly_wage": "30", "effective_from": "2027-01-15", "reason": "Raise"}, follow_redirects=True)
    assert b"Cost profile saved" in r.data
    from app.services.employee_rates import loaded_rate_on
    assert loaded_rate_on(person.id, date(2027, 1, 14)).loaded_rate < loaded_rate_on(person.id, date(2027, 1, 15)).loaded_rate   # dated: the raise is not backdated
    # customers and pricebook from CSV: a service address and contact are made, and the setup steps move
    assert b"Added 1." in _upload(admin, "customers", CUSTOMERS).data
    assert b"Added 1." in _upload(admin, "pricebook", PRICEBOOK).data
    assert (_steps(org)["customer"], _steps(org)["address"]) == (True, True)
    assert not Project.query.filter_by(organization_id=org).count()
    # the Getting-started checklist agrees: a customer with no Project is still "customers"
    assert onboarding._customers(org, newco["admin_user"]) is False                     # no quote or call yet
    # first quote on the quote screen, sent (captured), accepted by the office, converted to one call for the phone
    client = Client.query.filter_by(organization_id=org, name="Pine Dental").one()
    _fresh()
    page = lxml_html.fromstring(admin.get("/service/quotes/new").data)
    data = _form_data(page.xpath("//form[@data-new-quote]")[0])
    data.update(client_id=_options(page, "client_id")["Pine Dental"], summary="Two outlets", tax_percent="13",
                location_id=next(v for k, v in _options(page, "location_id").items() if "Pine Dental" in k),
                contact_id=next(v for k, v in _options(page, "contact_id").items() if "Pine Dental" in k))
    data.update({"line_description": ["Outlet", "Labour"], "line_quantity": ["2", "1"], "line_price": ["20", "110"]})
    _fresh()
    assert admin.post("/service/quotes/new", data=data).status_code == 302
    quote = QuickQuote.query.filter_by(organization_id=org).one()
    assert onboarding._customers(org, newco["admin_user"]) is True                       # service path counts; still no Project
    assert not Project.query.filter_by(organization_id=org).count()
    _fresh()
    sent = _press_send(admin, quote.id)
    assert b"Captured, not sent" in sent.data
    _fresh()
    assert __import__("tests.quote_form_support", fromlist=["x"]).accept(admin, quote.id, "Dr. Pine", "phone", follow_redirects=True).status_code == 200
    _fresh()
    assert admin.post(f"/service/quotes/{quote.id}/convert", data={"assign_to": str(tech.id), "start": _today_at("10:00")}).status_code == 302
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(organization_id=org).one()
    assert call.client_id == client.id and not Project.query.filter_by(organization_id=org).count()
    # the crew member's phone: sees only this company's call, can start and enter time, never sees pages that carry money
    fc = _client_for(app, tech)
    _fresh()
    today = fc.get("/field/today", headers=PHONE)
    assert b"Two outlets" in today.data and b"Pine Dental" in today.data
    form = lxml_html.fromstring(today.data).xpath(f"//form[contains(@action,'/field/service/{call.id}/start')]")[0]
    _fresh()
    assert fc.post(form.get("action"), headers=PHONE, data={el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}).status_code in (200, 302)
    _fresh()
    assert fc.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "2", "note": "Outlets", "submission_token": "nc-1"}).status_code in (200, 302)
    _fresh()
    assert fc.post(f"/field/service/{call.id}/done", headers=PHONE).status_code in (200, 302)
    for url in (f"/service/{call.id}", "/settings/data/customers/import", "/settings/people/employees", "/accounting/"):
        _fresh()
        r = fc.get(url)
        assert r.status_code in (302, 403, 404) and "/settings/data" not in (r.headers.get("Location") or ""), url
    # the office approves, invoices at the quote's price, takes payment, reads profit at the dated rate
    _fresh()
    page = lxml_html.fromstring(admin.get(f"/service/{call.id}").data)
    for f in [f for f in page.xpath("//form") if re.search(r"/entries/\d+/review$", f.get("action") or "")]:
        d = {el.get("name"): el.get("value") or "" for el in f.xpath(".//input[@name]") if el.get("type") not in ("submit", "radio")}
        d["decision"] = "approve"
        _fresh(); admin.post(f.get("action"), data=d)
    _fresh(); admin.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Dr. Pine", **_state(call.id)})
    _fresh(); admin.post(f"/service/{call.id}/invoice", data={"tax_percent": "13", "billed_to_email": "pine@example.invalid", **_state(call.id)})
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=call.id).one()
    assert (inv.subtotal, inv.total) == (D("150.00"), D("169.50"))                         # 2 x 20 + 110, plus HST
    p = sj.profit(org, call.id)
    assert p["state"] == "OK" and p["revenue"] == D("150.00") and p["labour_cost"] > 0
    _fresh(); submit(admin, f"/service/{call.id}/payments", data={"amount": "169.50", "method": "E_TRANSFER", "submission_token": "nc-p"})
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, inv.id).status == "PAID"
    assert not Project.query.filter_by(organization_id=org).count()
    # isolation: nothing of this reached the first company
    assert Client.query.filter_by(organization_id=ORG, name="Pine Dental").count() == 0
    assert ServiceWorkOrder.query.filter_by(organization_id=ORG).count() == 0 and QuickQuote.query.filter_by(organization_id=ORG).count() == 0


def test_the_construction_path_still_marks_customers_done_with_a_project(newco):
    org = newco["org"]
    assert onboarding._customers(org, newco["admin_user"]) is False
    c = Client(organization_id=org, name="Hill Family (synthetic)")
    db.session.add(c)
    db.session.flush()
    assert onboarding._customers(org, newco["admin_user"]) is False                      # a customer alone is not enough
    db.session.add(Project(name="Addition", client_id=c.id, organization_id=org, status="Active", address="2 Lane"))
    db.session.commit()
    assert onboarding._customers(org, newco["admin_user"]) is True
    other = Client(organization_id=ORG, name="Other company customer")
    db.session.add(other)
    db.session.commit()
    assert onboarding._customers("ORG-NOPE", newco["admin_user"]) is False             # counted per company only
