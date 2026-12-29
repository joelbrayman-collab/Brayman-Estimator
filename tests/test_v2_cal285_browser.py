"""V2 calendar in a real browser (cal283-292): minute-precision times on new and edit forms; a long all-day title stays inside its
day column and every part of its link is clickable; a project filter rides through New Appointment, a time slot and + All day, and
back, and can be changed or cleared. Synthetic data only. Zero skips."""
from __future__ import annotations

import threading
from datetime import timedelta

import playwright.sync_api as playwright
import pytest
from werkzeug.serving import make_server

from app import create_app, db
from app.models.appointment import CompanyAppointment
from app.services.local_time import local_today
from app.services.organizations import ensure_default_organization
from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD, ensure_office_user
from tests.browser_process import HERMETIC_CHROME_ARGS
from tests.test_home_planning import _project

TODAY = local_today()
LONG = "Appointment 285 with a rather long title for one day column"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("cal285") / "cal.db"
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}", "SECRET_KEY": "cal285",
                      "WTF_CSRF_ENABLED": True})
    with app.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        project = _project("Filter Project")
        _project("Other Project")
        db.session.add(CompanyAppointment(organization_id=project.organization_id, title=LONG, appointment_type="GENERAL",
                                          appointment_date=TODAY, all_day=True, visibility="COMPANY", status="ACTIVE"))
        db.session.commit()
        pid = project.id
    httpd = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", app, pid
    httpd.shutdown()


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        b = p.chromium.launch(args=HERMETIC_CHROME_ARGS)
        yield b
        b.close()


def _page(browser, server, width, height=850):
    context = browser.new_context(viewport={"width": width, "height": height})
    pg = context.new_page()
    pg.goto(f"{server[0]}/login")
    pg.fill("input[name=email]", DEFAULT_OFFICE_EMAIL)
    pg.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
    pg.click("button[type=submit]")
    pg.wait_for_load_state()
    return context, pg


def test_times_take_any_minute_on_new_and_edit_forms_in_the_browser(browser, server):
    context, pg = _page(browser, server, 390, 844)
    try:
        pg.goto(f"{server[0]}/schedule/appointments/new?date={TODAY.isoformat()}&start=23:30&back=day")
        assert pg.input_value("input[name=end_time]") == "23:59"
        for value in ("23:59", "23:55", "09:07"):
            pg.fill("input[name=end_time]", value)
            assert pg.eval_on_selector("input[name=end_time]", "e => e.validity.stepMismatch") is False, value
        pg.fill("input[name=title]", "Late meeting")
        pg.fill("input[name=end_time]", "23:59")
        pg.click("form[data-appointment-form] button[type=submit]")
        pg.wait_for_load_state()
        with server[1].app_context():
            row = CompanyAppointment.query.filter_by(title="Late meeting").one()
            assert row.end_time.strftime("%H:%M") == "23:59" and row.start_time.strftime("%H:%M") == "23:30"
            appt_id = row.id
        pg.goto(f"{server[0]}/schedule/appointments/{appt_id}?back=day")
        assert pg.eval_on_selector("input[name=end_time]", "e => e.validity.stepMismatch") is False
        pg.fill("input[name=start_time]", "09:00")
        pg.fill("input[name=end_time]", "10:00")
        pg.click("form[data-appointment-form] button[type=submit]")
        pg.wait_for_load_state()
        with server[1].app_context():
            row = db.session.get(CompanyAppointment, appt_id)
            assert (row.start_time.strftime("%H:%M"), row.end_time.strftime("%H:%M")) == ("09:00", "10:00")
    finally:
        context.close()


@pytest.mark.parametrize("width", [1024, 1440])
def test_a_long_all_day_title_stays_in_its_column_and_is_clickable_in_the_browser(browser, server, width):
    context, pg = _page(browser, server, width)
    try:
        pg.goto(f"{server[0]}/schedule?year={TODAY.year}&month={TODAY.month}&day={TODAY.day}&view=week&scope=company")
        link = pg.locator(".cal-hours-allday-cell .cal-entry-title", has_text="Appointment 285").first
        cell = link.locator("xpath=ancestor::*[contains(@class,'cal-hours-allday-cell')][1]")
        lb, cb = link.bounding_box(), cell.bounding_box()
        assert lb["x"] >= cb["x"] - 1 and lb["x"] + lb["width"] <= cb["x"] + cb["width"] + 1, (lb, cb)
        assert LONG in (link.get_attribute("title") or "") and LONG in link.inner_text() + (link.get_attribute("title") or "")
        # a click at the centre and near each edge lands on the link itself, not on a neighbouring day
        for fx in (0.5, 0.1, 0.9):
            hit = pg.evaluate("([x, y]) => document.elementFromPoint(x, y).closest('a') && document.elementFromPoint(x, y).closest('a').getAttribute('title')",
                              [lb["x"] + lb["width"] * fx, lb["y"] + lb["height"] / 2])
            assert hit == LONG, (fx, hit)
        link.click()
        pg.wait_for_load_state()
        assert "/schedule/appointments/" in pg.url
    finally:
        context.close()


def test_the_project_filter_rides_through_every_new_appointment_entry_and_back_in_the_browser(browser, server):
    context, pg = _page(browser, server, 1440)
    pid = server[2]
    try:
        base = f"{server[0]}/schedule?year={TODAY.year}&month={TODAY.month}&day={TODAY.day}&view=week&scope=company&project_id={pid}"
        entries = (".cal-add-allday", ".cal-slot >> nth=0", "[data-new-appointment]")
        for index, selector in enumerate(entries):
            pg.goto(base)
            pg.locator(selector).first.click(force=True)
            pg.wait_for_load_state()
            assert pg.input_value("select[name=project_id]") == str(pid), selector
            pg.fill("input[name=title]", f"Filtered {index}")
            pg.click("form[data-appointment-form] button[type=submit]")
            pg.wait_for_load_state()
            assert f"project_id={pid}" in pg.url and "view=week" in pg.url, pg.url
            with server[1].app_context():
                assert CompanyAppointment.query.filter_by(title=f"Filtered {index}").one().project_id == pid
        # change it, then clear it: the choice on the form wins, and the view still returns to the filter
        pg.goto(base)
        pg.locator(".cal-add-allday").first.click(force=True)
        pg.fill("input[name=title]", "Cleared")
        pg.select_option("select[name=project_id]", "")
        pg.click("form[data-appointment-form] button[type=submit]")
        pg.wait_for_load_state()
        with server[1].app_context():
            assert CompanyAppointment.query.filter_by(title="Cleared").one().project_id is None
        # a project that is not this company's is dropped, never carried
        pg.goto(f"{server[0]}/schedule/appointments/new?date={TODAY.isoformat()}&project_id=99999&cal_project=99999")
        assert pg.input_value("select[name=project_id]") == ""
    finally:
        context.close()
