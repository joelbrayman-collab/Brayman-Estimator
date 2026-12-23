"""Proposal accepted: alert to the office and an Outstanding Action until scheduled (Joel, 21 Dec 2026). Synthetic data."""

from __future__ import annotations

from datetime import date

from app import db
from app.models.organization import Organization  # noqa: F401
from app.models.schedule import WorkScheduleItem
from app.models.work_structure import ProjectWorkElement
from app.models.transactional_message import TEMPLATE_PROPOSAL_ACCEPTED_ALERT, TransactionalMessage
from app.services import needs_attention as NA
from app.services import proposal_acceptance as PA
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401
from tests.test_proposal_client_acceptance import CLIENT, _version


def _accept(app, client):
    ensure_office_user(); db.session.commit()
    login_office_user(client)
    project, version = _version("EST-AA-1")
    client.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", follow_redirects=True)
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    page = client.post(f"/proposals/{proposal.id}/send-to-client",
                       data={"client_name": CLIENT[0], "client_email": CLIENT[1], "valid_days": "14"},
                       follow_redirects=True).get_data(as_text=True)
    url = page.split('data-proposal-link-url="true"')[0].rsplit('value="', 1)[1].split('"')[0]
    path = "/proposal/" + url.rsplit("/proposal/", 1)[1]
    app.test_client().post(path + "/accept", data={"accept": "yes", "requested_start": "2099-03-15", "confirmed_name": CLIENT[0]})
    return project, proposal


def test_acceptance_emails_the_office_with_schedule_and_contract_links(app, client):
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    project, proposal = _accept(app, client)
    rows = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).all()
    assert {r.to_email for r in rows} >= {"joel@example.invalid", "ben@example.invalid"}
    assert CLIENT[1] not in {r.to_email for r in rows}  # never the customer
    acceptance = PA.acceptance_for(proposal)
    assert acceptance.contract_id is not None
    from app.services.transactional_email import _render
    subject, body = _render(TEMPLATE_PROPOSAL_ACCEPTED_ALERT, {
        "organization_name": "Brayman Construction", "client_name": CLIENT[0], "project_name": project.name,
        "proposal_number": proposal.proposal_number, "schedule_url": f"/schedule/projects/{project.id}/planning",
        "contract_url": f"/projects/{project.id}/contract", "contract_missing": False})
    assert "accepted" in subject and "schedule this project" in subject
    assert "Schedule this project:" in body and "Review the draft contract:" in body


def test_the_alert_is_sent_once_per_acceptance(app, client):
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@example.invalid"
    _project, proposal = _accept(app, client)
    acceptance = PA.acceptance_for(proposal)
    before = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).count()
    assert PA.send_accepted_alert(acceptance) == []
    assert TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).count() == before


def _items(viewer):
    return [i for i in NA.assemble(DEFAULT_ORGANIZATION_ID, viewer)["items"] if i.get("what") == "Proposal accepted: schedule this project"]


def test_outstanding_action_stays_until_the_project_has_dates(app, client):
    project, proposal = _accept(app, client)
    viewer = ensure_office_user()
    items = _items(viewer)
    assert len(items) == 1 and items[0]["action"] == "Schedule this project"
    assert f"/{project.id}/" in items[0]["href"] or str(project.id) in items[0]["href"]
    element = ProjectWorkElement(organization_id=DEFAULT_ORGANIZATION_ID, project_id=project.id,
                                 display_name="Framing", sort_order=1, status="ACTIVE")
    db.session.add(element)
    db.session.flush()
    db.session.add(WorkScheduleItem(organization_id=DEFAULT_ORGANIZATION_ID, project_id=project.id,
                                    project_work_element_id=element.id, scheduled_start=date(2027, 1, 11), scheduled_end=date(2027, 1, 15),
                                    status="ACTIVE", created_by_display_name="Synthetic"))
    db.session.commit()
    assert _items(viewer) == []


def _link_path(app, client):
    ensure_office_user(); db.session.commit()
    login_office_user(client)
    project, version = _version("EST-AA-2")
    client.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", follow_redirects=True)
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    page = client.post(f"/proposals/{proposal.id}/send-to-client",
                       data={"client_name": CLIENT[0], "client_email": CLIENT[1], "valid_days": "14"},
                       follow_redirects=True).get_data(as_text=True)
    url = page.split('data-proposal-link-url="true"')[0].rsplit('value="', 1)[1].split('"')[0]
    return proposal, "/proposal/" + url.rsplit("/proposal/", 1)[1]


def test_accept_form_has_a_required_start_date_beside_the_button(app, client):
    _proposal, path = _link_path(app, client)
    page = app.test_client().get(path).get_data(as_text=True)
    assert "When will your project be ready to start?" in page
    assert 'name="requested_start"' in page and 'type="date"' in page
    field = page.split('name="requested_start"')[1].split(">")[0]
    assert "required" in field


def test_accept_cannot_go_through_without_a_start_date(app, client):
    proposal, path = _link_path(app, client)
    public = app.test_client()
    for bad in ("", "soon", "2001-01-01"):
        refused = public.post(path + "/accept", data={"accept": "yes", "confirmed_name": CLIENT[0], "requested_start": bad})
        assert refused.status_code == 400, bad
    assert PA.acceptance_for(db.session.get(PA.Proposal, proposal.id)) is None
    assert db.session.get(PA.Proposal, proposal.id).status == "Issued"
    assert TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).count() == 0


def test_the_start_date_is_kept_shown_and_sent_to_the_office(app, client):
    app.config["OUTGOING_DOCUMENT_CC"] = "ben@example.invalid"
    proposal, path = _link_path(app, client)
    done = app.test_client().post(path + "/accept", data={"accept": "yes", "confirmed_name": CLIENT[0], "requested_start": "2099-03-15"})
    assert done.status_code == 200 and "Ready to start" in done.get_data(as_text=True)
    acceptance = PA.acceptance_for(db.session.get(PA.Proposal, proposal.id))
    assert acceptance.requested_start_date == date(2099, 3, 15)
    office = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "project ready to start March 15, 2099" in office
    from app.services.transactional_email import _render
    _subject, body = _render(TEMPLATE_PROPOSAL_ACCEPTED_ALERT, {"client_name": CLIENT[0], "requested_start": "March 15, 2099"})
    assert "The project will be ready to start on: March 15, 2099" in body
