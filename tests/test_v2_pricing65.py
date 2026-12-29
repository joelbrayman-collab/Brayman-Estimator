"""V2-034 flat-rate menu, V2-035 time and materials, V2-082 invoicing a Field call: a company's own pricebook is its flat-rate
menu on the quote screens (office only), and the money of each pricing basis is exact. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from decimal import Decimal as D

import pytest

from app import db
from app.models.cost_item import CostItem
from app.models.quick_quote import QuickQuote
from app.services import quick_quotes as qq
from app.services.service_work_orders import ServiceError
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_trades64 import _party, _rated  # noqa: F401
from tests.test_change_order_review_workflow import app, client  # noqa: F401


def _item(org, code, name, cost, markup, category="Service"):
    row = CostItem(organization_id=org, code=code, name=name, category=category, unit="ea", unit_cost=D(cost),
                   default_markup_percent=D(markup))
    db.session.add(row)
    db.session.commit()
    return row


def test_the_company_pricebook_is_its_flat_rate_menu_with_cost_and_margin_for_the_office_only(app, world):
    org, admin_user = world["org"], world["admin"]
    other = "someone-elses-org"
    _item(org, "PAN-200", "Replace 200A panel", "800.00", "50")
    _item(org, "OUT-1", "Duplex outlet", "4.50", "40", category="Material")
    menu = qq.menu(org)
    assert [m["code"] for m in menu] == ["PAN-200", "OUT-1"]  # Service items first
    panel = menu[0]
    assert panel["price"] == D("1200.00") and panel["cost"] == D("800.00")
    assert panel["margin"].quantize(D("0.001")) == D("0.333")
    assert qq.menu(other) == []  # another company's pricebook is not ours

    c, loc, contact = _party(org, "Menu")
    admin = _client_for(app, admin_user)
    page = admin.get("/service/quotes/new")
    assert page.status_code == 200 and b"Replace 200A panel" in page.data and b"margin 33%" in page.data

    # a blank description and price are filled from the menu; typed values win
    quote = qq.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="Panel",
                      lines=[{"item": "PAN-200", "quantity": "1"},
                             {"item": "OUT-1", "description": "Kitchen outlet", "quantity": "3", "unit_price": "9.00"}])
    got = {l.description: (D(l.quantity), D(l.unit_price)) for l in quote.lines}
    assert got == {"Replace 200A panel": (D("1"), D("1200.00")), "Kitchen outlet": (D("3"), D("9.00"))}
    assert qq.totals(quote)["subtotal"] == D("1227.00")

    # an item that is not in this company's pricebook is refused and saves nothing
    before = QuickQuote.query.count()
    with pytest.raises(ServiceError, match="not in this company's pricebook"):
        qq.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="x",
                  lines=[{"item": "NOPE", "quantity": "1"}])
    assert QuickQuote.query.count() == before


def test_the_menu_and_its_cost_never_reach_the_field_or_another_company(app, world):
    org, admin_user = world["org"], world["admin"]
    _item(org, "PAN-200", "Replace 200A panel", "800.00", "50")
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Menu Tech", "menu.tech@example.invalid", True)
    _fresh()
    phone = _client_for(app, tech)
    for url in ("/service/quotes/new", "/service/quotes"):
        assert phone.get(url).status_code in (302, 403, 404), url
    res = phone.post("/service/quotes/new", data={"line_item": "PAN-200"})
    assert res.status_code in (302, 403, 404) and QuickQuote.query.filter_by(organization_id=org).count() == 0
    assert b"800.00" not in (phone.get("/service/quotes/new").data or b"")


def test_a_menu_quote_invoices_at_the_menu_price_and_the_call_shows_cost_against_price(app, world):
    from datetime import datetime

    from app.models.service_job import ServiceJobInvoice
    from app.models.service_work_order import ServiceWorkOrder
    from tests.service_forms import submit
    import tests.quote_form_support as qfs

    org, admin_user = world["org"], world["admin"]
    _item(org, "PAN-200", "Replace 200A panel", "800.00", "50")
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Panel Tech", "panel.tech@example.invalid", True)
    rate = _rated(org, admin_user, tech, "30")
    c, loc, contact = _party(org, "Panel")
    quote = qq.create(org, user=admin_user, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Panel",
                      lines=[{"item": "PAN-200", "quantity": "1"}], tax_percent="13")
    qid = quote.id
    qq.mark_sent(org, qid, user=admin_user)
    qfs.accept(admin, qid, "Pat Owner", "Phone", follow_redirects=True)
    admin.post(f"/service/quotes/{qid}/convert", data={"assign_to": str(tech.id), "start": "2026-11-02T09:00"}, follow_redirects=True)
    _fresh()
    order = ServiceWorkOrder.query.filter_by(organization_id=org, assigned_user_id=tech.id).one()
    oid = order.id
    assert order.pricing_mode == "FLAT_RATE" and order.flat_rate_amount == D("1200.00")
    phone = _client_for(app, tech)
    phone.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"})
    phone.post(f"/field/service/{oid}/entry/time", data={"hours": "5", "note": "Panel", "submission_token": "pn-t"})
    phone.post(f"/field/service/{oid}/done", data={})
    _fresh()
    from app.models.service_job import ServiceJobEntry
    for e in ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=oid, status="SUBMITTED").all():
        admin.post(f"/service/{oid}/entries/{e.id}/review", data={"decision": "approve"}, follow_redirects=True)
    admin.post(f"/service/{oid}/customer-approval", data={"approved_by": "Pat Owner", **_state(oid)}, follow_redirects=True)
    admin.post(f"/service/{oid}/invoice", data={**_state(oid)}, follow_redirects=True)
    _fresh()
    inv = ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=oid).one()
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("1200.00"), D("156.00"), D("1356.00"))
    from app.services import service_job as sj
    money = sj.profit(org, oid)
    labour = (D("5") * rate).quantize(D("0.01"))
    assert money["state"] == "OK" and money["revenue"] == D("1200.00") and money["labour_cost"] == labour
    assert money["profit"] == D("1200.00") - labour
    # the office sees the money, the phone never does
    assert b"1200.00" in admin.get(f"/service/{oid}").data
    _fresh()
    assert phone.get(f"/service/{oid}").status_code in (302, 403, 404)
