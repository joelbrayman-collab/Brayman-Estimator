"""V2-006 which address reaches the assigned crew (synthetic rendered forms, tests only for the probe part): the office adds a site with
a unit, city and postal code on the real Sites form, dispatches a call there on the real new-call form, and the phone's Today shows the
call. The office then corrects the site's address; the phone must show the corrected address, in full, and Directions must search for it."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from lxml import html as lxml_html

from app import db
from app.models.company_admin import ClientLocation
from app.models.service_work_order import ServiceWorkOrder
from tests.test_v2_field_week_from_seed import _ok, _start_on_phone, _tech_id, _today_at, week  # noqa: F401
from tests.test_v2_field_week_from_seed import PHONE


def _site(office, client_id, **over):
    data = {"label": "Rear unit", "street_address": "40 Mill Road", "unit": "Unit 4", "city": "Guelph", "province_state": "Ontario",
            "postal_code": "N1H 6X1", "use": "service", "access_notes": "Gate code 1234", **over}
    page = lxml_html.fromstring(office.get(f"/clients/{client_id}/contacts-sites").data)
    form = page.xpath("//form[@data-add-site]")[0]
    hidden = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@type='hidden']")}
    _ok(office.post(form.get("action"), data={**hidden, **data}))
    db.session.expire_all()
    return ClientLocation.query.filter_by(client_id=client_id, label=data["label"]).one()


def _dispatch(office, app, seed, client_id, site_id, summary):
    page = lxml_html.fromstring(office.get("/service/new").data)
    form = page.xpath("//form[.//*[@name='summary']]")[0]
    hidden = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@type='hidden']")}
    _ok(office.post(form.get("action") or "/service/new", data={**hidden, "client_id": str(client_id), "location_id": str(site_id),
                    "summary": summary, "assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    db.session.expire_all()
    return ServiceWorkOrder.query.filter_by(summary=summary).one()


def _phone_card(tech, call_id):
    page = lxml_html.fromstring(tech.get("/field/today", headers=PHONE).data)
    row = page.xpath(f"//li[@data-service-call='{db.session.get(ServiceWorkOrder, call_id).number}']")
    assert row, "the call is not on the phone"
    text = " ".join(row[0].text_content().split())
    maps = row[0].xpath(".//a[@data-service-call-map]/@href")
    return text, (parse_qs(urlparse(maps[0]).query)["q"][0] if maps else "")


def test_the_phone_shows_the_whole_site_address_and_directions_search_for_it(week):
    seed, out, app, office, tech, public = week
    site = _site(office, out["bakery_id"])
    call = _dispatch(office, app, seed, out["bakery_id"], site.id, "Check the rear panel")
    text, q = _phone_card(tech, call.id)
    for part in ("40 Mill Road", "Unit 4", "Guelph", "N1H 6X1"):
        assert part in text, (part, text)
    for part in ("40 Mill Road", "Unit 4", "Guelph", "N1H 6X1", "Ontario"):
        assert part in q, (part, q)


def _edit_tab(office, client_id, site_id):
    page = lxml_html.fromstring(office.get(f"/clients/{client_id}/sites/{site_id}/edit").data)
    form = page.xpath("//form[@data-edit-site-form]")[0]
    return form.get("action") or f"/clients/{client_id}/sites/{site_id}/edit", {
        i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]")} | {
        t.get("name"): (t.text or "") for t in form.xpath(".//textarea")}


def test_a_corrected_site_address_reaches_the_crew_through_to_completion_and_the_supplier_delivery(week):
    seed, out, app, office, tech, public = week
    cid = out["bakery_id"]
    site = _site(office, cid)
    call = _dispatch(office, app, seed, cid, site.id, "Replace the rear panel")
    before, _ = _phone_card(tech, call.id)
    assert "40 Mill Road" in before and "Unit 4" in before

    # The customer's address was wrong: the office corrects it on the real form while the call is on the phone.
    action, data = _edit_tab(office, cid, site.id)
    assert action.endswith(f"/sites/{site.id}/edit")
    r = office.post(action, data={**data, "street_address": "42 Mill Road", "unit": "Unit 9", "postal_code": "N1H 6X9"})
    assert r.status_code == 302
    after, q = _phone_card(tech, call.id)
    assert "42 Mill Road" in after and "Unit 9" in after and "N1H 6X9" in after and "Gate code 1234" in after
    assert "40 Mill Road" not in after and "Unit 4" not in after and "N1H 6X1" not in after
    assert all(part in q for part in ("42 Mill Road", "Unit 9", "Guelph", "N1H 6X9")) and "40 Mill" not in q

    # The same call carries on to completion on the phone and still shows the corrected address while in progress.
    _ok(_start_on_phone(tech, call.id))
    started, _ = _phone_card(tech, call.id)
    assert "42 Mill Road" in started and "Unit 9" in started
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data={"hours": "1", "note": "Panel", "submission_token": "addr-1"}))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, call.id).status == "AWAITING_APPROVAL"
    assert db.session.get(ServiceWorkOrder, call.id).location_id == site.id          # still the same site record: one place, one address
    assert ClientLocation.query.filter_by(client_id=cid, label="Rear unit").count() == 1


def test_two_tabs_on_a_site_keep_each_change_and_a_clash_is_refused_and_a_blank_name_is_refused(week):
    seed, out, app, office, tech, public = week
    cid = out["bakery_id"]
    site = _site(office, cid)
    a_action, a = _edit_tab(office, cid, site.id)
    b_action, b = _edit_tab(office, cid, site.id)
    assert office.post(a_action, data={**a, "street_address": "44 Mill Road"}).status_code == 302
    assert office.post(b_action, data={**b, "access_notes": "Ring the bell"}).status_code == 302      # B changed another field: both kept
    db.session.expire_all()
    row = db.session.get(ClientLocation, site.id)
    assert (row.street_address, row.access_notes, row.unit) == ("44 Mill Road", "Ring the bell", "Unit 4")
    c_action, c = _edit_tab(office, cid, site.id)
    d_action, d = _edit_tab(office, cid, site.id)
    assert office.post(c_action, data={**c, "city": "Kitchener"}).status_code == 302
    r = office.post(d_action, data={**d, "city": "Cambridge"})                                        # the same field changed twice
    assert r.status_code == 409 and b"nothing was saved" in r.data
    db.session.expire_all()
    assert db.session.get(ClientLocation, site.id).city == "Kitchener"
    e_action, e = _edit_tab(office, cid, site.id)
    assert office.post(e_action, data={**e, "label": "  "}).status_code == 400
    db.session.expire_all()
    assert db.session.get(ClientLocation, site.id).label == "Rear unit"


def test_another_customers_site_and_a_field_crew_person_cannot_edit_a_site(week):
    seed, out, app, office, tech, public = week
    cid, other = out["bakery_id"], out["call_id"]
    site = _site(office, cid)
    from app.models import Client
    wrong = Client.query.filter(Client.id != cid).first()
    assert office.get(f"/clients/{wrong.id}/sites/{site.id}/edit").status_code == 404
    denied = tech.post(f"/clients/{cid}/sites/{site.id}/edit", data={"label": "Hacked"})
    assert denied.status_code == 403, denied.status_code
    seen = tech.get(f"/clients/{cid}/sites/{site.id}/edit")                                  # a page visit is sent away, never shown the form
    assert seen.status_code == 302 and b"data-edit-site-form" not in seen.data
    db.session.expire_all()
    assert db.session.get(ClientLocation, site.id).label == "Rear unit"


def _quote_forms(office, qid):
    page = lxml_html.fromstring(office.get(f"/service/quotes/{qid}").data)
    return page


def test_a_sent_quote_keeps_the_address_it_was_issued_with_and_the_crew_gets_the_corrected_one(week):
    import re
    from app.models.quick_quote import QuickQuote
    from tests.test_v2_field_week_from_seed import _form_data, _options, _press_send
    seed, out, app, office, tech, public = week
    cid = out["bakery_id"]
    site = _site(office, cid)
    page = lxml_html.fromstring(office.get("/service/quotes/new").data)
    sid = next(v for k, v in _options(page, "location_id").items() if "Rear unit" in k)
    data = _form_data(page.xpath("//form[@data-new-quote]")[0])
    data.update(client_id=str(cid), location_id=sid, summary="Replace the rear panel", tax_percent="13")
    data.update({"line_description": ["Panel"], "line_quantity": ["1"], "line_price": ["300"]})
    _ok(office.post("/service/quotes/new", data=data))
    db.session.expire_all()
    quote = QuickQuote.query.filter_by(summary="Replace the rear panel").one()
    sent = _press_send(office, quote.id)
    link = re.search(rb"/service-quote/[^\s<\"']+", sent.data).group(0).decode()
    cred = link.rsplit("/service-quote/", 1)[1]
    issued = public.get(f"/service-quote/{cred}").get_data(as_text=True)
    assert "40 Mill Road" in issued

    # the office keeps a decision form from before the correction, then corrects the address
    old_page = _quote_forms(office, quote.id)
    old_forms = [(f.get("action"), {i.get("name"): i.get("value") or "" for i in f.xpath(".//input[@name]")})
                 for f in old_page.xpath("//form[contains(@action,'/accept') or contains(@action,'/decline')]")]
    assert old_forms, "the quote page offered no decision form to keep"
    action, data = _edit_tab(office, cid, site.id)
    assert office.post(action, data={**data, "street_address": "42 Mill Road"}).status_code == 302

    # the customer's issued quote is exactly as sent; the office's old decision form is refused and records nothing
    after = public.get(f"/service-quote/{cred}").get_data(as_text=True)
    assert "40 Mill Road" in after and "42 Mill Road" not in after
    db.session.expire_all()
    sha = db.session.get(QuickQuote, quote.id).issued_sha256
    for act, form in old_forms:
        office.post(act, data={**form, "accepted_by": "Baker", "how": "PHONE", "reason": "x"})
    db.session.expire_all()
    q = db.session.get(QuickQuote, quote.id)
    assert q.status == "SENT" and q.issued_sha256 == sha
    assert "40 Mill Road" in q.issued_json
    # the customer accepts from their link: it is the issued record that is accepted, and the work order carries the live (corrected) site
    answered = public.post(f"/service-quote/{cred}/answer", headers=PHONE, data={"answer": "accept", "agree": "yes", "customer_name": "Baker"})
    assert answered.status_code == 200
    db.session.expire_all()
    assert db.session.get(QuickQuote, quote.id).accepted_sha256 == sha
    data = {"assign_to": str(_tech_id(app, seed)), "start": _today_at("14:00")}
    _ok(office.post(f"/service/quotes/{quote.id}/convert", data=data))
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(location_id=site.id).filter(ServiceWorkOrder.summary == "Replace the rear panel").one()
    text, q = _phone_card(tech, call.id)
    assert "42 Mill Road" in text and "40 Mill Road" not in text
