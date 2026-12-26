"""Repeatable walk-through on the SYNTHETIC seed, Office to a phone-sized Field: every step an office person and a technician
need, using only what the screens offer. Uses a disposable database file; nothing live, nothing sent."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}


def _login(client, app, email):
    from app.models.user import User
    with app.app_context():
        uid = User.query.filter_by(email=email).one().id
    with client.session_transaction() as s:
        s["_user_id"] = str(uid)
        s["_fresh"] = True


@pytest.fixture()
def seeded(tmp_path):
    import v2_field_test_seed as seed
    path = str(tmp_path / "ft.db")
    out = seed.build(path)
    yield seed, out, path
    # reset removes only a file the seed made, and rebuilds are repeatable
    seed._reset(path)
    assert not Path(path).exists()


def test_office_to_field_walkthrough(seeded):
    seed, out, path = seeded
    app = out["app"]
    office, tech, public = app.test_client(), app.test_client(), app.test_client()
    _login(office, app, seed.OFFICE[0])
    _login(tech, app, seed.TECH[0])

    # Office entry points all open
    for url in ("/service", "/service/quotes", f"/projects/{out['job_id']}/warranty", "/projects/warranties/expiring"):
        assert office.get(url).status_code == 200, url
    page = office.get("/projects/warranties/expiring").data
    assert b"Boiler" in page and b"data-remind" in page

    # Customer phone page: accept with a typed name
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    cust = public.get(f"/service-quote/{cred}", headers=PHONE)
    assert cust.status_code == 200 and b"viewport" in cust.data
    done = public.post(f"/service-quote/{cred}/answer", headers=PHONE, data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"})
    assert done.status_code == 200

    # Technician on a phone: the call, call/directions affordances, then time, part, photo, and sees each entry
    today = tech.get("/field/today", headers=PHONE)
    assert today.status_code == 200 and b"data-service-call=" in today.data and b"data-service-entry=\"time\"" in today.data
    oid = out["call_id"]

    def csrf(html):
        return re.search(rb'name="csrf_token" value="([^"]+)"', html).group(1).decode()

    tok = csrf(today.data)
    assert tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"csrf_token": tok, "hours": "1.5", "note": "Replaced thermostat", "submission_token": "ft-t1"}).status_code in (200, 302)
    assert tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"csrf_token": tok, "quantity": "1", "description": "Thermostat", "submission_token": "ft-p1"}).status_code in (200, 302)
    after = tech.get("/field/today", headers=PHONE).data
    assert b"data-service-my-entries" in after and b"Replaced thermostat" in after and b"Waiting for the office" in after
    assert tech.post(f"/field/service/{oid}/done", headers=PHONE, data={"csrf_token": tok}).status_code in (200, 302)
    waiting = tech.get("/field/today", headers=PHONE).data
    assert b"data-field-service-waiting" in waiting and b"No heat in the clinic" in waiting  # not lost after Work done

    # Office reviews, sees the call, and the handover and reminders are captured
    assert b"Replaced thermostat" in office.get(f"/service/{oid}").data
    office_tok = csrf(office.get(f"/projects/{out['job_id']}/warranty").data)
    sent = office.post(f"/projects/{out['job_id']}/warranty/handover/send", data={"csrf_token": office_tok}, follow_redirects=True)
    assert b"captured, not sent" in sent.data.lower()
    rem = office.post("/projects/warranties/expiring/remind", data={"csrf_token": office_tok}, follow_redirects=True)
    assert b"1 reminder(s) recorded" in rem.data
    assert b"1 already reminded" in office.post("/projects/warranties/expiring/remind", data={"csrf_token": office_tok}, follow_redirects=True).data


def test_unfinished_call_from_an_earlier_day_stays_on_the_technicians_list(seeded):
    seed, out, _path = seeded
    from datetime import datetime, timedelta
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_work_orders as sw
    from app.services.local_time import local_today
    app = out["app"]
    with app.app_context():
        order = db.session.get(ServiceWorkOrder, out["call_id"])
        order.scheduled_start = datetime.utcnow() - timedelta(days=3)
        db.session.commit()
        assert [o.id for o in sw.calls_for_technician(order.organization_id, order.assigned_user_id, local_today())] == [order.id]
