"""V2 SCN-D crew243 and calendar cal255: a retired crew takes no new future dates (page and server) while its history and
corrections stay; two Office tabs on one appointment cannot overwrite or cancel what the other changed; a create form sent twice
makes one appointment while a new form makes a new one. Synthetic data only. Zero skips."""
from __future__ import annotations

from datetime import timedelta

import pytest
from lxml import html as lx

from app import db
from app.models.appointment import CompanyAppointment
from app.models.organization_crew import OrganizationCrewMember
from app.services import organization_crew as crews
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_field_time_labour_2026_10_22 import BEN, KEVIN, _client, _setup
from tests.test_work_time_fg035 import app  # noqa: F401

TODAY = local_today()


@pytest.fixture
def world(app):
    return _setup()


def _hidden(client, url, name):
    page = lx.fromstring(client.get(url).get_data(as_text=True))
    found = page.xpath(f'//input[@name="{name}"]/@value')
    return found[0] if found else None


def _members(crew_id):
    return OrganizationCrewMember.query.filter_by(organization_id=ORG, crew_id=crew_id).count()


def test_a_retired_crew_takes_no_new_future_dates_but_keeps_history_and_corrections(app, world):
    ben, kevin, _p, _a = world
    office = _client(app, BEN)
    crew = crews.create_crew(name="Crew Retire", organization_id=ORG)
    old_tab = office.get(f"/settings/crews/{crew.id}")
    assert 'data-crew-add-form="active"' in old_tab.get_data(as_text=True)
    first = crews.add_crew_member(crew.id, user_id=kevin.id, effective_from=TODAY - timedelta(days=30),
                                  effective_to=TODAY - timedelta(days=20), organization_id=ORG)
    # Office retires the crew in another tab
    assert office.post(f"/settings/crews/{crew.id}/retire").status_code == 302
    # the refreshed page no longer offers an open-ended add
    page = office.get(f"/settings/crews/{crew.id}").get_data(as_text=True)
    assert 'data-crew-add-form="retired"' in page and "data-crew-retired-note" in page
    # the older tab still carries "Add dates": it persists nothing for tomorrow
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    r = office.post(f"/settings/crews/{crew.id}/members", data={"user_id": kevin.id, "effective_from": tomorrow},
                    follow_redirects=True)
    assert "has been retired" in r.get_data(as_text=True)
    assert _members(crew.id) == 1
    for bad in ({"effective_from": tomorrow, "effective_to": (TODAY + timedelta(days=9)).isoformat()},
                {"effective_from": (TODAY - timedelta(days=5)).isoformat()},
                {"effective_from": (TODAY - timedelta(days=5)).isoformat(), "effective_to": TODAY.isoformat()}):
        office.post(f"/settings/crews/{crew.id}/members", data={"user_id": kevin.id, **bad})
    assert _members(crew.id) == 1
    with pytest.raises(crews.CrewError):
        crews.add_crew_member(crew.id, user_id=kevin.id, effective_from=tomorrow, organization_id=ORG)
    db.session.rollback()
    # a correction for days that have already passed is still allowed, and history is untouched
    office.post(f"/settings/crews/{crew.id}/members", data={
        "user_id": kevin.id, "effective_from": (TODAY - timedelta(days=15)).isoformat(),
        "effective_to": (TODAY - timedelta(days=10)).isoformat()})
    assert _members(crew.id) == 2
    day = TODAY - timedelta(days=25)
    assert [u.id for u in crews.users_on_crew_during_window(crew.id, day, day, organization_id=ORG)] == [kevin.id]
    assert db.session.get(OrganizationCrewMember, first.id).effective_to == TODAY - timedelta(days=20)


def test_a_retired_crew_cannot_be_given_new_work_and_a_field_person_cannot_change_crews(app, world):
    from app.services.schedule import ScheduleError, assign_crew, create_schedule_item
    from app.services.work_structure import add_project_element

    ben, kevin, project, _a = world
    crew = crews.create_crew(name="Crew Gone", organization_id=ORG)
    element = add_project_element(project_id=project.id, display_name="Retired crew trade", organization_id=ORG)
    item = create_schedule_item(project_id=project.id, project_work_element_id=element.id, scheduled_start=TODAY,
                                scheduled_end=TODAY + timedelta(days=2), organization_id=ORG)
    crews.retire_crew(crew.id, organization_id=ORG)
    with pytest.raises(ScheduleError):
        assign_crew(item.id, crew_id=crew.id, organization_id=ORG)
    db.session.rollback()
    field = _client(app, KEVIN)
    r = field.post(f"/settings/crews/{crew.id}/members", data={"user_id": kevin.id, "effective_from": TODAY.isoformat()})
    assert r.status_code in (302, 401, 403)
    assert _members(crew.id) == 0


def _form(**extra):
    base = {"title": "Site meeting", "appointment_type": "CLIENT_MEETING", "appointment_date": TODAY.isoformat(),
            "start_time": "09:00", "end_time": "10:00", "location": "", "notes": "", "back": "day"}
    base.update(extra)
    return base


def _make(office):
    office.post("/schedule/appointments/new", data=_form(submission_token="t-first"))
    return CompanyAppointment.query.one().id


def test_two_office_tabs_on_one_appointment_cannot_wipe_or_cancel_each_others_change(app, world):
    office = _client(app, BEN)
    appt_id = _make(office)
    url = f"/schedule/appointments/{appt_id}"
    seen_b = _hidden(office, url, "seen_revision")          # tab B opens it
    seen_a = _hidden(office, url, "seen_revision")          # tab A opens it
    assert seen_a == seen_b and seen_a
    # tab A saves a new location
    office.post(url, data=_form(location="14 Elm Street", seen_revision=seen_a))
    db.session.expire_all()
    assert db.session.get(CompanyAppointment, appt_id).location == "14 Elm Street"
    # tab B (old) edits the title: refused, nothing wiped
    r = office.post(url, data=_form(title="Renamed from B", seen_revision=seen_b), follow_redirects=True)
    assert "changed since you opened it" in r.get_data(as_text=True)
    db.session.expire_all()
    row = db.session.get(CompanyAppointment, appt_id)
    assert row.location == "14 Elm Street" and row.title == "Site meeting"
    # tab B (old) cancels the revised meeting: refused
    r = office.post(f"{url}/cancel", data={"seen_revision": seen_b}, follow_redirects=True)
    assert "changed since you opened it" in r.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(CompanyAppointment, appt_id).status == "ACTIVE"
    # no revision at all is refused too
    office.post(f"{url}/cancel", data={})
    db.session.expire_all()
    assert db.session.get(CompanyAppointment, appt_id).status == "ACTIVE"
    # reopened, B can change and cancel
    fresh = _hidden(office, url, "seen_revision")
    assert fresh != seen_b
    office.post(url, data=_form(title="Renamed from B", location="14 Elm Street", seen_revision=fresh))
    db.session.expire_all()
    assert db.session.get(CompanyAppointment, appt_id).title == "Renamed from B"
    office.post(f"{url}/cancel", data={"seen_revision": _hidden(office, url, "seen_revision")})
    db.session.expire_all()
    row = db.session.get(CompanyAppointment, appt_id)
    assert row.status == "CANCELLED"
    cancelled_events = [h.event for h in row.history].count("CANCELLED")
    # a second cancel from the same page is quiet: one cancelled event
    office.post(f"{url}/cancel", data={"seen_revision": seen_b})
    db.session.expire_all()
    assert [h.event for h in db.session.get(CompanyAppointment, appt_id).history].count("CANCELLED") == cancelled_events == 1


def test_a_create_form_sent_twice_is_one_appointment_and_a_new_form_is_a_new_one(app, world):
    office = _client(app, BEN)
    token = _hidden(office, "/schedule/appointments/new", "submission_token")
    assert token and token != _hidden(office, "/schedule/appointments/new", "submission_token")
    data = _form(submission_token=token)
    first = office.post("/schedule/appointments/new", data=data)
    again = office.post("/schedule/appointments/new", data=data)
    assert first.status_code == 302 and again.status_code == 302
    assert CompanyAppointment.query.count() == 1
    # an intentional second appointment (a new form, even with the same words) is kept
    office.post("/schedule/appointments/new", data=_form(submission_token=_hidden(office, "/schedule/appointments/new",
                                                                                "submission_token")))
    assert CompanyAppointment.query.count() == 2
    # a personal appointment stays personal, once, when its form is sent twice
    personal = _form(submission_token="p-1", visibility="PERSONAL", title="Dentist")
    office.post("/schedule/appointments/new", data=personal)
    office.post("/schedule/appointments/new", data=personal)
    rows = CompanyAppointment.query.filter_by(title="Dentist").all()
    assert len(rows) == 1 and rows[0].visibility == "PERSONAL"
    # another person's retry token does not return someone else's appointment
    kevin_field = _client(app, KEVIN)
    kevin_field.post("/schedule/appointments/new", data=_form(submission_token="p-1", title="Mine"))
    assert CompanyAppointment.query.filter_by(title="Mine").count() == 0  # field access is denied, nothing created


def test_cal265_a_form_saved_then_changed_and_sent_again_never_drops_the_change(app, world):
    office = _client(app, BEN)
    # a first send is refused for 10am to 9am; the same page is kept, then corrected and saved
    token = _hidden(office, "/schedule/appointments/new", "submission_token")
    bad = office.post("/schedule/appointments/new", data=_form(submission_token=token, start_time="10:00", end_time="09:00"))
    assert bad.status_code == 400 and CompanyAppointment.query.count() == 0
    assert lx.fromstring(bad.get_data(as_text=True)).xpath('//input[@name="submission_token"]/@value') == [token]
    ok = office.post("/schedule/appointments/new", data=_form(submission_token=token, start_time="10:00", end_time="11:00"))
    assert ok.status_code == 302 and CompanyAppointment.query.count() == 1
    # browser Back, change the title, Save: the same token with different words
    back = office.post("/schedule/appointments/new", data=_form(submission_token=token, title="Second meeting",
                                                                start_time="10:00", end_time="11:00"))
    page = back.get_data(as_text=True)
    assert back.status_code == 400 and "was already saved as an appointment" in page
    assert 'value="Second meeting"' in page                      # the change is still in the form
    fresh = lx.fromstring(page).xpath('//input[@name="submission_token"]/@value')
    assert fresh and fresh != [token]
    assert CompanyAppointment.query.count() == 1                 # nothing was silently saved or dropped
    # Save on the fresh form keeps it as a second meeting, once
    again = office.post("/schedule/appointments/new", data=_form(submission_token=fresh[0], title="Second meeting",
                                                                 start_time="10:00", end_time="11:00"))
    office.post("/schedule/appointments/new", data=_form(submission_token=fresh[0], title="Second meeting",
                                                         start_time="10:00", end_time="11:00"))
    assert again.status_code == 302
    assert sorted(a.title for a in CompanyAppointment.query.all()) == ["Second meeting", "Site meeting"]
    # an exact retry of the first form is still one appointment
    office.post("/schedule/appointments/new", data=_form(submission_token=token, start_time="10:00", end_time="11:00"))
    assert CompanyAppointment.query.count() == 2


def test_cal266_the_retired_crew_form_says_its_last_day_is_required(app, world):
    ben, kevin, _p, _a = world
    office = _client(app, BEN)
    crew = crews.create_crew(name="Crew Label", organization_id=ORG)
    active = office.get(f"/settings/crews/{crew.id}").get_data(as_text=True)
    assert "Last day (optional)" in active and "Record past days" not in active
    crews.retire_crew(crew.id, organization_id=ORG)
    retired = office.get(f"/settings/crews/{crew.id}").get_data(as_text=True)
    assert "Last day (optional)" not in retired
    assert "Last day (required, before today)" in retired and "Record past days" in retired
    assert "press Record past days" in retired


_COPY_HARNESS = r"""
const fs = require('fs');
const html = fs.readFileSync(process.argv[2], 'utf8');
const body = html.split('<script>').filter(s => s.includes('data-copy-target')).map(s => s.split('</script>')[0]).join('\n');
const mode = process.argv[3];
const field = {value: 'https://example.invalid/feed.ics', selected: 0, focus() {}, select() { this.selected++; }};
const btn = {textContent: 'Copy', listeners: {}, getAttribute: () => 'f', addEventListener(e, fn) { this.listeners[e] = fn; },
             insertAdjacentElement(_, n) { this.note = n; }};
global.window = {isSecureContext: mode !== 'insecure'};
global.document = {
  querySelectorAll: () => [btn], getElementById: () => field,
  createElement: () => ({setAttribute() {}}),
  execCommand: () => mode === 'exec-true',
};
Object.defineProperty(globalThis, 'navigator', {configurable: true, value: mode.startsWith('clip') ? {clipboard: {writeText: () => mode === 'clip-ok' ? Promise.resolve() : Promise.reject(new Error('no'))}} : {}});
global.setTimeout = () => 0;
eval(body);
btn.listeners.click();
Promise.resolve().then(() => Promise.resolve()).then(() => new Promise(r => global.process.nextTick(r))).then(() => {
  console.log(JSON.stringify({label: btn.textContent, note: (btn.note && btn.note.textContent) || '', selected: field.selected}));
});
"""


@pytest.mark.parametrize("mode,copied", [("clip-ok", True), ("clip-reject", False), ("exec-true", True), ("exec-false", False),
                                          ("insecure", False)])
def test_cal273_the_copy_button_says_copied_only_when_the_copy_worked(app, world, tmp_path, mode, copied):
    import json
    import subprocess

    office = _client(app, BEN)
    office.post("/schedule/calendar-feed", data={"action": "on"})
    page = office.get("/schedule/calendar-feed", base_url="https://app.example.invalid").get_data(as_text=True)
    assert "data-copy-target" in page
    html_file = tmp_path / "feed.html"
    html_file.write_text(page)
    harness = tmp_path / "copy.js"
    harness.write_text(_COPY_HARNESS)
    out = subprocess.run(["node", str(harness), str(html_file), mode], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout.strip().splitlines()[-1])
    if copied:
        assert result["label"] == "Copied" and result["note"] == ""
    else:
        assert result["label"] == "Copy" and "press Ctrl+C" in result["note"] and result["selected"] >= 1


def test_reversed_crew_dates_preserve_only_the_unsaved_draft(app, world):
    _, kevin, _, _ = world
    office = _client(app, BEN)
    crew = crews.create_crew(name="Draft dates", organization_id=ORG)
    url = f"/settings/crews/{crew.id}"
    data = dict(user_id=str(kevin.id), effective_from="2026-04-02", effective_to="2026-04-01")
    page = lx.fromstring(office.post(url + "/members", data=data).data)
    form = page.xpath("//form[@data-crew-add-form]")[0]
    assert form.xpath(".//option[@selected]/@value") == [data["user_id"]]
    for key in ("effective_from", "effective_to"):
        assert form.xpath(f'.//input[@name="{key}"]/@value') == [data[key]]
    assert _members(crew.id) == 0
    assert "2026-04-02" not in office.get(url).get_data(as_text=True)
    data["effective_to"] = "2026-04-03"
    assert office.post(url + "/members", data=data).status_code == 302
    assert _members(crew.id) == 1
