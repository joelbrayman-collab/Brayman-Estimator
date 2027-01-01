"""SCN-H on the SYNTHETIC seed: the four-trade week (electrical, plumbing, GC, steel) worked through the Office screens' own POSTs
and the technician's phone, with the money asserted at each step, a correction in every trade that has one, and every retry
safe. Each test builds its OWN disposable seed file and removes it afterwards, so tests cannot see each other. Nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import io
import re
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest
from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_change_order_review_workflow import app, client  # noqa: F401,E402
from tests.test_v2_005_second_company_roles import _fresh  # noqa: E402
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401,E402
from tests.service_forms import submit
PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}


def _login(client, app, email):
    from app.models.user import User
    with app.app_context():
        uid = User.query.filter_by(email=email).one().id
    with client.session_transaction() as s:
        s["_user_id"] = str(uid)
        s["_fresh"] = True


class _Fresh:
    """The test keeps one app context open, and flask-login caches the signed-in user in it. Clear that cache before every request
    so each client is really itself (harness only; production opens a new context per request)."""
    def __init__(self, client):
        self.c = client

    def _go(self, method, *a, **k):
        from flask import g
        g.__dict__.pop("_login_user", None)
        return getattr(self.c, method)(*a, **k)

    def get(self, *a, **k): return self._go("get", *a, **k)
    def post(self, *a, **k): return self._go("post", *a, **k)


@pytest.fixture()
def week(tmp_path):
    import v2_field_test_seed as seed
    path = str(tmp_path / "week.db")
    out = seed.build(path)
    app = out["app"]
    office, tech, public = _Fresh(app.test_client()), _Fresh(app.test_client()), _Fresh(app.test_client())
    _login(office.c, app, seed.OFFICE[0])
    _login(tech.c, app, seed.TECH[0])
    ctx = app.app_context()
    ctx.push()
    yield seed, out, app, office, tech, public
    from app import db
    db.session.remove()
    db.engine.dispose()
    ctx.pop()
    seed._reset(path)       # the reset guards still accept exactly this file, and nothing else is touched
    assert not Path(path).exists()


def _today_at(hhmm):
    """A dispatch time on the company's day today, typed the way the Office form takes it (the phone list is today's work).
    The seed books its own call at the moment it is built, and the Office refuses to double-book a technician within two hours of
    another call, so a typed time that falls inside that window is moved to the nearest time today outside it: the same test then
    passes at any hour (it used to fail between about 09:00 and 13:00 for the 11:00 dispatches)."""
    from datetime import datetime, timedelta

    from app.services.local_time import local_now, local_today
    day = local_today()
    hh, mm = (int(x) for x in hhmm.split(":"))
    wanted = datetime(day.year, day.month, day.day, hh, mm)
    now = local_now().replace(tzinfo=None, second=0, microsecond=0)
    margin = timedelta(hours=2, minutes=30)
    if abs(wanted - now) < margin:
        before, after = now - margin, now + margin
        wanted = before if before.date() == day else after
        if wanted.date() != day:  # no room on this side of the day: take the other
            wanted = after if after.date() == day else before
    return f"{day.isoformat()}T{wanted.strftime('%H:%M')}"


def _start_on_phone(tech, call_id):
    """The phone offers 'Start this job' for a dispatched call; press the form the page actually serves."""
    page = lxml_html.fromstring(tech.get("/field/today", headers=PHONE).data)
    mine = page.xpath(f"//form[contains(@action,'/field/service/{call_id}/start')]")
    assert mine, "the phone shows no Start control for this call"
    assert not page.xpath(f"//form[contains(@action,'/field/service/{call_id}/entry/time')]"), "time entry must wait until the job is started"
    form = mine[0]
    data = {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}
    return tech.post(form.get("action"), headers=PHONE, data=data)


def _approve_waiting_entries(office, oid, part_cost="10.00", part_price="15.00"):
    """Approve what the technician entered, using the review forms the call page itself shows (nothing is posted to a hidden URL)."""
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    forms = [f for f in page.xpath("//form") if re.search(r"/entries/\d+/review$", f.get("action") or "")]
    assert forms, "the call page shows nothing to approve"
    for f in forms:
        data = {el.get("name"): el.get("value") or "" for el in f.xpath(".//input[@name]") if el.get("type") not in ("submit", "radio")}
        data["decision"] = "approve"
        if f.xpath(".//input[@name='unit_cost']"):                    # a part is costed and priced by the office when approved
            data["unit_cost"], data["unit_price"] = data.get("unit_cost") or part_cost, data.get("unit_price") or part_price
        _ok(office.post(f.get("action"), data=data))
    return len(forms)


def _press_send(office, qid, *, follow=True):
    """Press the quote page's own send button: the form (destination and delivery count included) exactly as served."""
    page = lxml_html.fromstring(office.get(f"/service/quotes/{qid}").data)
    form = page.xpath("//*[@data-quote-send]//form")[0]
    data = {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}
    return office.post(form.get("action"), data=data, follow_redirects=follow)


def _ok(r):
    assert r.status_code in (200, 302), r.status_code
    return r


def _tech_id(app, seed):
    from app.models.user import User
    return User.query.filter_by(email=seed.TECH[0]).one().id


def test_seed_enables_four_trades_in_one_company_and_keeps_every_reset_guard(week):
    seed, out, app, office, tech, public = week
    from app.models import Client, Project
    from app.models.organization import Organization
    from app.models.user import User
    from app.services import trade_profiles
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    assert {p.key for p in trade_profiles.enabled_profiles(ORG)} == set(seed.WEEK_TRADES)
    assert Organization.query.count() == 1 and sorted(u.email for u in User.query.all()) == sorted((seed.OFFICE[0], seed.TECH[0]))
    assert all(c.email is None or c.email.endswith(seed.SYNTHETIC_EMAIL_SUFFIXES) for c in Client.query.all())
    for url in (f"/service/{out['walk_in_id']}", f"/accounting/projects/{out['gc_project_id']}/invoices/new",
                f"/projects/{out['steel_project_id']}", "/service/quotes"):
        assert office.get(url).status_code == 200, url
    assert out["walk_in"] == "SC-0002"
    # the technician's list is only their own seeded call: the walk-in is not theirs until the office dispatches it
    assert b"No heat in the clinic" in tech.get("/field/today", headers=PHONE).data
    assert b"Burst pipe" not in tech.get("/field/today", headers=PHONE).data


def test_electrical_quote_to_paid_call_with_safe_retries(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.quick_quote import QuickQuote
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.models.service_work_order import ServiceWorkOrder
    qid = QuickQuote.query.filter_by(number=out["quote"]).one().id
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    assert _ok(public.post(f"/service-quote/{cred}/answer", headers=PHONE,
                           data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"})).status_code == 200
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "ACCEPTED"
    # convert twice (a double press): one call
    data = {"assign_to": str(_tech_id(app, seed)), "start": _today_at("09:00"), "confirm_conflict": "1"}  # the seeded call can be booked near 09:00 (clock-dependent)
    _ok(office.post(f"/service/quotes/{qid}/convert", data=data))
    again = office.post(f"/service/quotes/{qid}/convert", data=data, follow_redirects=True)
    assert b"Nothing was made twice" in again.data
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(summary="Replace two outlets").one()
    assert call.pricing_mode is not None and ServiceWorkOrder.query.count() == 3  # the seed's call + walk-in + this one
    # the technician does the work on the phone
    page = tech.get("/field/today", headers=PHONE).data
    assert b"Replace two outlets" in page
    _ok(_start_on_phone(tech, call.id))
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "2", "note": "Outlets", "submission_token": "el-1"}))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    _approve_waiting_entries(office, call.id)
    _ok(office.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(call.id)}))
    first = office.post(f"/service/{call.id}/invoice", data={"tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(call.id)}, follow_redirects=True)
    _ok(office.post(f"/service/{call.id}/invoice", data={"tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state(call.id)}))  # double press
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=call.id).one()
    assert inv.total == D("508.50")                                   # 450.00 + 13% HST
    for tok, amount, method in (("el-p1", "200.00", "CASH"), ("el-p1", "200.00", "CASH"), ("el-p2", "308.50", "E_TRANSFER")):
        _ok(submit(office, f"/service/{call.id}/payments", data={"amount": amount, "method": method, "submission_token": tok}))
    db.session.expire_all()
    assert ServiceJobPayment.query.filter_by(invoice_id=inv.id, status="RECEIVED").count() == 2   # the retried 200.00 counted once
    assert db.session.get(ServiceJobInvoice, inv.id).status == "PAID"
    assert b"closed out" in office.post(f"/service/{call.id}/closeout", data=_state(call.id), follow_redirects=True).data.lower()


def test_plumbing_walk_in_dispatch_wrong_payment_reversed_and_balance_left(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    oid = out["walk_in_id"]
    # the office dispatches it from the call page; the technician then sees it
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    assert page.xpath("//form[contains(@action,'/assign')]"), "the call page offers no dispatch control"
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    assert b"Burst pipe" in tech.get("/field/today", headers=PHONE).data
    _ok(_start_on_phone(tech, oid))
    _ok(tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"hours": "1", "note": "Replaced section", "submission_token": "pl-1"}))
    _ok(tech.post(f"/field/service/{oid}/done", headers=PHONE))
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "FLAT_RATE", "flat_rate": "400", **_state(oid)}))
    _approve_waiting_entries(office, oid)
    _ok(office.post(f"/service/{oid}/customer-approval", data={"approved_by": "Baker", **_state(oid)}))
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert inv.total == D("452.00")                                   # 400.00 + 13% HST
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "452.00", "method": "CHEQUE", "submission_token": "pl-pay1"}))
    db.session.expire_all()
    wrong = ServiceJobPayment.query.filter_by(invoice_id=inv.id).one()
    assert db.session.get(ServiceJobInvoice, inv.id).status == "PAID"
    assert b"Payment reversed" in submit(office, f"/service/{oid}/payments/{wrong.id}/reverse", data={"reason": "Cheque was for 425"}, follow_redirects=True).data
    again = submit(office, f"/service/{oid}/payments/{wrong.id}/reverse", data={"reason": "Cheque was for 425"}, follow_redirects=True)
    assert b"Payment reversed" not in again.data                      # a second press changes nothing
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "425.00", "method": "CHEQUE", "submission_token": "pl-pay2"}))
    db.session.expire_all()
    inv = db.session.get(ServiceJobInvoice, inv.id)
    assert inv.status != "PAID" and D(inv.amount_paid) == D("425.00") and D(inv.total) - D(inv.amount_paid) == D("27.00")
    live = sum((p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv.id, status="RECEIVED")), D("0"))
    assert live == D("425.00")
    # closing with money still owing needs the office to say so
    refused = office.post(f"/service/{oid}/closeout", data=_state(oid), follow_redirects=True)
    assert b"closed out" not in refused.data.lower()
    assert b"closed out" in office.post(f"/service/{oid}/closeout", data={"accept_owing": "1", **_state(oid)}, follow_redirects=True).data.lower()


def test_gc_deposit_twin_and_steel_job_stay_apart_and_service_money_makes_no_project(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models import Project
    from app.models.accounting import CustomerInvoice
    from app.models.customer_payment import CustomerPayment
    projects_before = Project.query.count()
    url = f"/accounting/projects/{out['gc_project_id']}/invoices/new"
    form = {"proposal_id": str(out["gc_proposal_id"]), "kind": "DEPOSIT", "percent": "30", "amount": "", "change_order_id": "", "description": ""}
    r = _ok(office.post(url, data=form))
    _ok(office.post(url, data=form))                                  # pressed twice
    db.session.expire_all()
    inv = CustomerInvoice.query.filter_by(project_id=out["gc_project_id"]).one()
    assert inv.total == D("3988.23") and inv.kind == "DEPOSIT"
    _ok(office.post(f"/accounting/invoices/{inv.id}/sent"))
    pay = {"amount": "1000.00", "method": "CHEQUE", "reference": "2001"}
    _ok(office.post(f"/accounting/invoices/{inv.id}/payments", data=pay))
    twin = office.post(f"/accounting/invoices/{inv.id}/payments", data=pay, follow_redirects=True)
    assert b"just recorded" in twin.data
    db.session.expire_all()
    assert CustomerPayment.query.filter_by(invoice_id=inv.id).count() == 1
    assert D(db.session.get(CustomerInvoice, inv.id).amount_paid) == D("1000.00")
    # a wrong amount is reversed on the screen and entered again
    paid = CustomerPayment.query.filter_by(invoice_id=inv.id).one()
    _ok(office.post(f"/accounting/payments/{paid.id}/reverse", data={"reason": "Entered against the wrong job"}))
    db.session.expire_all()
    assert D(db.session.get(CustomerInvoice, inv.id).amount_paid) == D("0.00")
    _ok(office.post(f"/accounting/invoices/{inv.id}/payments", data={**pay, "amount": "988.23", "reference": "2002"}))
    db.session.expire_all()
    assert D(db.session.get(CustomerInvoice, inv.id).amount_paid) == D("988.23")
    # steel: its own customer, no invoice, nothing from the service calls; service calls made no project
    assert CustomerInvoice.query.filter_by(project_id=out["steel_project_id"]).count() == 0
    assert {i.project_id for i in CustomerInvoice.query.all()} == {out["gc_project_id"]}
    assert Project.query.count() == projects_before


# ------------------------------------------------------------------ SCN-H B: an IMPORTED customer through one service call
IMPORTED = ("Customer,Email,Phone,Street,City,Province,Postal Code\n"
            "Imported Dental,imported@synthetic.test,613-555-0199,12 Import Street,Ottawa,Ontario,k1a0b1\n")


def _options(page, select_name):
    return {(o.text or "").strip(): o.get("value") for o in page.xpath(f"//select[@name='{select_name}']/option")}


def _form_data(form):
    data = {}
    for el in form.xpath(".//input[@name]|.//textarea[@name]"):
        if el.get("type") in ("submit", "checkbox", "radio"):
            continue
        data[el.get("name")] = el.get("value") if el.tag == "input" else (el.text or "")
    return data


def test_imported_customer_is_quoted_accepted_converted_and_worked_without_rekeying(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models import Client
    from app.models.company_admin import ClientContact, ClientLocation
    from app.models.quick_quote import QuickQuote
    from app.models.service_job import ServiceJobInvoice
    from app.models.service_work_order import ServiceWorkOrder
    from app.models.transactional_message import TransactionalMessage

    # 1. Office imports the customer from a spreadsheet: preview, confirm
    r = office.post("/settings/data/customers/import", data={"file": (io.BytesIO(IMPORTED.encode()), "customers.csv")},
                    content_type="multipart/form-data")
    form = lxml_html.fromstring(r.data).xpath("//form[@data-import-confirm]")[0]
    data = _form_data(form)
    data["confirm"] = "yes"
    assert b"Added 1." in office.post(form.get("action"), data=data).data
    imported = Client.query.filter_by(name="Imported Dental").one()
    # nobody typed a service address or a contact: the import made them from what the spreadsheet carried
    site = ClientLocation.query.filter_by(client_id=imported.id).one()
    assert (site.label, site.street_address, site.city, site.postal_code, site.is_service) == ("Main address", "12 Import Street", "Ottawa", "K1A 0B1", True)
    assert ClientContact.query.filter_by(client_id=imported.id).one().email == "imported@synthetic.test"

    # 2. The quote screen offers all of it; press the form as served; a double press is one quote
    page = lxml_html.fromstring(office.get("/service/quotes/new").data)
    clients, sites, contacts = _options(page, "client_id"), _options(page, "location_id"), _options(page, "contact_id")
    cid = clients["Imported Dental"]
    sid = next(v for k, v in sites.items() if "Imported Dental" in k)
    kid = next(v for k, v in contacts.items() if "Imported Dental" in k)
    quote_form = page.xpath("//form[@data-new-quote]")[0]
    data = _form_data(quote_form)
    data.update(client_id=cid, location_id=sid, contact_id=kid, summary="Install two pot lights", tax_percent="13")
    data.update({"line_description": ["Pot light", "Labour"], "line_quantity": ["2", "1"], "line_price": ["50", "100"]})
    _ok(office.post("/service/quotes/new", data=data))
    _ok(office.post("/service/quotes/new", data=data))
    db.session.expire_all()
    quote = QuickQuote.query.filter_by(summary="Install two pot lights").one()
    assert (quote.client_id, quote.location_id, quote.contact_id) == (imported.id, site.id, ClientContact.query.filter_by(client_id=imported.id).one().id)

    # 3. Send (captured, never delivered), the customer accepts on their phone from the link
    sent = _press_send(office, quote.id)
    assert b"Captured, not sent" in sent.data
    link = re.search(rb"/service-quote/[^\s<\"']+", sent.data).group(0).decode()
    msgs = TransactionalMessage.query.filter_by(to_email="imported@synthetic.test").all()
    assert len(msgs) == 1 and msgs[0].status == "LOCAL_CAPTURED"      # addressed from the import, held locally, never delivered
    cred = link.rsplit("/service-quote/", 1)[1]
    assert _ok(public.post(f"/service-quote/{cred}/answer", headers=PHONE, data={"answer": "accept", "agree": "yes", "customer_name": "Imported Dental"})).status_code == 200

    # 4. One call, however many times Convert is pressed; dispatched to the phone with Call and Directions already there
    data = {"assign_to": str(_tech_id(app, seed)), "start": _today_at("14:00")}
    _ok(office.post(f"/service/quotes/{quote.id}/convert", data=data))
    assert b"Nothing was made twice" in office.post(f"/service/quotes/{quote.id}/convert", data=data, follow_redirects=True).data
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(client_id=imported.id).one()
    assert (call.location_id, call.contact_id) == (site.id, quote.contact_id)
    phone = tech.get("/field/today", headers=PHONE).data
    assert b"Install two pot lights" in phone and b"data-service-call-phone" in phone and b"12 Import Street" in phone

    # 5. Worked and billed at the quote's price: 2 x 50 + 100 = 200.00, HST 26.00, 226.00
    _ok(_start_on_phone(tech, call.id))
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Pot lights", "submission_token": "imp-1"}))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    _approve_waiting_entries(office, call.id)
    _ok(office.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Imported Dental", **_state(call.id)}))
    _ok(office.post(f"/service/{call.id}/invoice", data={"tax_percent": "13", "billed_to_email": "imported@synthetic.test", **_state(call.id)}))
    db.session.expire_all()
    assert ServiceJobInvoice.query.filter_by(work_order_id=call.id).one().total == D("226.00")
    assert ServiceWorkOrder.query.filter_by(client_id=imported.id).count() == 1 and QuickQuote.query.filter_by(client_id=imported.id).count() == 1


def test_imported_customer_with_no_address_is_told_plainly_what_is_missing(week):
    seed, out, app, office, tech, public = week
    from app.models import Client
    csv = "name,email\nNo Address Co,noaddr@synthetic.test\n"
    r = office.post("/settings/data/customers/import", data={"file": (io.BytesIO(csv.encode()), "c.csv")}, content_type="multipart/form-data")
    form = lxml_html.fromstring(r.data).xpath("//form[@data-import-confirm]")[0]
    data = _form_data(form)
    data["confirm"] = "yes"
    office.post(form.get("action"), data=data)
    c = Client.query.filter_by(name="No Address Co").one()
    page = lxml_html.fromstring(office.get("/service/quotes/new").data)
    assert not any("No Address Co" in k for k in _options(page, "location_id"))
    post = _form_data(page.xpath("//form[@data-new-quote]")[0])
    post.update(client_id=str(c.id), location_id="", summary="x", line_description=["a"], line_quantity=["1"], line_price=["5"])
    resp = office.post("/service/quotes/new", data=post)
    assert b"add the customer" in resp.data.lower() or b"service addresses" in resp.data.lower()


def test_imported_customer_belongs_to_the_importing_company_only(app, co, client):
    from app.models import Client
    office = co["office"]
    _fresh()
    r = office.post("/settings/data/customers/import", data={"file": (io.BytesIO(IMPORTED.encode()), "c.csv")}, content_type="multipart/form-data")
    form = lxml_html.fromstring(r.data).xpath("//form[@data-import-confirm]")[0]
    data = _form_data(form)
    data["confirm"] = "yes"
    _fresh()
    assert b"Added 1." in office.post(form.get("action"), data=data).data
    _fresh()
    mine = lxml_html.fromstring(office.get("/service/quotes/new").data)
    assert "Imported Dental" in _options(mine, "client_id") and any("Imported Dental" in k for k in _options(mine, "location_id"))
    _fresh()
    theirs = lxml_html.fromstring(client.get("/service/quotes/new").data)   # the default company's owner
    assert "Imported Dental" not in _options(theirs, "client_id") and not any("Imported Dental" in k for k in _options(theirs, "location_id"))
    assert Client.query.filter_by(name="Imported Dental").count() == 1


def test_a_customer_with_only_its_own_email_can_still_be_sent_a_quote(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models import Client
    from app.models.company_admin import ClientLocation
    from app.models.quick_quote import QuickQuote
    from app.models.transactional_message import TransactionalMessage
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    from app.models.user import User
    c = Client(organization_id=ORG, name="Email Only Co", email="emailonly@synthetic.test")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Shop", is_service=True)
    db.session.add(loc)
    db.session.commit()
    q = qq.create(ORG, user=User.query.filter_by(email=seed.OFFICE[0]).one(), client_id=c.id, location_id=loc.id, summary="Swap a breaker",
                  lines=[{"description": "Breaker", "quantity": "1", "unit_price": "90"}], submission_token="eo-1")
    assert b"Captured, not sent" in _press_send(office, q.id).data
    assert [m.status for m in TransactionalMessage.query.filter_by(to_email="emailonly@synthetic.test")] == ["LOCAL_CAPTURED"]


# --------------------------------------------------------------------------- A/B: wrong invoice, payment reversed, voided, re-made
def _profit_text(office, oid):
    """What the call page itself says about profit (the office reads this line), or None when the page shows none."""
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    node = page.xpath("//p[@data-profit]")
    return " ".join(node[0].text_content().split()) if node else None


def _void_form(office, oid):
    page = lxml_html.fromstring(office.get(f"/service/{oid}").data)
    return page.xpath("//form[contains(@action,'/invoice/void')]")


def _a_time_and_materials_call_ready_to_invoice(week):
    """Scenario A's call: the plumbing walk-in on TIME & MATERIALS with 2 approved hours and one part."""
    seed, out, app, office, tech, public = week
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    _ok(tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"hours": "2", "note": "Replaced section", "submission_token": "ab-1"}))
    _ok(tech.post(f"/field/service/{oid}/entry/part", headers=PHONE,
                  data={"description": "Copper elbow", "quantity": "2", "unit_cost": "10.00", "submission_token": "ab-2"}))
    _ok(tech.post(f"/field/service/{oid}/done", headers=PHONE))
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **_state(oid)}))
    _approve_waiting_entries(office, oid)
    _ok(office.post(f"/service/{oid}/customer-approval", data={"approved_by": "Baker", **_state(oid)}))
    return oid


def test_scenario_a_wrong_rate_invoice_is_paid_reversed_voided_remade_and_paid_with_profit_following_the_live_invoice(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    assert _profit_text(office, oid) is None                          # no invoice yet, so no profit is claimed
    # the wrong rate: 100/h typed instead of 125/h
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    wrong = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (wrong.subtotal, wrong.total) == (D("230.00"), D("259.90"))        # 2 h x 100 + 2 parts at 15.00
    before = sj.profit(ORG, oid)
    assert before["state"] in ("OK", "INCOMPLETE") and before["revenue"] == D("230.00")
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "259.90", "method": "CHEQUE", "submission_token": "ab-p1"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, wrong.id).status == "PAID"
    assert not _void_form(office, oid), "a paid invoice must not offer Void; the payment is reversed first"
    paid_profit = sj.profit(ORG, oid)
    # reverse the payment from the call page
    pay = ServiceJobPayment.query.filter_by(invoice_id=wrong.id).one()
    _ok(submit(office, f"/service/{oid}/payments/{pay.id}/reverse", data={"reason": "Wrong rate on the invoice"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, wrong.id).status != "PAID" and D(db.session.get(ServiceJobInvoice, wrong.id).amount_paid) == D("0.00")
    after_reversal = sj.profit(ORG, oid)
    assert {k: after_reversal.get(k) for k in ("revenue", "profit", "labour_cost", "parts_cost")} == \
           {k: paid_profit.get(k) for k in ("revenue", "profit", "labour_cost", "parts_cost")}, "reversing a payment must not move profit"
    # THE SCREEN must now let the office void it (there are no live payments left)
    assert _void_form(office, oid), "after the payment is reversed the call page offers no way to void the wrong invoice"
    _ok(submit(office, f"/service/{oid}/invoice/void", data={"reason": "Wrong rate"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, wrong.id).status == "VOID"
    assert sj.profit(ORG, oid)["state"] == "NO_INVOICE" and _profit_text(office, oid) is None
    # re-make it at the right rate; the same page offers the form again
    _ok(submit(office, f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "125", "billed_to_email": "bakery@synthetic.test"}))
    db.session.expire_all()
    live = ServiceJobInvoice.query.filter(ServiceJobInvoice.work_order_id == oid, ServiceJobInvoice.status != "VOID").one()
    assert live.id != wrong.id and live.subtotal == D("280.00") and live.total == D("316.40")
    assert ServiceJobInvoice.query.filter_by(work_order_id=oid).count() == 2          # the voided one stays as the record
    fixed = sj.profit(ORG, oid)
    assert fixed["revenue"] == D("280.00") and fixed["parts_cost"] == before["parts_cost"] and fixed.get("labour_cost") == before.get("labour_cost")
    assert (fixed["state"], fixed["labour_cost"], fixed["parts_cost"], fixed["profit"]) == ("OK", D("62.40"), D("20.00"), D("197.60"))
    assert _profit_text(office, oid).startswith("Profit $197.60 on $280.00 (labour $62.40, parts $20.00)")
    # the wrong invoice showed the lower profit (230.00 - 82.50), so the correction visibly raised it by the 50.00 rate difference
    assert before["state"] == "OK" and before["profit"] == D("147.60")
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "316.40", "method": "CHEQUE", "submission_token": "ab-p2"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, live.id).status == "PAID"
    assert sj.profit(ORG, oid)["revenue"] == D("280.00")                              # paying changes cash, not profit
    # the reversed payment stays in the record, marked reversed
    assert ServiceJobPayment.query.filter_by(invoice_id=wrong.id, status="REVERSED").count() == 1


def _imported_customer_call_ready_to_invoice(week):
    """Scenario B's call: customer imported from a spreadsheet, quoted, accepted, converted, worked and approved (nothing rekeyed)."""
    seed, out, app, office, tech, public = week
    from app import db
    from app.models import Client
    from app.models.company_admin import ClientContact
    from app.models.quick_quote import QuickQuote
    from app.models.service_work_order import ServiceWorkOrder
    r = office.post("/settings/data/customers/import", data={"file": (io.BytesIO(IMPORTED.encode()), "customers.csv")}, content_type="multipart/form-data")
    form = lxml_html.fromstring(r.data).xpath("//form[@data-import-confirm]")[0]
    data = _form_data(form)
    data["confirm"] = "yes"
    assert b"Added 1." in office.post(form.get("action"), data=data).data
    imported = Client.query.filter_by(name="Imported Dental").one()
    page = lxml_html.fromstring(office.get("/service/quotes/new").data)
    sid = next(v for k, v in _options(page, "location_id").items() if "Imported Dental" in k)
    kid = next(v for k, v in _options(page, "contact_id").items() if "Imported Dental" in k)
    data = _form_data(page.xpath("//form[@data-new-quote]")[0])
    data.update(client_id=_options(page, "client_id")["Imported Dental"], location_id=sid, contact_id=kid, summary="Install two pot lights", tax_percent="13")
    data.update({"line_description": ["Pot light", "Labour"], "line_quantity": ["2", "1"], "line_price": ["50", "100"]})
    _ok(office.post("/service/quotes/new", data=data))
    db.session.expire_all()
    quote = QuickQuote.query.filter_by(summary="Install two pot lights").one()
    sent = _press_send(office, quote.id)
    cred = re.search(rb"/service-quote/[^\s<\"']+", sent.data).group(0).decode().rsplit("/service-quote/", 1)[1]
    _ok(public.post(f"/service-quote/{cred}/answer", headers=PHONE, data={"answer": "accept", "agree": "yes", "customer_name": "Imported Dental"}))
    _ok(office.post(f"/service/quotes/{quote.id}/convert", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("14:00")}))
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(client_id=imported.id).one()
    _ok(_start_on_phone(tech, call.id))
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "1.5", "note": "Pot lights", "submission_token": "impb-1"}))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    _approve_waiting_entries(office, call.id)
    _ok(office.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Imported Dental", **_state(call.id)}))
    return call.id


def test_scenario_b_quoted_call_with_wrong_tax_is_paid_reversed_voided_remade_and_profit_stays_on_the_live_invoice(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    oid = _imported_customer_call_ready_to_invoice(week)
    assert _profit_text(office, oid) is None
    # HST typed as 5 instead of 13: 200.00 + 10.00 = 210.00
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "5", "billed_to_email": "imported@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    wrong = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (wrong.subtotal, wrong.total) == (D("200.00"), D("210.00"))
    first = sj.profit(ORG, oid)
    assert first["state"] == "OK" and first["revenue"] == D("200.00") and first["labour_cost"] == D("46.80") and first["profit"] == D("153.20")
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "210.00", "method": "E_TRANSFER", "submission_token": "bb-p1"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, wrong.id).status == "PAID" and not _void_form(office, oid)
    paid = ServiceJobPayment.query.filter_by(invoice_id=wrong.id).one()
    _ok(submit(office, f"/service/{oid}/payments/{paid.id}/reverse", data={"reason": "HST was 5, should be 13"}))
    db.session.expire_all()
    assert D(db.session.get(ServiceJobInvoice, wrong.id).amount_paid) == D("0.00")
    reversed_profit = sj.profit(ORG, oid)
    assert (reversed_profit["revenue"], reversed_profit["profit"]) == (first["revenue"], first["profit"])   # tax and cash never touch profit
    assert _profit_text(office, oid).startswith("Profit $153.20 on $200.00")
    assert _void_form(office, oid)
    _ok(submit(office, f"/service/{oid}/invoice/void", data={"reason": "Wrong HST"}))
    db.session.expire_all()
    assert sj.profit(ORG, oid)["state"] == "NO_INVOICE" and _profit_text(office, oid) is None
    _ok(submit(office, f"/service/{oid}/invoice", data={"tax_percent": "13", "billed_to_email": "imported@synthetic.test"}))
    db.session.expire_all()
    live = ServiceJobInvoice.query.filter(ServiceJobInvoice.work_order_id == oid, ServiceJobInvoice.status != "VOID").one()
    assert (live.subtotal, live.tax_amount, live.total) == (D("200.00"), D("26.00"), D("226.00"))
    again = sj.profit(ORG, oid)
    assert (again["revenue"], again["profit"]) == (D("200.00"), D("153.20"))                                 # same revenue: only the tax was wrong
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "226.00", "method": "E_TRANSFER", "submission_token": "bb-p2"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobInvoice, live.id).status == "PAID"
    assert ServiceJobInvoice.query.filter_by(work_order_id=oid).count() == 2
    assert b"closed out" in office.post(f"/service/{oid}/closeout", data=_state(oid), follow_redirects=True).data.lower()
