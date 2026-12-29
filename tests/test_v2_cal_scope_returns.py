"""Calendar scope and project filter ride through every appointment page and return (Codex cal296/307/308). Synthetic only."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from lxml import html as lx

from app import db
from app.models.appointment import CompanyAppointment
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_field_time_labour_2026_10_22 import BEN, _client, _setup
from tests.test_work_time_fg035 import app  # noqa: F401

TODAY = local_today()


@pytest.fixture
def world(app):
    return _setup()


def _q(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _form_fields(page):
    doc = lx.fromstring(page)
    return {i.get("name"): i.get("value") for i in doc.xpath('//form[@data-appointment-form]//input[@type="hidden"]')}


def test_my_calendar_with_a_project_filter_keeps_my_scope_and_project_through_new_save_and_back(app, world):
    _ben, _kevin, project, _a = world
    c = _client(app, BEN)
    week = c.get(f"/schedule?view=week&project_id={project.id}&scope=mine&year={TODAY.year}&month={TODAY.month}&day={TODAY.day}")
    doc = lx.fromstring(week.get_data(as_text=True))
    links = doc.xpath('//a[contains(@href, "/appointments/new")]/@href')
    assert links, (week.status_code, [h for h in doc.xpath('//a/@href')][:15])
    for href in links:
        q = _q(href)
        assert q.get("scope") == "mine" and q.get("cal_project") == str(project.id) and q.get("project_id") == str(project.id), href
    new = c.get(links[0])
    page = new.get_data(as_text=True)
    hidden = _form_fields(page)
    assert hidden.get("scope") == "mine" and hidden.get("cal_project") == str(project.id)
    back_links = [h for h in lx.fromstring(page).xpath("//a/@href") if h.startswith("/schedule?")]
    assert back_links and all(_q(h).get("scope") == "mine" and _q(h).get("project_id") == str(project.id) for h in back_links), back_links
    posted = c.post("/schedule/appointments/new", data={**hidden, "title": "Personal block", "appointment_type": "GENERAL",
                    "appointment_date": TODAY.isoformat(), "start_time": "09:00", "end_time": "10:00", "visibility": "PERSONAL",
                    "project_id": str(project.id), "assigned_user_id": ""})
    assert posted.status_code == 302, posted.get_data(as_text=True)[:400]
    q = _q(posted.headers["Location"])
    assert q.get("scope") == "mine" and q.get("project_id") == str(project.id)
    shown = c.get(posted.headers["Location"]).get_data(as_text=True)
    assert "Personal block" in shown


def test_company_view_and_plain_my_calendar_keep_their_own_returns(app, world):
    _ben, _kevin, project, _a = world
    c = _client(app, BEN)
    company = lx.fromstring(c.get(f"/schedule?view=week&project_id={project.id}&scope=company").get_data(as_text=True))
    for href in company.xpath('//a[contains(@href, "/appointments/new")]/@href'):
        assert _q(href).get("scope") == "company"
    plain = lx.fromstring(c.get("/schedule?view=week").get_data(as_text=True))
    for href in plain.xpath('//a[contains(@href, "/appointments/new")]/@href'):
        q = _q(href)
        assert "scope" not in q and "cal_project" not in q


def test_edit_back_save_and_cancel_from_the_hour_grid_keep_scope_and_project(app, world):
    ben, _kevin, project, _a = world
    c = _client(app, BEN)
    appt = CompanyAppointment(organization_id=ORG, title="Grid meeting", appointment_type="GENERAL", appointment_date=TODAY,
                              start_time=__import__("datetime").time(9, 0), end_time=__import__("datetime").time(10, 0),
                              visibility="COMPANY", status="ACTIVE", project_id=project.id, created_by_user_id=ben.id, assigned_user_id=ben.id)
    db.session.add(appt)
    db.session.commit()
    for scope in ("company", "mine"):
        grid = lx.fromstring(c.get(f"/schedule?view=week&project_id={project.id}&scope={scope}&year={TODAY.year}"
                                   f"&month={TODAY.month}&day={TODAY.day}").get_data(as_text=True))
        href = next(h for h in grid.xpath(f'//a[contains(@href, "/appointments/{appt.id}")]/@href'))
        q = _q(href)
        assert q.get("scope") == scope and q.get("cal_project") == str(project.id) and q.get("back") == "week", href
        page = c.get(href).get_data(as_text=True)
        hidden = _form_fields(page)
        assert hidden.get("scope") == scope and hidden.get("cal_project") == str(project.id)
        back = [h for h in lx.fromstring(page).xpath("//a/@href") if h.startswith("/schedule?")]
        assert back and all(_q(h).get("project_id") == str(project.id) and _q(h).get("scope") == scope for h in back), back


def test_edit_save_and_cancel_return_to_the_same_scope_and_project(app, world):
    from datetime import time

    ben, _kevin, project, _a = world
    c = _client(app, BEN)
    for scope in ("company", "mine"):
        appt = CompanyAppointment(organization_id=ORG, title=f"Return {scope}", appointment_type="GENERAL", appointment_date=TODAY,
                                  start_time=time(9, 0), end_time=time(10, 0), visibility="COMPANY", status="ACTIVE",
                                  project_id=project.id, created_by_user_id=ben.id, assigned_user_id=ben.id)
        db.session.add(appt)
        db.session.commit()
        url = f"/schedule/appointments/{appt.id}?back=week&scope={scope}&cal_project={project.id}"
        page = c.get(url).get_data(as_text=True)
        hidden = _form_fields(page)
        saved = c.post(url, data={**hidden, "title": f"Return {scope} edited", "appointment_type": "GENERAL",
                                  "appointment_date": TODAY.isoformat(), "start_time": "09:00", "end_time": "10:00",
                                  "visibility": "COMPANY", "project_id": str(project.id), "assigned_user_id": str(ben.id)})
        assert saved.status_code == 302, saved.get_data(as_text=True)[:300]
        q = _q(saved.headers["Location"])
        assert q.get("scope") == scope and q.get("project_id") == str(project.id) and q.get("view") == "week", saved.headers["Location"]
        fresh = lx.fromstring(c.get(url).get_data(as_text=True))
        cancel = {i.get("name"): i.get("value") for i in fresh.xpath('//form[contains(@class,"appt-cancel-form")]//input')}
        gone = c.post(f"/schedule/appointments/{appt.id}/cancel", data=cancel)
        assert gone.status_code == 302
        q = _q(gone.headers["Location"])
        assert q.get("scope") == scope and q.get("project_id") == str(project.id) and q.get("view") == "week", gone.headers["Location"]
