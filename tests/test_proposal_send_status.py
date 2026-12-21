"""Proposal page: Send to Client shows whether the email really went (Joel, 21 Dec 2026). Synthetic data only."""

from __future__ import annotations

from app import db
from app.models.proposal_acceptance import ProposalClientLink
from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION, TransactionalMessage
from app.services import proposal_acceptance as PA
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401
from tests.test_proposal_client_acceptance import CLIENT, _version


def _signed_off_proposal(client):
    ensure_office_user(); db.session.commit()
    login_office_user(client)
    project, version = _version("EST-SS-1")
    client.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", follow_redirects=True)
    return PA.Proposal.query.filter_by(estimate_version_id=version.id).one()


def _send(client, proposal):
    return client.post(f"/proposals/{proposal.id}/send-to-client",
                       data={"client_name": CLIENT[0], "client_email": CLIENT[1], "valid_days": "14"},
                       follow_redirects=True).get_data(as_text=True)


def test_page_says_proposal_emailed_to_client_and_names_the_office_copy(app, client):
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    proposal = _signed_off_proposal(client)
    page = _send(client, proposal)
    assert 'data-proposal-send-status="ok"' in page
    assert "Proposal Emailed to Client" in page
    assert "joel@example.invalid" in page and "ben@example.invalid" in page
    assert CLIENT[1] in page
    # and it stays on the page on a later visit, not only in the one-time message
    again = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert 'data-proposal-send-status="ok"' in again


def test_page_says_plainly_when_the_mail_service_refused_it(app, client):
    proposal = _signed_off_proposal(client)
    _send(client, proposal)
    row = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).one()
    row.status = "FAILED"
    row.error_code = "POSTMARK_HTTP_412"
    db.session.commit()
    page = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert 'data-proposal-send-status="warn"' in page
    assert "Proposal NOT emailed to Client" in page
    assert "Nobody was copied" in page
    assert "Proposal Emailed to Client" not in page


def test_no_status_line_before_the_proposal_is_sent(app, client):
    proposal = _signed_off_proposal(client)
    page = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "data-proposal-send-status" not in page
    assert ProposalClientLink.query.count() == 0


def test_client_opening_the_proposal_is_added_to_the_status(app, client):
    proposal = _signed_off_proposal(client)
    page = _send(client, proposal)
    url = page.split('data-proposal-link-url="true"')[0].rsplit('value="', 1)[1].split('"')[0]
    app.test_client().get("/proposal/" + url.rsplit("/proposal/", 1)[1])
    again = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "The client opened the proposal on" in again


def test_smtp_refusal_is_explained_in_plain_words(app, client):
    proposal = _signed_off_proposal(client)
    _send(client, proposal)
    row = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).one()
    row.status = "FAILED"
    row.error_code = "SMTP_REFUSED"
    db.session.commit()
    page = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "the mail server refused one or more of the addresses" in page


def test_once_sent_the_header_drops_edit_and_send_for_review(app, client):
    proposal = _signed_off_proposal(client)
    before = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "Edit Proposal" in before
    page = _send(client, proposal)
    assert "not authorized for customer issue" not in page.split('data-proposal-send-status')[0]
    for text in ("Edit Proposal", "data-quick-send-review", "data-quick-send-client"):
        assert text not in page, text
    assert "Preview" in page and "Download PDF" in page
