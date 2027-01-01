"""V2 A/B Field: a taken-back entry bills and costs nothing anywhere, retries and other people cannot misuse the action, and
quote conversion and customer links behave once. Synthetic only; nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import re
from datetime import date, datetime
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientLocation
from app.models.quick_quote import QuickQuote
from app.models.service_job import ServiceJobEntry
from app.models.service_work_order import ServiceWorkOrder
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.employee_rates import link_person_to_user
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _person, _profile, _worker_user  # noqa: F401
from tests.test_v2_027_quick_quote_to_call import LINES, _party

DAY = date(2026, 11, 2)


def _call(owner, worker):
    c = Client(organization_id=ORG, name="Birch Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
    db.session.add(loc)
    db.session.commit()
    order = sw.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="No heat", assign_to=worker.id,
                      start=datetime(2026, 11, 2, 14, 0))
    sw.technician_advance(ORG, order.id, user=worker, to_status="IN_PROGRESS")
    sw.set_pricing(ORG, order.id, user=owner, mode="TIME_MATERIALS")
    return order


def _linked(owner):
    worker = _worker_user()
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 1, 1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    return worker


def test_a_taken_back_entry_is_in_no_total_no_profit_and_no_blocker(app):
    owner = _owner()
    worker = _linked(owner)
    order = _call(owner, worker)
    bad = sj.add_time(ORG, order.id, user=worker, hours="15", work_date=DAY, submission_token="a1")
    part_bad = sj.add_part(ORG, order.id, user=worker, description="Igniter", quantity="20", submission_token="a2")
    good = sj.add_time(ORG, order.id, user=worker, hours="2", work_date=DAY, submission_token="a3")
    sj.withdraw_entry(ORG, order.id, bad.id, user=worker)
    sj.withdraw_entry(ORG, order.id, part_bad.id, user=worker)
    # retry: a second tap, and the stale form, change nothing and say so
    with pytest.raises(sw.ServiceError, match="already answered"):
        sj.withdraw_entry(ORG, order.id, bad.id, user=worker)
    # the office cannot approve a taken-back entry any more
    with pytest.raises(sw.ServiceError, match="already been reviewed"):
        sj.review_entry(ORG, order.id, bad.id, user=owner, approve=True)
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    # nothing waits for approval except the good entry
    assert sj.closeout_check(ORG, order.id)["blockers"][0:1] == ["Some time or parts are still waiting for approval."]
    sj.review_entry(ORG, order.id, good.id, user=owner, approve=True)
    assert "Some time or parts are still waiting for approval." not in sj.closeout_check(ORG, order.id)["blockers"]
    preview = sj.invoice_preview(ORG, sw.get(ORG, order.id), bill_rate="100")
    assert preview["subtotal"] == D("200.00") and not preview["waiting"]  # 2 h, not 17 h and no 20 igniters
    inv = sj.create_invoice(ORG, order.id, user=owner, bill_rate="100", tax_percent="13")
    assert inv.subtotal == D("200.00")
    money = sj.profit(ORG, order.id)
    assert money["hours"] == D("2.00") and money["parts_cost"] == D("0.00") and money["labour_cost"] == D("62.50")
    assert money["profit"] == D("137.50")
    # after invoicing, nobody can take back or rewrite what the invoice bills
    with pytest.raises(sw.ServiceError, match="already invoiced"):
        sj.withdraw_entry(ORG, order.id, good.id, user=worker)


def test_only_the_person_who_entered_it_can_take_it_back_and_only_while_in_progress(app):
    owner = _owner()
    worker = _linked(owner)
    other = _worker_user("crew-b@example.com")
    order = _call(owner, worker)
    row = sj.add_time(ORG, order.id, user=worker, hours="1", work_date=DAY, submission_token="b1")
    for who in (other, owner):
        with pytest.raises(sw.ServiceError, match="only take back your own"):
            sj.withdraw_entry(ORG, order.id, row.id, user=who)
    photo = sj.add_photo(ORG, order.id, user=worker, data=b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, submission_token="b2")
    with pytest.raises(sw.ServiceError, match="Photos stay"):
        sj.withdraw_entry(ORG, order.id, photo.id, user=worker)
    with pytest.raises(sw.ServiceError, match="Not found"):
        sj.withdraw_entry("ORG-OTHER", order.id, row.id, user=worker)
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    with pytest.raises(sw.ServiceError, match="no longer in progress"):
        sj.withdraw_entry(ORG, order.id, row.id, user=worker)
    assert db.session.get(ServiceJobEntry, row.id).status == "SUBMITTED"


def test_the_field_route_refuses_another_technician_and_an_unknown_entry(app, client):
    owner = _owner()
    worker = _linked(owner)
    order = _call(owner, worker)
    row = sj.add_time(ORG, order.id, user=worker, hours="1", work_date=DAY, submission_token="c1")
    # the logged-in office user (not the technician) tries the Field action: nothing is taken back
    r = client.post(f"/field/service/{order.id}/entry/{row.id}/withdraw", follow_redirects=True)
    assert r.status_code in (200, 403, 404)
    assert db.session.get(ServiceJobEntry, row.id).status == "SUBMITTED"
    r = client.post(f"/field/service/{order.id}/entry/99999/withdraw", follow_redirects=True)
    assert r.status_code in (200, 403, 404) and db.session.get(ServiceJobEntry, row.id).status == "SUBMITTED"


def test_quote_converts_once_and_every_old_customer_link_is_dead(app, client):
    owner = _owner()
    c, loc, contact = _party()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Replace outlets",
                  lines=LINES, tax_percent="13")
    first = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]
    second = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]  # sending again
    assert client.get(f"/service-quote/{first}").status_code == 410 and client.get(f"/service-quote/{second}").status_code == 200
    # the customer accepts twice (double tap): one acceptance
    ans = {"answer": "accept", "agree": "yes", "customer_name": "Dr. Birch"}
    assert client.post(f"/service-quote/{second}/answer", data=ans).status_code == 200
    client.post(f"/service-quote/{second}/answer", data=ans)
    assert QuickQuote.query.get(q.id).status == "ACCEPTED"
    # the office converts twice (and from two tabs): exactly one call
    a = qq.convert_to_call(ORG, q.id, user=owner)
    b = qq.convert_to_call(ORG, q.id, user=owner)
    assert a.id == b.id and ServiceWorkOrder.query.count() == 1 and QuickQuote.query.get(q.id).status == "CONVERTED"
    # the customer's link cannot change an answered, converted quote
    late = client.post(f"/service-quote/{second}/answer", data={"answer": "decline", "customer_name": "Dr. Birch", "reason": "changed mind"})
    assert QuickQuote.query.get(q.id).status == "CONVERTED"
    assert b"already" in late.data.lower() or late.status_code in (200, 410)
    # a declined quote's link stops working for answers and a quote-again copy gets its own, separate link
    q2 = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Fix tap", lines=LINES,
                   tax_percent="13", submission_token="q2")
    link2 = qq.send_to_customer(ORG, q2.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]
    client.post(f"/service-quote/{link2}/answer", data={"answer": "decline", "customer_name": "Dr. Birch", "reason": "Too dear"})
    assert QuickQuote.query.get(q2.id).status == "DECLINED"
    again = qq.quote_again(ORG, q2.id, user=owner)
    assert again.id != q2.id and QuickQuote.query.get(again.id).status == "DRAFT"
    resp = client.post(f"/service-quote/{link2}/answer", data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Birch"})
    assert QuickQuote.query.get(q2.id).status == "DECLINED" and QuickQuote.query.get(again.id).status == "DRAFT"
    assert resp.status_code in (200, 400, 409, 410)
