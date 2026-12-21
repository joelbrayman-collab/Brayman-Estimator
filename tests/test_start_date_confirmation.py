"""Branded start-date email to the client once the project is scheduled (Joel, 21 Dec 2026). Synthetic data only."""

from __future__ import annotations

from datetime import date

from app import db
from app.models.transactional_message import TEMPLATE_START_DATE_CONFIRMATION, TransactionalMessage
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


def test_the_client_is_told_the_date_when_the_accepted_project_is_scheduled(app, client):
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@example.invalid"
    project, _proposal = _accept(app, client)
    assert _mail() == []
    item = S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                                  scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    rows = _mail()
    assert len(rows) == 1 and rows[0].to_email == CLIENT[1] and rows[0].related_id == f"{project.id}:2099-03-15"
    subject, body = _render(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "client_name": CLIENT[0], "project_name": project.name,
        "start_date_display": "Sunday, March 15, 2099"})
    assert "your project start date is Sunday, March 15, 2099" in subject
    assert "let Brayman Construction know as soon as possible" in body
    html, _images = _render_html(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "organization_id": "org-001", "client_name": CLIENT[0],
        "start_date_display": "Sunday, March 15, 2099", "project_name": project.name}, subject)
    assert html and "Sunday, March 15, 2099" in html and "If anything changes, please tell us." in html
    # same date again: nothing more is sent
    S.update_schedule_window(item.id, scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 20))
    assert len(_mail()) == 1


def test_a_moved_date_tells_the_client_once_more_and_says_it_changed(app, client):
    project, _proposal = _accept(app, client)
    item = S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                                  scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    S.update_schedule_window(item.id, scheduled_start=date(2099, 3, 22), scheduled_end=date(2099, 3, 26))
    rows = _mail()
    assert [r.related_id.split(":")[1] for r in rows] == ["2099-03-15", "2099-03-22"]
    subject, body = _render(TEMPLATE_START_DATE_CONFIRMATION, {
        "organization_name": "Brayman Construction", "client_name": CLIENT[0],
        "start_date_display": "Monday, March 22, 2099", "changed": True})
    assert "has changed" in subject and "Your start date has changed" in body


def test_nothing_is_sent_for_a_project_whose_proposal_is_not_accepted(app, client):
    from app.models import Project
    from tests.test_proposal_accepted_alert import _link_path

    _proposal, _path = _link_path(app, client)  # sent, not accepted
    project = Project.query.order_by(Project.id.desc()).first()
    S.create_schedule_item(project_id=project.id, project_work_element_id=_element(project).id,
                           scheduled_start=date(2099, 3, 15), scheduled_end=date(2099, 3, 19))
    assert _mail() == []
