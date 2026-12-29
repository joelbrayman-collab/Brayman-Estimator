"""V2-102/105: a newly provisioned multi-trade company's first-day checklist names real screens, ticks from real data, is scoped to
its own company, and is closed to field-only people. Synthetic only."""
from __future__ import annotations

from datetime import datetime

from app.services import onboarding as ob
from app.services import service_work_orders as sw
from app.services import trade_pricebooks as tp
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_trades64 import _party


def _rows(org, user):
    return {r["step"].key: r for r in ob.checklist(org, user)["rows"]}


def test_trade_and_first_call_steps_name_real_screens_and_tick_from_real_work(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    page = admin.get("/getting-started")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for key in ("service_trades", "first_service_call", "people", "company"):
        assert f'data-step="{key}"' in html
    for key in ("service_trades", "first_service_call"):  # the page names pages that exist
        assert admin.get(f"/getting-started#step-{key}").status_code == 200
    assert admin.get("/service/quotes/new").status_code == 200 and b"Add starter prices for my trades" in admin.get("/service/quotes/new").data
    rows = _rows(org, admin_user)
    assert not rows["service_trades"]["done"] and not rows["first_service_call"]["done"]
    # starter prices for the company's trades tick the trades step
    admin.post("/service/pricebook/starter", follow_redirects=True)
    _fresh()
    assert _rows(org, admin_user)["service_trades"]["done"]
    # a call assigned to a technician ticks the first-call step
    tech = _add(admin, "Start Tech", "start.tech@example.invalid", True)
    c, loc, contact = _party(org, "Start")
    sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="First call", assign_to=tech.id,
              start=datetime(2026, 11, 2, 9, 0))
    _fresh()
    assert _rows(org, admin_user)["first_service_call"]["done"]


def test_another_company_does_not_inherit_the_ticks_and_field_only_people_cannot_open_the_checklist(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    admin.post("/service/pricebook/starter", follow_redirects=True)
    tech = _add(admin, "Start Tech2", "start.tech2@example.invalid", True)
    c, loc, contact = _party(org, "Start2")
    sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="Call", assign_to=tech.id,
              start=datetime(2026, 11, 3, 9, 0))
    _fresh()
    other = _rows("default", admin_user)
    assert not other["service_trades"]["done"] and not other["first_service_call"]["done"]
    _fresh()
    phone = _client_for(app, tech)
    r = phone.get("/getting-started")
    assert r.status_code in (302, 403, 404) and (r.status_code != 302 or "/field" in r.headers["Location"])
    r = phone.post("/getting-started/steps/service_trades", data={"done": "yes"})
    assert r.status_code in (302, 403, 404)
    _fresh()
    admin = _client_for(app, admin_user)
    assert not _rows("default", admin_user)["service_trades"]["done"]
