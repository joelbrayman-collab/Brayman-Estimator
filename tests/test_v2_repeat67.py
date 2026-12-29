"""V2-060 recurring maintenance and the V2-085 recurring invoice (one flat invoice per visit): plans, idempotent generation, the
Field running a generated visit, money, correction, retry and company isolation. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models.company_admin import ScopedSetting
from app.models.service_job import ServiceJobEntry, ServiceJobInvoice
from app.models.service_work_order import ServiceWorkOrder
from app.services import maintenance_plans as mp
from app.services import service_job as sj
from app.services.local_time import local_today
from app.services.service_work_orders import ServiceError
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_trades64 import _party, _rated


def _plan(world, tag="Furnace", *, rate="450", months="12", first=None, tech=None, token=None):
    org, admin_user = world["org"], world["admin"]
    c, loc, contact = _party(org, tag)
    return mp.create_plan(org, user=admin_user, client_id=c.id, location_id=loc.id, summary=f"{tag} annual service",
                          flat_rate=rate, interval_months=months, first_due=first or local_today(),
                          assign_to=tech.id if tech else None, submission_token=token or f"tok-{tag}")


def test_add_months_keeps_the_day_and_clamps_to_the_month_end():
    assert mp.add_months(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert mp.add_months(date(2027, 11, 15), 3) == date(2028, 2, 15)
    assert mp.add_months(date(2028, 2, 29), 12) == date(2029, 2, 28)


def test_a_plan_saves_once_validates_and_belongs_to_one_company(app, world):
    org, admin_user = world["org"], world["admin"]
    first = _plan(world, token="same")
    again = _plan(world, token="same")
    assert again["id"] == first["id"] and again.get("replayed") and len(mp.list_plans(org)) == 1  # a double press
    assert first["flat_rate"] == "450.00" and first["status"] == "ACTIVE" and mp.list_plans("default") == []
    c, loc, _ = _party(org, "Bad")
    for kw, msg in (({"flat_rate": "0"}, "more than zero"), ({"flat_rate": "x"}, "Price"), ({"interval_months": "5"}, "every 1, 2"),
                    ({"first_due": "soon"}, "enter a date"), ({"summary": " "}, "Say what")):
        args = dict(client_id=c.id, location_id=loc.id, summary="Work", flat_rate="100", interval_months="6", first_due="2027-03-01")
        args.update(kw)
        with pytest.raises(ServiceError, match=msg):
            mp.create_plan(org, user=admin_user, **args)
    assert len(mp.list_plans(org)) == 1  # nothing partial was saved
    # another company's customer cannot be planned for
    with pytest.raises(ServiceError):
        mp.create_plan("default", user=admin_user, client_id=c.id, location_id=loc.id, summary="x", flat_rate="1",
                       interval_months="1", first_due="2027-01-01")
    with pytest.raises(ServiceError, match="Not found"):
        mp.get("default", first["id"])


def test_generation_makes_one_flat_rate_call_per_due_date_never_twice_and_skips_a_long_lapse(app, world):
    org, admin_user = world["org"], world["admin"]
    today = local_today()
    plan = _plan(world, first=today, months="3")
    pid = plan["id"]
    future = _plan(world, "Later", first=today + timedelta(days=10))
    r1 = mp.generate_due(org, user=admin_user, today=today)
    assert len(r1["made"]) == 1 and r1["made"][0].pricing_mode == "FLAT_RATE" and r1["made"][0].flat_rate_amount == D("450.00")
    assert r1["made"][0].summary.endswith(f"(maintenance {today.isoformat()})")
    r2 = mp.generate_due(org, user=admin_user, today=today)  # a second run, or a second tab
    assert r2 == {"made": [], "found": []} and ServiceWorkOrder.query.filter_by(organization_id=org).count() == 1
    assert mp.get(org, pid)["next_due"] == mp.add_months(today, 3).isoformat() and mp.get(org, pid)["visits"] == 1
    assert mp.get(org, future["id"])["next_due"] == (today + timedelta(days=10)).isoformat()  # not due: untouched
    # the plan state was not saved after the call was made (a crash): the next run finds that call instead of making another
    row = ScopedSetting.query.filter_by(setting_key=mp.PREFIX + pid).one()
    import json
    data = json.loads(row.value_json)
    data["next_due"], data["visits"] = today.isoformat(), 0
    row.value_json = json.dumps(data)
    db.session.commit()
    r3 = mp.generate_due(org, user=admin_user, today=today)
    assert r3["made"] == [] and len(r3["found"]) == 1 and ServiceWorkOrder.query.filter_by(organization_id=org).count() == 1
    # a plan nobody ran for a year makes ONE call, then moves on and says how many dates it skipped
    old = _plan(world, "Lapsed", first=today - timedelta(days=400), months="3")
    r4 = mp.generate_due(org, user=admin_user, today=today)
    assert len(r4["made"]) == 1
    got = mp.get(org, old["id"])
    assert date.fromisoformat(got["next_due"]) > today and got["skipped"] >= 3
    # paused or ended plans make nothing; another company's run never touches ours
    mp.set_status(org, old["id"], mp.PAUSED, user=admin_user)
    mp.set_status(org, pid, mp.ENDED, user=admin_user)
    mp.set_status(org, future["id"], mp.ENDED, user=admin_user)
    assert mp.generate_due(org, user=admin_user, today=today + timedelta(days=800)) == {"made": [], "found": []}
    assert mp.generate_due("default", user=admin_user, today=today + timedelta(days=800)) == {"made": [], "found": []}
    with pytest.raises(ServiceError, match="cannot be restarted"):
        mp.set_status(org, pid, mp.ACTIVE, user=admin_user)


def test_changing_a_plan_prices_later_visits_only_and_refuses_a_stale_page(app, world):
    org, admin_user = world["org"], world["admin"]
    today = local_today()
    plan = _plan(world, first=today)
    mp.generate_due(org, user=admin_user, today=today)
    visit = ServiceWorkOrder.query.filter_by(organization_id=org).one()
    after = mp.get(org, plan["id"])
    with pytest.raises(ServiceError, match="visit was made"):
        mp.change(org, plan["id"], user=admin_user, flat_rate="500", interval_months="12", summary="Furnace", expect_next_due=plan["next_due"])
    changed = mp.change(org, plan["id"], user=admin_user, flat_rate="500", interval_months="6", summary="Furnace deluxe", expect_next_due=after["next_due"])
    assert (changed["flat_rate"], changed["interval_months"]) == ("500.00", 6)
    assert db.session.get(ServiceWorkOrder, visit.id).flat_rate_amount == D("450.00")  # the visit already made keeps its price
    with pytest.raises(ServiceError, match="Price"):
        mp.change(org, plan["id"], user=admin_user, flat_rate="oops", interval_months="6", summary="x")
    with pytest.raises(ServiceError, match="stale|changed after you opened"):
        mp.set_status(org, plan["id"], mp.PAUSED, user=admin_user, expect_status="PAUSED")


def test_a_generated_visit_runs_in_the_field_and_is_invoiced_once_at_the_flat_price(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Maint Tech", "maint.tech@example.invalid", True)
    rate = _rated(org, admin_user, tech, "28")
    today = local_today()
    plan = _plan(world, "Boiler", first=today, tech=tech)
    for _ in range(2):  # the office presses the button twice
        _fresh()
        admin = _client_for(app, admin_user)
        admin.post("/service/maintenance/generate", follow_redirects=True)
    order = ServiceWorkOrder.query.filter_by(organization_id=org).one()
    assert order.assigned_user_id == tech.id and order.flat_rate_amount == D("450.00")
    _fresh()
    phone = _client_for(app, tech)
    today_page = phone.get("/field/today")
    assert b"Boiler annual service" in today_page.data and b"450.00" not in today_page.data  # the phone sees the work, not the price
    phone.post(f"/field/service/{order.id}/start", data={"seen_status": "SCHEDULED"})
    for _ in range(2):
        phone.post(f"/field/service/{order.id}/entry/time", data={"hours": "3", "note": "Annual", "submission_token": "mt-1"})
    phone.post(f"/field/service/{order.id}/done", data={})
    _fresh()
    admin = _client_for(app, admin_user)
    for e in ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=order.id, status="SUBMITTED").all():
        admin.post(f"/service/{order.id}/entries/{e.id}/review", data={"decision": "approve"}, follow_redirects=True)
    admin.post(f"/service/{order.id}/customer-approval", data={"approved_by": "Pat Owner", **_state(order.id)}, follow_redirects=True)
    for _ in range(2):
        admin.post(f"/service/{order.id}/invoice", data={**_state(order.id)}, follow_redirects=True)
    _fresh()
    inv = ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=order.id).one()
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("450.00"), D("58.50"), D("508.50"))
    money = sj.profit(org, order.id)
    assert money["state"] == "OK" and money["revenue"] == D("450.00") and money["labour_cost"] == (D("3") * rate).quantize(D("0.01"))
    # next year's visit is a separate call and a separate invoice, and this one is still the only one now
    assert mp.get(org, plan["id"])["next_due"] == mp.add_months(today, 12).isoformat()
    assert ServiceJobInvoice.query.filter_by(organization_id=org).count() == 1


def test_the_plan_screens_are_office_only_and_another_company_sees_nothing(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    c, loc, _ = _party(org, "Screen")
    r = admin.post("/service/maintenance/new", data={"client_id": str(c.id), "location_id": str(loc.id), "summary": "Hot water tank flush",
                                                      "flat_rate": "180", "interval_months": "12", "first_due": "2027-06-01",
                                                      "submission_token": "scr-1"}, follow_redirects=True)
    assert r.status_code == 200 and b"Hot water tank flush" in r.data
    admin.post("/service/maintenance/new", data={"client_id": str(c.id), "location_id": str(loc.id), "summary": "Hot water tank flush",
                                                  "flat_rate": "180", "interval_months": "12", "first_due": "2027-06-01",
                                                  "submission_token": "scr-1"}, follow_redirects=True)
    assert len(mp.list_plans(org)) == 1
    pid = mp.list_plans(org)[0]["id"]
    assert b"Plan updated" in admin.post(f"/service/maintenance/{pid}/pause", data={"seen_status": "ACTIVE"}, follow_redirects=True).data
    stale = admin.post(f"/service/maintenance/{pid}/pause", data={"seen_status": "ACTIVE"}, follow_redirects=True)  # a second tab, stale
    assert b"changed after you opened" in stale.data and mp.get(org, pid)["status"] == "PAUSED"
    assert admin.post(f"/service/maintenance/{pid}/explode", data={}).status_code == 404
    tech = _add(admin, "Plan Tech", "plan.tech@example.invalid", True)
    _fresh()
    phone = _client_for(app, tech)
    for method, url in (("get", "/service/maintenance"), ("post", "/service/maintenance/generate"),
                        ("post", f"/service/maintenance/{pid}/end"), ("post", "/service/maintenance/new")):
        assert getattr(phone, method)(url).status_code in (302, 403, 404), url
    assert mp.get(org, pid)["status"] == "PAUSED"
