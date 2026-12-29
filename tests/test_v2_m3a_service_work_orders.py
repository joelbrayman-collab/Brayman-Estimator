"""V2 M3-A acceptance: service calls (quick job, dispatch, urgent), isolation between companies, state rules. Synthetic data."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.organization import Organization
from app.models.user import User, UserMembership
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import ensure_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared fixture)

pytestmark = pytest.mark.no_office_auth
OTHER = "ORG-SYNTH-2"


@pytest.fixture
def world(app):
    boss = ensure_office_user()
    tech = User(email="tech@example.com", display_name="Tess Tech", password_hash="x", is_active=True)
    db.session.add(tech)
    db.session.add(Organization(id=OTHER, legal_name="Second Co Ltd", display_name="Second Co"))
    db.session.flush()
    db.session.add(UserMembership(user_id=tech.id, organization_id=ORG, is_active=True))
    c1 = Client(organization_id=ORG, name="Alder Homes")
    c2 = Client(organization_id=OTHER, name="Alder Homes")  # same name in another company
    db.session.add_all([c1, c2])
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c1.id, label="Main house", is_service=True)
    loc2 = ClientLocation(organization_id=OTHER, client_id=c2.id, label="Main house", is_service=True)
    con = ClientContact(organization_id=ORG, client_id=c1.id, name="Pat Alder")
    db.session.add_all([loc, loc2, con])
    db.session.commit()
    return dict(boss=boss, tech=tech, c1=c1, c2=c2, loc=loc, loc2=loc2, con=con)


def _new(w, **kw):
    return sw.create(ORG, user=w["boss"], client_id=w["c1"].id, location_id=w["loc"].id, summary="Leaking tap", **kw)


def test_quick_job_and_urgent_dispatch_in_one_step(app, world):
    start = datetime(2026, 12, 26, 9, 0)
    o = _new(world, urgency="URGENT", assign_to=world["tech"].id, start=start, contact_id=world["con"].id)
    assert o.number == "SC-0001" and o.status == "SCHEDULED" and o.urgency == "URGENT"
    assert o.assigned_name == "Tess Tech" and o.scheduled_start == start
    assert [e.action for e in sw.history(ORG, o)] == ["logged", "assigned"]
    assert _new(world).number == "SC-0002"


def test_isolation_between_companies(app, world):
    with pytest.raises(sw.ServiceError, match="customer"):
        sw.create(ORG, user=world["boss"], client_id=world["c2"].id, location_id=world["loc2"].id, summary="x")
    with pytest.raises(sw.ServiceError, match="service addresses"):  # location of another company
        sw.create(ORG, user=world["boss"], client_id=world["c1"].id, location_id=world["loc2"].id, summary="x")
    o = _new(world)
    with pytest.raises(sw.ServiceError, match="Not found"):
        sw.get(OTHER, o.id)
    with pytest.raises(sw.ServiceError, match="Not found"):
        sw.cancel(OTHER, o.id, user=world["boss"], reason="nope")
    assert sw.list_orders(OTHER) == []
    with pytest.raises(sw.ServiceError, match="works in this company"):  # a person who is not a member here
        sw.assign(ORG, o.id, user=world["boss"], assign_to=999, start=datetime(2026, 12, 26, 9, 0))


def test_conflicts_warn_and_can_be_confirmed_and_reschedule_moves_the_same_slot(app, world):
    t = datetime(2026, 12, 26, 9, 0)
    a = _new(world, assign_to=world["tech"].id, start=t)
    b = _new(world)
    with pytest.raises(sw.ServiceError, match="already booked"):
        sw.assign(ORG, b.id, user=world["boss"], assign_to=world["tech"].id, start=t + timedelta(minutes=30))
    sw.assign(ORG, b.id, user=world["boss"], assign_to=world["tech"].id, start=t + timedelta(minutes=30), confirm_conflict=True)
    sw.assign(ORG, a.id, user=world["boss"], assign_to=world["tech"].id, start=t + timedelta(days=1))  # moves; no clash with itself
    assert sw.get(ORG, a.id).scheduled_start == t + timedelta(days=1)
    assert [e.action for e in sw.history(ORG, a)] == ["logged", "assigned", "rescheduled"]


def test_state_rules_pricing_and_completion(app, world):
    o = _new(world, assign_to=world["tech"].id, start=datetime(2026, 12, 26, 9, 0))
    with pytest.raises(sw.ServiceError, match="cannot move"):
        sw.advance(ORG, o.id, "COMPLETED", user=world["boss"], via_control=True)
    sw.advance(ORG, o.id, "IN_PROGRESS", user=world["boss"])
    sw.advance(ORG, o.id, "AWAITING_APPROVAL", user=world["boss"])
    sw.advance(ORG, o.id, "IN_PROGRESS", user=world["boss"], note="customer changed scope")  # back to work
    sw.advance(ORG, o.id, "AWAITING_APPROVAL", user=world["boss"])
    with pytest.raises(sw.ServiceError, match="by hand"):                       # a plain move can never confirm
        sw.advance(ORG, o.id, "CONFIRMED", user=world["boss"])
    sw.advance(ORG, o.id, "CONFIRMED", user=world["boss"], via_control=True)
    with pytest.raises(sw.ServiceError, match="flat rate or time"):
        sw.advance(ORG, o.id, "COMPLETED", user=world["boss"], via_control=True)
    with pytest.raises(sw.ServiceError, match="more than zero"):
        sw.set_pricing(ORG, o.id, user=world["boss"], mode="FLAT_RATE", flat_rate="0")
    sw.set_pricing(ORG, o.id, user=world["boss"], mode="FLAT_RATE", flat_rate="$185.00")
    assert sw.get(ORG, o.id).flat_rate_amount == Decimal("185.00")
    with pytest.raises(sw.ServiceError, match="pricing cannot be changed"):    # fixed once the customer has approved at this price
        sw.set_pricing(ORG, o.id, user=world["boss"], mode="FLAT_RATE", flat_rate="660")
    with pytest.raises(sw.ServiceError, match="by hand"):
        sw.advance(ORG, o.id, "COMPLETED", user=world["boss"])
    sw.advance(ORG, o.id, "COMPLETED", user=world["boss"], via_control=True)
    with pytest.raises(sw.ServiceError, match="can no longer be cancelled"):
        sw.cancel(ORG, o.id, user=world["boss"], reason="oops")


def test_cancel_needs_a_reason_keeps_the_record_and_frees_the_slot(app, world):
    t = datetime(2026, 12, 26, 9, 0)
    o = _new(world, assign_to=world["tech"].id, start=t)
    with pytest.raises(sw.ServiceError, match="why"):
        sw.cancel(ORG, o.id, user=world["boss"], reason=" ")
    sw.cancel(ORG, o.id, user=world["boss"], reason="Customer fixed it")
    o = sw.get(ORG, o.id)
    assert o.status == "CANCELLED" and o.cancel_reason == "Customer fixed it" and o.scheduled_start is None
    assert sw.conflicts(ORG, world["tech"].id, t) == []  # slot released
    assert sw.history(ORG, o)[-1].action == "cancelled" and len(sw.history(ORG, o)) == 3
    with pytest.raises(sw.ServiceError, match="cannot move|cannot be rescheduled"):
        sw.assign(ORG, o.id, user=world["boss"], assign_to=world["tech"].id, start=t)


def test_migration_adds_only_new_empty_tables_and_follows_m2a(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from app import create_app

    db_path = tmp_path / "disposable.db"
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_path}"})
    cfg = Config("migrations/alembic.ini" if __import__("os").path.exists("migrations/alembic.ini") else "alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    with application.app_context():
        assert ScriptDirectory.from_config(cfg).get_revision("k0c3d6f9a2b4").down_revision == "j9b2c5e8f1a3"
        command.upgrade(cfg, "j9b2c5e8f1a3")
        engine = sa.create_engine(f"sqlite:///{db_path}")
        before = set(sa.inspect(engine).get_table_names())
        assert "service_work_orders" not in before
        command.upgrade(cfg, "k0c3d6f9a2b4")
        command.upgrade(cfg, "k0c3d6f9a2b4")  # idempotent
        insp = sa.inspect(engine)
        assert set(insp.get_table_names()) - before == {"service_work_orders", "service_work_order_events"}
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT COUNT(*) FROM service_work_orders")).scalar() == 0
        assert {c["name"] for c in insp.get_columns("service_work_orders")} >= {"organization_id", "number", "location_id"}


# ---- V2-059 regression: the office types its own clock; conflicts must be found across booked and immediate dispatch ----

def _client(app):
    from tests.auth_fixtures import login_office_user
    c = app.test_client()
    login_office_user(c)
    return c


def test_booked_9am_toronto_conflicts_with_immediate_dispatch_at_14_utc(app, world, monkeypatch):
    """Dec 26 09:00 Toronto (EST, UTC-5) is 14:00 UTC. A booking typed in the office is stored as 14:00 UTC, so an immediate dispatch
    at 14:00 UTC to the same technician is a conflict (it used to miss it: 09:00 was stored as if it were UTC)."""
    c = _client(app)
    data = {"client_id": world["c1"].id, "location_id": world["loc"].id, "summary": "Booked job",
            "assign_to": world["tech"].id, "start": "2026-12-26T09:00"}
    assert c.post("/service/new", data=data, follow_redirects=False).status_code == 302
    booked = sw.list_orders(ORG)[0]
    assert booked.scheduled_start == datetime(2026, 12, 26, 14, 0)
    clash = sw.conflicts(ORG, world["tech"].id, datetime(2026, 12, 26, 14, 0))
    assert [o.id for o in clash] == [booked.id]
    import app.services.service_work_orders as mod

    monkeypatch.setattr(mod, "_now", lambda: datetime(2026, 12, 26, 14, 0))
    with pytest.raises(sw.ServiceError, match="already booked"):
        sw.create(ORG, user=world["boss"], client_id=world["c1"].id, location_id=world["loc"].id, summary="Burst pipe",
                  urgency="URGENT", assign_to=world["tech"].id)
    assert len(sw.list_orders(ORG)) == 1  # the refused call was not left behind


def test_screens_show_the_company_clock_not_utc(app, world):
    c = _client(app)
    o = _new(world, assign_to=world["tech"].id, start=datetime(2026, 12, 26, 14, 0))
    assert b"26 Dec 2026 09:00" in c.get(f"/service/{o.id}").data
    assert b"26 Dec 09:00" in c.get("/service").data
    assert "2026-12-26 09:00" in sw.history(ORG, o)[-1].note


def test_a_refused_double_booking_keeps_what_was_typed_and_confirms_in_one_step(app, world):
    c = _client(app)
    _new(world, assign_to=world["tech"].id, start=datetime(2026, 12, 26, 14, 0))
    data = {"client_id": world["c1"].id, "location_id": world["loc"].id, "contact_id": world["con"].id, "summary": "Second job",
            "assign_to": world["tech"].id, "start": "2026-12-26T09:30", "urgency": "URGENT"}
    r = c.post("/service/new", data=data)
    html = r.data.decode()
    assert r.status_code == 200 and "already booked" in html
    assert f'value="{world["tech"].id}" selected' in html and f'value="{world["con"].id}" selected' in html
    assert f'value="{world["loc"].id}" selected' in html and 'value="2026-12-26T09:30"' in html and 'value="URGENT" selected' in html
    assert len(sw.list_orders(ORG)) == 1
    r = c.post("/service/new", data=dict(data, confirm_conflict="1"))
    assert r.status_code == 302 and len(sw.list_orders(ORG)) == 2


def test_a_refused_reschedule_keeps_who_and_when(app, world):
    c = _client(app)
    _new(world, assign_to=world["tech"].id, start=datetime(2026, 12, 26, 14, 0))
    other = _new(world)
    r = c.post(f"/service/{other.id}/assign", data={"assign_to": world["tech"].id, "start": "2026-12-26T10:00"})
    html = r.data.decode()
    assert r.status_code == 200 and "already booked" in html and 'value="2026-12-26T10:00"' in html
    assert f'value="{world["tech"].id}" selected' in html
    r = c.post(f"/service/{other.id}/assign", data={"assign_to": world["tech"].id, "start": "2026-12-26T10:00", "confirm_conflict": "1"})
    assert r.status_code == 302 and sw.get(ORG, other.id).scheduled_start == datetime(2026, 12, 26, 15, 0)


def test_summer_time_and_bad_input(app, world):
    c = _client(app)
    data = {"client_id": world["c1"].id, "location_id": world["loc"].id, "summary": "July job",
            "assign_to": world["tech"].id, "start": "2027-07-15T09:00"}
    c.post("/service/new", data=data)
    assert sw.list_orders(ORG)[0].scheduled_start == datetime(2027, 7, 15, 13, 0)  # EDT is UTC-4
    r = c.post("/service/new", data=dict(data, start="tomorrow morning"))
    assert b"year-month-day" in r.data


def test_field_today_lists_my_calls_and_reassignment_withdraws_them(app, world):
    from app.models.user import UserMembership as UM
    from tests.auth_fixtures import login_office_user
    tech = world["tech"]
    from app.services.auth import hash_password

    tech.password_hash = hash_password("tech-pass-123")
    db.session.commit()
    o = _new(world, urgency="URGENT", assign_to=tech.id, start=datetime(2026, 12, 26, 14, 0), contact_id=world["con"].id)
    sw.create(ORG, user=world["boss"], client_id=world["c1"].id, location_id=world["loc"].id, summary="Next day",
              assign_to=tech.id, start=datetime(2026, 12, 27, 14, 0))
    assert [x.id for x in sw.calls_for_technician(ORG, tech.id, datetime(2026, 12, 26).date())] == [o.id]
    assert sw.calls_for_technician(ORG, tech.id, datetime(2026, 12, 25).date()) == []   # 23:30 on the 25th local is 04:30 UTC on the 26th
    late = sw.create(ORG, user=world["boss"], client_id=world["c1"].id, location_id=world["loc"].id, summary="Late night",
                     assign_to=tech.id, start=datetime(2026, 12, 26, 4, 30))
    assert late.id in [x.id for x in sw.calls_for_technician(ORG, tech.id, datetime(2026, 12, 25).date())]
    boss = world["boss"]
    sw.assign(ORG, o.id, user=boss, assign_to=boss.id, start=datetime(2026, 12, 26, 14, 0))
    assert o.id not in [x.id for x in sw.calls_for_technician(ORG, tech.id, datetime(2026, 12, 26).date())]
    assert [x.id for x in sw.calls_for_technician(ORG, boss.id, datetime(2026, 12, 26).date())] == [o.id]


def test_a_stale_reschedule_is_refused_after_someone_reassigns(app, world):
    o = _new(world, assign_to=world["tech"].id, start=datetime(2026, 12, 26, 14, 0))
    sw.assign(ORG, o.id, user=world["boss"], assign_to=world["boss"].id, start=datetime(2026, 12, 26, 16, 0))
    with pytest.raises(sw.ServiceError, match="Someone else changed"):
        sw.assign(ORG, o.id, user=world["boss"], assign_to=world["tech"].id, start=datetime(2026, 12, 26, 18, 0),
                  seen_assignee=world["tech"].id)
    assert sw.get(ORG, o.id).assigned_user_id == world["boss"].id
    sw.assign(ORG, o.id, user=world["boss"], assign_to=world["tech"].id, start=datetime(2026, 12, 26, 18, 0),
              seen_assignee=world["boss"].id)


def test_field_today_screen_shows_the_call_in_company_time(app, world, monkeypatch):
    import app.routes.field as fld
    monkeypatch.setattr(fld, "local_today", lambda: datetime(2026, 12, 26).date())
    c = _client(app)
    o = _new(world, urgency="URGENT", assign_to=world["boss"].id, start=datetime(2026, 12, 26, 14, 0), contact_id=world["con"].id)
    html = c.get("/field/today").data.decode()
    assert "data-field-service-calls" in html and f'data-service-call="{o.number}"' in html
    assert "URGENT" in html and "09:00" in html and "Pat Alder" in html and "Leaking tap" in html
    sw.assign(ORG, o.id, user=world["boss"], assign_to=world["tech"].id, start=datetime(2026, 12, 26, 14, 0))
    assert "data-field-service-calls" not in c.get("/field/today").data.decode()


# ---- V2-061 calendar views and the technician's own steps ----------------------------------------------------------

def test_calendar_rows_company_my_isolation_and_project_filter(app, world):
    boss, tech = world["boss"], world["tech"]
    mine = _new(world, urgency="URGENT", assign_to=boss.id, start=datetime(2026, 12, 26, 14, 0))
    theirs = _new(world, assign_to=tech.id, start=datetime(2026, 12, 26, 18, 30))
    other_co = sw.create(OTHER, user=boss, client_id=world["c2"].id, location_id=world["loc2"].id, summary="Other company job")
    d = datetime(2026, 12, 26).date()
    company = sw.calendar_rows(ORG, d, d, boss.id, mine=False)
    assert [r["id"] for r in company] == [mine.id, theirs.id]
    assert company[0]["start_min"] == 9 * 60 and company[0]["time_label"] == "9:00 AM" and company[0]["title"].startswith("URGENT SC-")
    assert company[1]["start_min"] == 13 * 60 + 30 and company[1]["date"] == d
    assert [r["id"] for r in sw.calendar_rows(ORG, d, d, boss.id, mine=True)] == [mine.id]
    assert sw.calendar_rows(ORG, d + timedelta(days=1), d + timedelta(days=2), boss.id, mine=False) == []
    assert other_co.id not in [r["id"] for r in company] and sw.calendar_rows(OTHER, d, d, boss.id, mine=False) == []
    # late evening local belongs to the local day, not the UTC day
    late = _new(world, assign_to=boss.id, start=datetime(2026, 12, 27, 3, 30))  # 22:30 on the 26th in Toronto
    assert late.id in [r["id"] for r in sw.calendar_rows(ORG, d, d, boss.id, mine=False)]


def test_service_calls_show_on_day_week_and_month_calendar_pages(app, world):
    c = _client(app)
    o = _new(world, urgency="URGENT", assign_to=world["boss"].id, start=datetime(2026, 12, 26, 14, 0))
    for query in ("view=day&date=2026-12-26&scope=company", "view=week&date=2026-12-26&scope=company",
                  "view=month&date=2026-12-26&scope=company", "view=week&date=2026-12-26&scope=mine"):
        html = c.get("/schedule?" + query).data.decode()
        assert o.number in html and "Leaking tap" in html, query
    # another day's page does not
    assert o.number not in c.get("/schedule?view=day&date=2026-12-29&scope=company").data.decode()
    # a project's own calendar does not carry customer service calls
    assert o.number not in c.get(f"/schedule?view=week&date=2026-12-26&project_id=1").data.decode()


def test_only_the_current_assignee_can_start_or_finish_a_call(app, world):
    boss, tech = world["boss"], world["tech"]
    o = _new(world, assign_to=tech.id, start=datetime(2026, 12, 26, 14, 0))
    with pytest.raises(sw.ServiceError, match="no longer assigned to you"):
        sw.technician_advance(ORG, o.id, user=boss, to_status="IN_PROGRESS")        # not the assignee (even the boss)
    sw.technician_advance(ORG, o.id, user=tech, to_status="IN_PROGRESS", seen_status="SCHEDULED")
    with pytest.raises(sw.ServiceError, match="cannot move"):
        sw.technician_advance(ORG, o.id, user=tech, to_status="COMPLETED")           # completing stays with the office
    with pytest.raises(sw.ServiceError, match="has changed since"):
        sw.technician_advance(ORG, o.id, user=tech, to_status="AWAITING_APPROVAL", seen_status="SCHEDULED")
    # reassigned while the technician still has the page open: the old tap is refused and changes nothing
    o.status, o.assigned_user_id, o.assigned_name = "SCHEDULED", boss.id, "Boss"   # the office reassigned it and reset it
    db.session.commit()
    with pytest.raises(sw.ServiceError, match="no longer assigned to you"):
        sw.technician_advance(ORG, o.id, user=tech, to_status="IN_PROGRESS")
    assert sw.get(ORG, o.id).status == "SCHEDULED"
    assert [e.action for e in sw.history(ORG, o)].count("started") == 1


def test_another_company_cannot_move_a_call(app, world):
    tech = world["tech"]
    o = _new(world, assign_to=tech.id, start=datetime(2026, 12, 26, 14, 0))
    with pytest.raises(sw.ServiceError):
        sw.technician_advance(OTHER, o.id, user=tech, to_status="IN_PROGRESS")
    assert sw.get(ORG, o.id).status == "SCHEDULED"


def test_field_screen_buttons_follow_the_assignee(app, world, monkeypatch):
    import app.routes.field as fld
    c = _client(app)
    boss = world["boss"]
    o = _new(world, assign_to=boss.id, start=datetime(2026, 12, 26, 14, 0))
    monkeypatch.setattr(fld, "local_today", lambda: datetime(2026, 12, 26).date())
    html = c.get("/field/today").data.decode()
    assert 'data-service-step="start"' in html and "Start this job" in html
    r = c.post(f"/field/service/{o.id}/start", data={"seen_status": "SCHEDULED"}, follow_redirects=True)
    assert b"Started." in r.data and sw.get(ORG, o.id).status == "IN_PROGRESS"
    assert 'data-service-step="done"' in c.get("/field/today").data.decode()
    o2 = sw.get(ORG, o.id); o2.assigned_user_id = world["tech"].id; db.session.commit()
    r = c.post(f"/field/service/{o.id}/done", data={"seen_status": "IN_PROGRESS"}, follow_redirects=True)
    assert b"no longer assigned to you" in r.data and sw.get(ORG, o.id).status == "IN_PROGRESS"
    assert c.post(f"/field/service/{o.id}/bogus").status_code == 404


# ---- V2-061 / V2-059 regressions asked for by Codex (25 Dec): cancel leaves the calendar; Field-only people are refused /service exactly ----

def test_cancelling_a_call_removes_it_from_every_calendar_view_and_frees_the_slot(app, world):
    boss = world["boss"]
    c = _client(app)
    o = _new(world, assign_to=boss.id, start=datetime(2026, 12, 26, 14, 0))
    d = datetime(2026, 12, 26).date()
    assert [r["id"] for r in sw.calendar_rows(ORG, d, d, boss.id, mine=False)] == [o.id]
    sw.cancel(ORG, o.id, user=boss, reason="Customer fixed it")
    assert sw.calendar_rows(ORG, d, d, boss.id, mine=False) == [] and sw.calendar_rows(ORG, d, d, boss.id, mine=True) == []
    for query in ("view=day&date=2026-12-26&scope=company", "view=week&date=2026-12-26&scope=company",
                  "view=month&date=2026-12-26&scope=company", "view=day&date=2026-12-26&scope=mine"):
        assert o.number not in c.get("/schedule?" + query).data.decode(), query
    # the record and its history stay; the technician's Field Today no longer lists it; the same slot can be booked again
    assert sw.get(ORG, o.id).status == "CANCELLED" and "cancelled" in [e.action for e in sw.history(ORG, o)]
    again = _new(world, assign_to=boss.id, start=datetime(2026, 12, 26, 14, 0))
    assert [r["id"] for r in sw.calendar_rows(ORG, d, d, boss.id, mine=False)] == [again.id]
    # a cancelled call cannot be started from Field
    with pytest.raises(sw.ServiceError):
        sw.technician_advance(ORG, o.id, user=boss, to_status="IN_PROGRESS")
    # another company's cancel does not touch it
    with pytest.raises(sw.ServiceError):
        sw.cancel(OTHER, again.id, user=boss, reason="not mine")
    assert sw.get(ORG, again.id).status == "SCHEDULED"


def test_field_only_person_is_refused_service_pages_exactly_but_keeps_their_own_step(app, world):
    from app.services.access_domains import set_field_only
    from app.models.user import UserMembership as UM
    from app.services.password_reset import complete_password_reset, issue_link_without_email
    from flask import g
    tech, boss = world["tech"], world["boss"]
    from app.services.instance_authority import set_instance_owner
    bm = UM.query.filter_by(user_id=boss.id, organization_id=ORG).one()
    set_instance_owner(ORG, bm.id, boss)
    m = UM.query.filter_by(user_id=tech.id, organization_id=ORG).one()
    set_field_only(m.id, True, boss)
    o = _new(world, assign_to=tech.id, start=datetime(2026, 12, 26, 14, 0))
    path, _ = issue_link_without_email(tech)
    complete_password_reset(path.split("#", 1)[1], "A-long-synthetic-pass-2026!", confirm_password="A-long-synthetic-pass-2026!")
    g.pop("_login_user", None)
    c = app.test_client()
    assert c.post("/login", data={"email": tech.email, "password": "A-long-synthetic-pass-2026!"}).status_code == 302
    g.pop("_login_user", None)
    # office pages: redirected to Field Today (never a 200, never the call's details)
    for url in ("/service", "/service/new", f"/service/{o.id}"):
        r = c.get(url)
        assert r.status_code == 302 and r.headers["Location"].endswith("/field/today"), (url, r.status_code, r.headers.get("Location"))
    # office actions: refused outright, nothing changes
    for url, data in ((f"/service/{o.id}/assign", {"assign_to": str(boss.id)}), (f"/service/{o.id}/move", {}),
                      (f"/service/{o.id}/pricing", {"price": "1"}), (f"/service/{o.id}/cancel", {"reason": "x"}), ("/service/new", {"summary": "x"})):
        assert c.post(url, data=data).status_code == 403, url
    db.session.expire_all()
    got = sw.get(ORG, o.id)
    assert got.status == "SCHEDULED" and got.assigned_user_id == tech.id
    # what they ARE allowed: their own Start step on Field
    assert c.post(f"/field/service/{o.id}/start", data={"seen_status": "SCHEDULED"}).status_code in (302, 303)
    db.session.expire_all()
    assert sw.get(ORG, o.id).status == "IN_PROGRESS"
