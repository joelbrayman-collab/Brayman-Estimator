"""V2-027: a contractor quick quote ($450 repair) becomes exactly ONE service call, nothing retyped, nothing duplicated,
and the invoice from that call carries the quote's tax. No Project anywhere. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.organization import Organization
from app.models.project import Project
from app.models.quick_quote import QuickQuote
from app.models.service_work_order import ServiceWorkOrder
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _worker_user  # noqa: F401

LINES = [{"description": "Replace outlet", "quantity": "2", "unit_price": "75"},
         {"description": "Service call", "quantity": "1", "unit_price": "300"}]


def _party():
    c = Client(organization_id=ORG, name="Birch Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
    db.session.add(loc)
    db.session.flush()
    contact = ClientContact(organization_id=ORG, client_id=c.id, name="Dr. Birch", email="birch@example.com")
    db.session.add(contact)
    db.session.commit()
    return c, loc, contact


def test_quote_to_one_call_to_invoice_without_retyping(app):
    owner = _owner()
    c, loc, contact = _party()
    projects = Project.query.count()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Replace two outlets",
                  lines=LINES, tax_percent="13", submission_token="q-1")
    assert qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="x", lines=LINES, submission_token="q-1").id == q.id
    t = qq.totals(q)
    assert (t["subtotal"], t["tax"], t["total"]) == (D("450.00"), D("58.50"), D("508.50"))
    with pytest.raises(sw.ServiceError, match="accepted quote"):
        qq.convert_to_call(ORG, q.id, user=owner)
    with pytest.raises(sw.ServiceError, match="Say who"):
        qq.record_acceptance(ORG, q.id, user=owner, accepted_by="", how="")
    qq.mark_sent(ORG, q.id, user=owner)
    qq.record_acceptance(ORG, q.id, user=owner, accepted_by="Dr. Birch", how="Replied by email")
    with pytest.raises(sw.ServiceError, match="not yet accepted"):
        qq.edit(ORG, q.id, user=owner, lines=LINES)

    worker = _worker_user()
    order = qq.convert_to_call(ORG, q.id, user=owner)
    again = qq.convert_to_call(ORG, q.id, user=owner)
    assert again.id == order.id and again.replayed
    assert ServiceWorkOrder.query.filter_by(organization_id=ORG).count() == 1
    assert (order.client_id, order.location_id, order.contact_id) == (c.id, loc.id, contact.id)
    assert order.summary == "Replace two outlets" and order.pricing_mode == "FLAT_RATE" and order.flat_rate_amount == D("450.00")
    assert "QQ-0001" in order.details and "Dr. Birch" in order.details
    assert QuickQuote.query.get(q.id).status == "CONVERTED"

    sw.assign(ORG, order.id, user=owner, assign_to=worker.id, start=__import__("datetime").datetime(2026, 11, 2, 14, 0))
    sw.technician_advance(ORG, order.id, user=worker, to_status="IN_PROGRESS")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    inv = sj.create_invoice(ORG, order.id, user=owner)  # no tax typed: the quote's 13% carries
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("450.00"), D("58.50"), D("508.50"))
    assert inv.billed_to_name == "Dr. Birch" and inv.billed_to_email == "birch@example.com"
    assert Project.query.count() == projects


def test_declined_and_edited_quotes_never_become_calls(app):
    owner = _owner()
    c, loc, _ = _party()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="Fix tap", lines=LINES, tax_percent="13")
    qq.mark_sent(ORG, q.id, user=owner)
    q = qq.edit(ORG, q.id, user=owner, lines=[{"description": "Fix tap", "quantity": "1", "unit_price": "120"}])
    assert q.status == "DRAFT" and qq.totals(q)["subtotal"] == D("120.00")
    with pytest.raises(sw.ServiceError, match="Say why"):
        qq.record_decline(ORG, q.id, user=owner, reason="")
    qq.record_decline(ORG, q.id, user=owner, reason="Went with someone else")
    with pytest.raises(sw.ServiceError, match="accepted quote"):
        qq.convert_to_call(ORG, q.id, user=owner)
    assert ServiceWorkOrder.query.count() == 0
    for bad in ([], [{"description": "x", "quantity": "0", "unit_price": "5"}], [{"description": "", "quantity": "1", "unit_price": "5"}],
                [{"description": "x", "quantity": "1", "unit_price": "abc"}]):
        with pytest.raises(sw.ServiceError):
            qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="s", lines=bad)


def test_other_company_cannot_see_or_convert_the_quote(app):
    owner = _owner()
    c, loc, _ = _party()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="Fix tap", lines=LINES, tax_percent="13")
    db.session.add(Organization(id="ORG-SYNTH-8", legal_name="Eight Ltd", display_name="Eight"))
    db.session.commit()
    for call in (lambda: qq.get("ORG-SYNTH-8", q.id), lambda: qq.record_acceptance("ORG-SYNTH-8", q.id, user=owner, accepted_by="a", how="b"),
                 lambda: qq.convert_to_call("ORG-SYNTH-8", q.id, user=owner)):
        with pytest.raises(sw.ServiceError):
            call()


def test_screens_quote_to_call(app, client):
    owner = _owner()
    c, loc, contact = _party()
    assert client.get("/service/quotes").status_code == 200 and client.get("/service/quotes/new").status_code == 200
    r = client.post("/service/quotes/new", data={"client_id": c.id, "location_id": loc.id, "contact_id": contact.id,
                    "summary": "Replace outlets", "line_description": ["Outlet", "Labour", ""], "line_quantity": ["2", "1", "1"],
                    "line_price": ["75", "300", ""], "tax_percent": "13", "submission_token": "s1"}, follow_redirects=True)
    assert r.status_code == 200 and b"QQ-0001" in r.data and b"508.50" in r.data
    qid = QuickQuote.query.one().id
    assert b"already saved" in client.post("/service/quotes/new", data={"client_id": c.id, "location_id": loc.id, "summary": "Replace outlets",
        "line_description": ["Outlet"], "line_quantity": ["1"], "line_price": ["5"], "submission_token": "s1"}, follow_redirects=True).data
    assert b"accepted quote" in client.post(f"/service/quotes/{qid}/convert", follow_redirects=True).data
    __import__("tests.quote_form_support", fromlist=["x"]).accept(client, qid)
    r = client.post(f"/service/quotes/{qid}/convert", follow_redirects=True)
    assert b"SC-0001" in r.data and b"Replace outlets" in r.data
    r = client.post(f"/service/quotes/{qid}/convert", follow_redirects=True)
    assert b"already became call" in r.data and ServiceWorkOrder.query.count() == 1


def _sent_quote(owner, with_email=True):
    c, loc, contact = _party()
    if not with_email:
        contact.email = None
        db.session.commit()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Replace two outlets",
                  lines=LINES, tax_percent="13")
    return q


def test_customer_review_page_pdf_and_acceptance_from_a_phone(app, client):
    owner = _owner()
    q = _sent_quote(owner)
    sent = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://testserver")
    assert sent["message"].status == "LOCAL_CAPTURED"  # captured, never sent
    cred = sent["link"].rsplit("/", 1)[1]
    page = client.get(f"/service-quote/{cred}")
    assert page.status_code == 200 and b"width=device-width" in page.data and b"508.50" in page.data
    assert b"Replace two outlets" in page.data
    pdf = client.get(f"/service-quote/{cred}/quotation.pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    # accepting needs the tick and a name
    assert b"Tick the box" in client.post(f"/service-quote/{cred}/answer", data={"answer": "accept", "customer_name": "Dr. Birch"}).data
    assert b"full name" in client.post(f"/service-quote/{cred}/answer", data={"answer": "accept", "agree": "yes", "customer_name": " "}).data
    ok = client.post(f"/service-quote/{cred}/answer", data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Birch"})
    assert b"Accepted by Dr. Birch" in ok.data
    again = client.post(f"/service-quote/{cred}/answer", data={"answer": "decline", "customer_name": "Dr. Birch"})
    assert b"already been answered" in again.data
    row = QuickQuote.query.get(q.id)
    assert (row.status, row.accepted_method, row.accepted_sha256) == ("ACCEPTED", "LINK", row.issued_sha256)
    assert qq.convert_to_call(ORG, q.id, user=owner).summary == "Replace two outlets"
    # the executed PDF says who accepted it
    assert qq.quote_pdf(QuickQuote.query.get(q.id)).startswith(b"%PDF")


def test_changing_a_sent_quote_kills_the_old_link_and_bad_links_say_why(app, client):
    owner = _owner()
    q = _sent_quote(owner)
    old = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]
    qq.edit(ORG, q.id, user=owner, lines=[{"description": "Fix tap", "quantity": "1", "unit_price": "99"}])
    gone = client.get(f"/service-quote/{old}")
    assert gone.status_code == 410 and b"replaced" in gone.data
    assert client.get("/service-quote/nonsense.token").status_code == 410
    new = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]
    assert client.get(f"/service-quote/{old}").status_code == 410 and client.get(f"/service-quote/{new}").status_code == 200


def test_send_needs_an_email_and_other_company_cannot_use_the_office_pdf(app, client):
    owner = _owner()
    q = _sent_quote(owner, with_email=False)
    with pytest.raises(sw.ServiceError, match="no email"):
        qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")
    qq.mark_sent(ORG, q.id, user=owner)
    assert client.get(f"/service/quotes/{q.id}/quotation.pdf").data.startswith(b"%PDF")
    db.session.add(Organization(id="ORG-SYNTH-7", legal_name="Seven Ltd", display_name="Seven"))
    db.session.commit()
    with pytest.raises(sw.ServiceError):
        qq.send_to_customer("ORG-SYNTH-7", q.id, user=owner, base_url="http://x")
    with pytest.raises(sw.ServiceError):
        qq.create_link("ORG-SYNTH-7", q.id, user=owner)


@pytest.mark.parametrize("answer,expected", [("accept", "ACCEPTED"), ("decline", "DECLINED")])
def test_customer_quote_form_with_csrf_enabled(app, monkeypatch, answer, expected):
    import re

    owner = _owner()
    q = _sent_quote(owner)
    sent = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://testserver")
    assert sent["message"].status == "LOCAL_CAPTURED"
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    phone = app.test_client()
    path = "/service-quote/" + sent["link"].rsplit("/", 1)[1]
    page = phone.get(path)
    assert page.status_code == 200
    data = {"answer": answer, "customer_name": "Dr. Birch", "agree": "yes"}
    assert phone.post(path + "/answer", data=data).status_code == 400
    assert q.status == "SENT"
    token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert token is not None
    data["csrf_token"] = token.group(1).decode()
    assert phone.post(path + "/answer", data=data).status_code == 200
    db.session.refresh(q)
    assert q.status == expected
    if answer == "accept":
        assert q.accepted_method == "LINK"
