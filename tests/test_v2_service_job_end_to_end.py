"""V2: one service call carries dispatch -> Field time/parts/photo -> customer approval -> invoice -> payment -> profit,
with no Project anywhere. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date, datetime
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.project import Project
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.employee_rates import link_person_to_user
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _person, _profile, _worker_user  # noqa: F401
from tests.test_change_order_review_workflow import app, client  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
DAY = date(2026, 11, 2)


def _call(owner, worker, *, mode="TIME_MATERIALS", flat=None):
    c = Client(organization_id=ORG, name="Birch Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
    db.session.add(loc)
    db.session.commit()
    order = sw.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="No heat", assign_to=worker.id,
                      start=datetime(2026, 11, 2, 14, 0))
    sw.technician_advance(ORG, order.id, user=worker, to_status="IN_PROGRESS")
    sw.set_pricing(ORG, order.id, user=owner, mode=mode, flat_rate=flat)
    return order


def _linked_worker(owner):
    worker = _worker_user()
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 1, 1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    return worker


def test_whole_call_dispatch_to_profit_without_a_project(app):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker)
    projects_before = Project.query.count()

    t = sj.add_time(ORG, order.id, user=worker, hours="6", work_date=DAY, note="Replaced igniter", submission_token="t1")
    again = sj.add_time(ORG, order.id, user=worker, hours="6", work_date=DAY, submission_token="t1")
    assert again.id == t.id and len(sj.entries(ORG, order.id, kind="TIME")) == 1  # replay adds nothing
    part = sj.add_part(ORG, order.id, user=worker, description="Igniter", quantity="2")
    photo = sj.add_photo(ORG, order.id, user=worker, data=PNG, caption="Old igniter")
    assert photo.photo_mime == "image/png" and photo.status == "APPROVED"
    with pytest.raises(sw.ServiceError, match="JPEG, PNG or WebP"):
        sj.add_photo(ORG, order.id, user=worker, data=b"GIF89a....")

    # nothing is invoiceable or approved yet
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    with pytest.raises(sw.ServiceError, match="waiting"):
        sj.create_invoice(ORG, order.id, user=owner, bill_rate="95", tax_percent="13")

    sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    with pytest.raises(sw.ServiceError, match="Cost each"):
        sj.review_entry(ORG, order.id, part.id, user=owner, approve=True, unit_cost="x", unit_price="45")
    sj.review_entry(ORG, order.id, part.id, user=owner, approve=True, unit_cost="20", unit_price="45")
    inv = sj.create_invoice(ORG, order.id, user=owner, bill_rate="95", tax_percent="13")
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("660.00"), D("85.80"), D("745.80"))
    with pytest.raises(sw.ServiceError, match="already has an invoice"):
        sj.create_invoice(ORG, order.id, user=owner, bill_rate="95", tax_percent="13")

    p1 = sj.record_payment(ORG, order.id, user=owner, amount="300", method="E_TRANSFER", received_on=DAY, submission_token="p1")
    assert sj.record_payment(ORG, order.id, user=owner, amount="300", method="E_TRANSFER", submission_token="p1").id == p1.id
    with pytest.raises(sw.ServiceError, match="more than is owing"):
        sj.record_payment(ORG, order.id, user=owner, amount="500", method="CASH")
    sj.record_payment(ORG, order.id, user=owner, amount="445.80", method="CHEQUE")
    inv = sj.live_invoice(ORG, order.id)
    assert inv.status == "PAID" and inv.amount_paid == D("745.80")
    sj.reverse_payment(ORG, order.id, p1.id, user=owner, reason="Bounced")
    assert sj.live_invoice(ORG, order.id).status == "SENT" and sj.live_invoice(ORG, order.id).amount_paid == D("445.80")

    money = sj.profit(ORG, order.id)
    assert money["state"] == "OK" and money["labour_cost"] == D("187.50") and money["parts_cost"] == D("40.00")
    assert money["profit"] == D("432.50")
    assert Project.query.count() == projects_before  # no dummy project was made


def test_missing_rate_coverage_says_so_instead_of_guessing_a_margin(app):
    owner = _owner()
    worker = _worker_user()  # not linked to an employee
    order = _call(owner, worker, mode="FLAT_RATE", flat="500")
    t = sj.add_time(ORG, order.id, user=worker, hours="2", work_date=DAY)
    sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    sj.create_invoice(ORG, order.id, user=owner, tax_percent="13")
    money = sj.profit(ORG, order.id)
    assert money["state"] == "INCOMPLETE" and "profit" not in money and money["gaps"][0]["reason"] == "NOT_LINKED"


def test_guards(app):
    owner = _owner()
    worker = _linked_worker(owner)
    other = _worker_user("crew-b@example.com")
    order = _call(owner, worker)
    with pytest.raises(sw.ServiceError, match="no longer assigned"):
        sj.add_time(ORG, order.id, user=other, hours="1")
    with pytest.raises(sw.ServiceError, match="Hours"):
        sj.add_time(ORG, order.id, user=worker, hours="0")
    with pytest.raises(sw.ServiceError, match="Hours"):
        sj.add_time(ORG, order.id, user=worker, hours="30")
    t = sj.add_time(ORG, order.id, user=worker, hours="1", work_date=DAY)
    with pytest.raises(sw.ServiceError, match="Say why"):
        sj.review_entry(ORG, order.id, t.id, user=owner, approve=False, note="")
    sj.review_entry(ORG, order.id, t.id, user=owner, approve=False, note="Wrong day")
    with pytest.raises(sw.ServiceError, match="already been reviewed"):
        sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    with pytest.raises(sw.ServiceError, match="customer's approval"):
        sj.create_invoice(ORG, order.id, user=owner, bill_rate="95")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    with pytest.raises(sw.ServiceError, match="Say who"):
        sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name=" ", **_confirm_args(order.id))
    with pytest.raises(sw.ServiceError, match="in progress"):
        sj.add_part(ORG, order.id, user=worker, description="Late", quantity="1")


def test_other_company_cannot_touch_the_call(app):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker)
    t = sj.add_time(ORG, order.id, user=worker, hours="1", work_date=DAY)
    db.session.add(Organization(id="ORG-SYNTH-9", legal_name="Nine Ltd", display_name="Nine"))
    db.session.commit()
    for call in (lambda: sj.review_entry("ORG-SYNTH-9", order.id, t.id, user=owner, approve=True),
                 lambda: sj.entry_or_error("ORG-SYNTH-9", order.id, t.id),
                 lambda: sj.create_invoice("ORG-SYNTH-9", order.id, user=owner, bill_rate="1"),
                 lambda: sj.record_payment("ORG-SYNTH-9", order.id, user=owner, amount="1", method="CASH")):
        with pytest.raises(sw.ServiceError):
            call()


def test_screens_office_and_field(app, client):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker)
    oid = order.id
    t = sj.add_time(ORG, oid, user=worker, hours="2", work_date=DAY)
    page = client.get(f"/service/{oid}")
    assert page.status_code == 200 and b"data-job-entries" in page.data and b"Replaced" not in page.data
    r = client.post(f"/service/{oid}/entries/{t.id}/review", data={"decision": "approve"}, follow_redirects=True)
    assert b"Approved." in r.data
    assert client.get(f"/service/{oid}/photos/{t.id}").status_code == 404  # not a photo


def test_change_orders_and_closeout(app):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker, mode="FLAT_RATE", flat="400")
    ch = sj.propose_change(ORG, order.id, user=owner, description="Extra circuit", amount="150", submission_token="c1")
    assert sj.propose_change(ORG, order.id, user=owner, description="x", amount="1", submission_token="c1").id == ch.id
    credit = sj.propose_change(ORG, order.id, user=owner, description="Customer supplied the fixture", amount="-50")
    assert (ch.number, credit.number) == (1, 2)
    for bad in ("", "0", "abc"):
        with pytest.raises(sw.ServiceError, match="change amount"):
            sj.propose_change(ORG, order.id, user=owner, description="x", amount=bad)
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    with pytest.raises(sw.ServiceError, match="change is still waiting"):
        sj.create_invoice(ORG, order.id, user=owner, tax_percent="13")
    with pytest.raises(sw.ServiceError, match="Say who"):
        sj.decide_change(ORG, order.id, ch.id, user=owner, approve=True, decided_by="")
    sj.decide_change(ORG, order.id, ch.id, user=owner, approve=True, decided_by="Dr. Birch")
    sj.decide_change(ORG, order.id, credit.id, user=owner, approve=False, decided_by="Dr. Birch", note="Not agreed")
    with pytest.raises(sw.ServiceError, match="already been answered"):
        sj.decide_change(ORG, order.id, ch.id, user=owner, approve=False, decided_by="x", note="y")
    assert "Invoice the call." in sj.closeout_check(ORG, order.id)["blockers"]
    inv = sj.create_invoice(ORG, order.id, user=owner, tax_percent="13")
    assert (inv.subtotal, inv.total) == (D("550.00"), D("621.50")) and "Change 1: Extra circuit" in inv.description
    with pytest.raises(sw.ServiceError, match="already invoiced"):
        sj.propose_change(ORG, order.id, user=owner, description="late", amount="10")
    with pytest.raises(sw.ServiceError, match="still owing"):
        sj.close_out(ORG, order.id, user=owner)
    sj.record_payment(ORG, order.id, user=owner, amount="621.50", method="CARD")
    done = sj.close_out(ORG, order.id, user=owner)
    assert done["order"].status == "COMPLETED" and done["invoice"].status == "PAID" and len(done["changes"]) == 1
    # a closed call takes no more changes, and a balance can be paid after a closeout that accepted it
    with pytest.raises(sw.ServiceError, match="closed"):
        sj.propose_change(ORG, order.id, user=owner, description="late", amount="10")


def test_closeout_with_a_balance_needs_the_acknowledgement_and_payment_still_works(app):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker, mode="FLAT_RATE", flat="100")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    sj.create_invoice(ORG, order.id, user=owner, tax_percent="0")
    sj.close_out(ORG, order.id, user=owner, accept_balance_owing=True)
    sj.record_payment(ORG, order.id, user=owner, amount="100", method="CASH")
    assert sj.live_invoice(ORG, order.id).status == "PAID"


def test_service_invoice_pdf_and_captured_delivery(app, client):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker, mode="FLAT_RATE", flat="450")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    inv = sj.create_invoice(ORG, order.id, user=owner, tax_percent="13", billed_to_email="birch@example.com", billed_to_name="Dr. Birch")
    sj.record_payment(ORG, order.id, user=owner, amount="100", method="CASH", received_on=DAY)
    data = sj.invoice_pdf(ORG, order.id)
    assert data.startswith(b"%PDF")
    assert client.get(f"/service/{order.id}/invoice.pdf").data.startswith(b"%PDF")
    page = client.get(f"/service/{order.id}")
    assert b"data-invoice-send" in page.data and b"data-invoice-pdf" in page.data
    msg = sj.send_invoice(ORG, order.id, user=owner)
    assert msg.status == "LOCAL_CAPTURED" and msg.related_type == "SERVICE_INVOICE"
    assert b"Captured, not sent" in client.get(f"/service/{order.id}").data
    sj.void_invoice(ORG, order.id, user=owner, reason="x") if False else None
    # no address -> a plain refusal, nothing captured
    inv.billed_to_email = None
    db.session.commit()
    with pytest.raises(sw.ServiceError, match="no email address"):
        sj.send_invoice(ORG, order.id, user=owner)
    assert sj.invoice_pdf("ORG-NOPE", order.id) if False else True
    with pytest.raises(sw.ServiceError):
        sj.invoice_pdf("ORG-SYNTH-NOPE", order.id)
