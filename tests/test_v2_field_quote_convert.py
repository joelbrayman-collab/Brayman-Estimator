"""B: quick quote to ONE job when the technician is already booked. The Office quote page offers the same
"book them anyway" choice the new-call and dispatch screens already have; a refusal leaves no half-made call and an
accepted quote; a corrected retry makes exactly one call; a double press says nothing was made twice."""
from __future__ import annotations

from lxml import html as lxml_html

from tests.test_v2_field_week_from_seed import PHONE, _ok, _tech_id, week  # noqa: F401
from tests.test_change_order_review_workflow import app, client  # noqa: F401,E402
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401,E402


def test_quote_convert_refuses_a_double_booking_then_books_it_once_when_confirmed(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.quick_quote import QuickQuote
    from app.models.service_work_order import ServiceWorkOrder
    from app.services.local_time import format_local

    qid = QuickQuote.query.filter_by(number=out["quote"]).one().id
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    _ok(public.post(f"/service-quote/{cred}/answer", headers=PHONE,
                    data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"}))
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "ACCEPTED"
    busy = ServiceWorkOrder.query.filter(ServiceWorkOrder.scheduled_start.isnot(None)).one()  # the seeded call in progress
    when = format_local(busy.scheduled_start, "%Y-%m-%dT%H:%M", zone_label=False)
    calls_before = ServiceWorkOrder.query.count()
    data = {"assign_to": str(_tech_id(app, seed)), "start": when}

    # The page offers the choice (it did not before): a checkbox on the same form as "Make the call".
    page = lxml_html.fromstring(office.get(f"/service/quotes/{qid}").data)
    assert page.xpath("//form[@data-quote-convert]//input[@name='confirm_conflict']")

    # Without it: refused with the plain reason, no call made, the quote still accepted, nothing half-done.
    refused = office.post(f"/service/quotes/{qid}/convert", data=data, follow_redirects=True)
    assert b"already booked near then" in refused.data
    db.session.expire_all()
    assert ServiceWorkOrder.query.count() == calls_before and QuickQuote.query.get(qid).status == "ACCEPTED"

    # Confirmed: exactly one call, linked to the quote. Pressed again (a double click) nothing is made twice.
    confirmed = {**data, "confirm_conflict": "1"}
    _ok(office.post(f"/service/quotes/{qid}/convert", data=confirmed))
    again = office.post(f"/service/quotes/{qid}/convert", data=confirmed, follow_redirects=True)
    assert b"Nothing was made twice" in again.data
    db.session.expire_all()
    assert ServiceWorkOrder.query.count() == calls_before + 1
    quote = QuickQuote.query.get(qid)
    assert quote.status == "CONVERTED" and quote.work_order_id
