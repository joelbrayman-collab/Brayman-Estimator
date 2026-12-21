"""Branded start-date email to the client once the project is scheduled (Joel, 21 Dec 2026). Synthetic data only."""

from __future__ import annotations

from datetime import date

from app import db
from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION, TEMPLATE_START_REMINDER, TransactionalMessage
from app.models.work_structure import ProjectWorkElement
from app.services import schedule as S
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from app.services.transactional_email import _render, _render_html
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401
from tests.test_proposal_accepted_alert import _accept
from tests.test_proposal_client_acceptance import CLIENT


def _element(project):
    element = ProjectWorkElement(organization_id=DEFAULT_ORGANIZATION_ID, project_id=project.id,
                                 display_name="Framing", sort_order=1, status="ACTIVE")
    db.session.add(element)
    db.session.commit()
    return element


def _mail():
    return TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_DATE_CONFIRMATION).order_by(TransactionalMessage.id).all()


def test_nothing_goes_to_the_client_until_ben_confirms_and_it_waits_in_his_list(app, client):
    from app.services import start_date_confirmation as SD

    app.config["OUTGOING_DOCUMENT_CC"] = "ben@example.invalid"
    project, _proposal = _accept(app, client)
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    assert _mail() == []  # scheduling alone sends nothing
    pending = SD.pending_start_date(project.id, DEFAULT_ORGANIZATION_ID)
    assert pending and pending["start_display"] == "Sunday, March 15, 2099" and not pending["changed"]
    # Ben confirms: the email goes once, with the office copy, and the action clears
    message = SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID)
    rows = _mail()
    assert message is not None and len(rows) == 1 and rows[0].to_email == CLIENT[1]
    assert rows[0].related_id == f"{project.id}:2099-03-15"
    assert SD.pending_start_date(project.id, DEFAULT_ORGANIZATION_ID) is None
    assert SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID) is None
    assert len(_mail()) == 1
    subject, body = _render(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "client_name": CLIENT[0], "project_name": project.name,
        "start_date_display": "Sunday, March 15, 2099"})
    assert "your project start date is Sunday, March 15, 2099" in subject
    assert "let Brayman Construction know as soon as possible" in body
    html, _images = _render_html(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "organization_id": "org-001", "client_name": CLIENT[0],
        "start_date_display": "Sunday, March 15, 2099", "project_name": project.name}, subject)
    assert html and "Sunday, March 15, 2099" in html and "If anything changes, please tell us." in html


def test_a_moved_date_waits_for_ben_again_and_says_it_changed(app, client):
    from app.services import start_date_confirmation as SD

    project, _proposal = _accept(app, client)
    item = S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                                  scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID)
    S.update_schedule_window(item.id, scheduled_start=date(2099, 3, 22), scheduled_end=date(2099, 3, 26))
    assert len(_mail()) == 1  # the move alone sends nothing
    pending = SD.pending_start_date(project.id, DEFAULT_ORGANIZATION_ID)
    assert pending and pending["changed"] and pending["start_display"] == "Sunday, March 22, 2099"
    SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID)
    assert [r.related_id.split(":")[1] for r in _mail()] == ["2099-03-15", "2099-03-22"]
    subject, body = _render(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "client_name": CLIENT[0],
        "start_date_display": "Sunday, March 22, 2099", "changed": True})
    assert "has changed" in subject and "Your start date has changed" in body


def test_nothing_is_sent_for_a_project_whose_proposal_is_not_accepted(app, client):
    from app.models import Project
    from tests.test_proposal_accepted_alert import _link_path

    _proposal, _path = _link_path(app, client)  # sent, not accepted
    project = Project.query.order_by(Project.id.desc()).first()
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    assert _mail() == []


def test_confirm_action_stays_in_bens_list_until_he_sends_and_the_page_sends(app, client):
    from app.services import needs_attention as NA
    from app.services import start_date_confirmation as SD
    from tests.test_proposal_accepted_alert import ensure_office_user

    project, _proposal = _accept(app, client)
    viewer = ensure_office_user()

    def items():
        return [i for i in NA.assemble(DEFAULT_ORGANIZATION_ID, viewer)["items"]
                if i.get("what") == "Confirm the start date and send it to the client"]

    assert items() == []  # nothing scheduled yet
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    found = items()
    assert len(found) == 1 and found[0]["action"] == "Confirm and send"
    assert _mail() == []
    # the page shows the date and sends only on the button
    import re
    with client.session_transaction() as sess:
        sess["_user_id"] = str(viewer.id)
        sess["_fresh"] = True
    page = client.get(f"/schedule/projects/{project.id}/start-date")
    assert page.status_code == 200 and b"Sunday, March 15, 2099" in page.data and b"data-send-start-date" in page.data
    assert _mail() == []
    token = re.search(rb'name="csrf_token" value="([^"]*)"', page.data)
    data = {"csrf_token": token.group(1).decode()} if token else {}
    sent = client.post(f"/schedule/projects/{project.id}/start-date", data=data)
    assert sent.status_code in (302, 303) and len(_mail()) == 1
    assert items() == []  # cleared once sent


def test_one_week_reminder_goes_once_after_ben_confirmed_with_the_disclaimer(app, client):
    from app.services import start_date_confirmation as SD
    from app.services import start_reminder as SR
    from app.models.transactional_message import TEMPLATE_START_REMINDER

    app.config["OUTGOING_DOCUMENT_CC"] = "ben@example.invalid"
    project, _proposal = _accept(app, client)
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))

    def reminders():
        return TransactionalMessage.query.filter_by(template_id=TEMPLATE_START_REMINDER).all()

    # a week out but Ben has not confirmed the date to the client: nothing goes
    assert SR.send_due_start_reminders(today=date(2099, 3, 8)) == [] and reminders() == []
    SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID)
    # too early, then the day: one reminder only
    assert SR.send_due_start_reminders(today=date(2099, 3, 1)) == [] and reminders() == []
    assert len(SR.send_due_start_reminders(today=date(2099, 3, 8))) == 1
    assert SR.send_due_start_reminders(today=date(2099, 3, 8)) == []
    assert SR.send_due_start_reminders(today=date(2099, 3, 9)) == []
    row = reminders()[0]
    assert row.to_email == CLIENT[1] and row.related_id == f"{project.id}:2099-03-15"
    variables = {"organization_name": "Brayman Construction", "client_name": CLIENT[0], "project_name": project.name,
                 "start_date_display": "Sunday, March 15, 2099"}
    subject, body = _render(TEMPLATE_START_REMINDER, variables)
    assert "scheduled to start in one week" in subject
    assert "If anything changes, please let us know" in body
    assert "retains the option to re-schedule based on weather or changing circumstances" in body
    assert "we will let you know" in body
    html, _images = _render_html(TEMPLATE_START_REMINDER, {**variables, "organization_id": "org-001"}, subject)
    assert html and "retains the option to re-schedule" in html and "Sunday, March 15, 2099" in html


def test_one_day_late_still_sends_the_reminder(app, client):
    from app.services import start_date_confirmation as SD
    from app.services import start_reminder as SR

    project, _proposal = _accept(app, client)
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    SD.send_start_date_to_client(project.id, DEFAULT_ORGANIZATION_ID)
    assert len(SR.send_due_start_reminders(today=date(2099, 3, 9))) == 1
