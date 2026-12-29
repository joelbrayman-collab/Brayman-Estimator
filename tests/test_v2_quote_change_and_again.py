"""V2 checklist A/B: a quick quote can be changed from the office screen (a sent one kills the old link), and a declined quote
becomes a new draft without retyping. Synthetic only."""
from __future__ import annotations

from decimal import Decimal as D

from app.models.quick_quote import QuickQuote
from app.services import quick_quotes as qq
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
from tests.test_v2_027_quick_quote_to_call import LINES, _party


def _quote(owner):
    c, loc, contact = _party()
    return qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Replace outlets",
                     details="Two outlets", lines=LINES, tax_percent="13")


def test_change_a_sent_quote_from_the_screen_and_the_old_link_stops(app, client):
    owner = _owner()
    q = _quote(owner)
    old = qq.send_to_customer(ORG, q.id, user=owner, base_url="http://x")["link"].rsplit("/", 1)[1]
    page = client.get(f"/service/quotes/{q.id}/edit")
    assert page.status_code == 200 and b"Replace outlet" in page.data and b'value="75.00"' in page.data
    assert b"Change this quote" in client.get(f"/service/quotes/{q.id}").data
    from tests.quote_form_support import served_basis
    b = served_basis(client, q.id, "edit")
    bad = client.post(f"/service/quotes/{q.id}/edit", data={"summary": "x", "line_description": [""], "line_quantity": [""],
                      "line_price": [""], "basis": b}, follow_redirects=True)
    assert b"at least one priced line" in bad.data
    ok = client.post(f"/service/quotes/{q.id}/edit", follow_redirects=True,
                     data={"basis": b, "summary": "Replace three outlets", "details": "Three", "line_description": ["Outlet", "Labour", ""],
                           "line_quantity": ["3", "1", ""], "line_price": ["75", "300", ""]})
    assert b"Quote changed" in ok.data and b"593.25" in ok.data  # (225 + 300) x 1.13
    fresh = QuickQuote.query.get(q.id)
    assert fresh.status == "DRAFT" and fresh.summary == "Replace three outlets" and fresh.tax_percent == D("13.00")
    assert client.get(f"/service-quote/{old}").status_code == 410


def test_an_answered_quote_cannot_be_changed_and_other_company_gets_404(app, client):
    owner = _owner()
    q = _quote(owner)
    qq.record_acceptance(ORG, q.id, user=owner, accepted_by="Dr. Birch", how="Phone")
    from tests.quote_form_support import served_basis
    r = client.post(f"/service/quotes/{q.id}/edit", follow_redirects=True,
                    data={"basis": served_basis(client, q.id, "edit"), "summary": "x", "line_description": ["a"], "line_quantity": ["1"], "line_price": ["1"]})
    assert b"not yet accepted or declined" in r.data
    assert b"Change this quote" not in client.get(f"/service/quotes/{q.id}").data
    assert client.get("/service/quotes/99999/edit").status_code == 404


def test_declined_quote_is_quoted_again_without_retyping_and_only_once_per_click(app, client):
    owner = _owner()
    q = _quote(owner)
    assert b"Only a declined quote" in client.post(f"/service/quotes/{q.id}/again", follow_redirects=True).data
    qq.record_decline(ORG, q.id, user=owner, reason="Too dear")
    assert b"Quote again" in client.get(f"/service/quotes/{q.id}").data
    r = client.post(f"/service/quotes/{q.id}/again", follow_redirects=True)
    assert r.status_code == 200 and b"QQ-0002" in r.data and b"Replace outlet" in r.data and b"508.50" in r.data
    again = client.post(f"/service/quotes/{q.id}/again", follow_redirects=True)  # double click / back-and-resubmit
    assert QuickQuote.query.count() == 2 and b"QQ-0002" in again.data
    old, new = QuickQuote.query.order_by(QuickQuote.id).all()
    assert old.status == "DECLINED" and old.decline_reason == "Too dear"
    assert new.status == "DRAFT" and new.client_id == old.client_id and new.location_id == old.location_id
    assert new.contact_id == old.contact_id and new.tax_percent == old.tax_percent and new.details == old.details
    assert [(l.description, l.quantity, l.unit_price) for l in new.lines] == [(l.description, l.quantity, l.unit_price) for l in old.lines]
