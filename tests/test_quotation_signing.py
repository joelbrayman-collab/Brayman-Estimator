"""Customer quotation on CaliSIGN (family QUOTATION, Joel 16 Nov 2026): the second, separate, human approval.

Ben's customer-estimate approval (INTERNAL_APPROVAL REV) must exist first; the quotation then opens exactly those
bytes to the customer, is approved again by a person, is sent only to the test recipient, is signed by the customer
and the executed copy is filed in the project's Documents. Synthetic names only."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta

import pytest

from app import db
from app.models import Proposal
from app.models.documents import Document, DocumentLink
from app.models.signing import STATUS_CREATED, STATUS_EXECUTED, SigningEvent, SigningRequest
from app.services import internal_approval as IA
from app.services import quotation_signing as Q
from app.services.signing import retrieve_frozen_artifact_bytes
from tests.test_customer_estimate_approval import BEN, CUSTOMER, _freeze, _rev10_job, _send, _sign
from tests.test_internal_approval_calisign import _link, _mail, env  # noqa: F401 - env is a fixture


READY = (date.today() + timedelta(days=45)).isoformat()


def _owner(env_):
    from app.models import User

    return User.query.filter_by(email=env_[2]["owner"].email).first() if isinstance(env_[2], dict) else None


def _authorize(env_):
    app, c, _users = env_
    project, guided, proposal = _rev10_job(c)
    rev = _freeze(c, proposal)
    _send(c, proposal, rev)
    _sign(c, _link(_mail(app)[0]))
    db.session.expire_all()
    proposal = db.session.get(Proposal, proposal.id)
    assert IA.customer_issue_status(proposal)["authorized"]
    return project, proposal, rev


def _user():
    from app.models import User

    return User.query.order_by(User.id).first()


def test_quotation_requires_the_customer_estimate_approval_first(env):
    app, c, _u = env
    project, guided, proposal = _rev10_job(c)
    with pytest.raises(Q.QuotationError):
        Q.create_quotation_request(proposal, user=_user(), invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    assert SigningRequest.query.filter_by(document_family="QUOTATION").count() == 0


def test_quotation_full_flow_with_audit_trail_and_signed_copy_filed(env):
    app, c, _u = env
    project, proposal, rev = _authorize(env)
    user = _user()
    request = Q.create_quotation_request(proposal, user=user, invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    assert request.document_family == "QUOTATION" and request.status == STATUS_CREATED
    assert request.frozen_artifact.sha256 == rev.pdf_sha256  # exactly the bytes Ben approved
    assert Q.document_title(request) == f"Quotation {proposal.proposal_number}"
    with pytest.raises(Q.QuotationError):  # one open quotation per proposal
        Q.create_quotation_request(proposal, user=user, invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    # Second approval (a person), then send to the test recipient only.
    Q.approve_quotation(request.id, user=user)
    Q.send_quotation(request.id, user=user)
    mails = _mail(app)
    assert len(mails) == 2 and CUSTOMER[1] in mails[1]
    link = _link(mails[1])
    response = c["public"].http.get(link + "/document")
    assert response.status_code == 200
    assert hashlib.sha256(response.data).hexdigest() == rev.pdf_sha256
    _sign(c, link, CUSTOMER[0], start=READY)
    request = db.session.get(SigningRequest, request.id)
    assert request.status == STATUS_EXECUTED
    events = [e.event_type for e in SigningEvent.query.filter_by(signing_request_id=request.id).order_by(SigningEvent.id)]
    assert events[:3] == ["REQUEST_CREATED", "APPROVED_FOR_SIGNATURE", "SENT"] and events[-1] == "EXECUTED"
    doc = Q.file_signed_quotation(request)
    assert doc is not None and doc.document_type == "ESTIMATE"
    assert Q.file_signed_quotation(request).id == doc.id  # idempotent
    from app.models.estimating_assistant import ProjectExport

    exports = ProjectExport.query.filter_by(project_id=project.id).all()  # signed copy queued for Sync.com, once
    assert len(exports) == 1 and exports[0].folder_code == "06" and "Signed-Quotation" in exports[0].target_name
    assert (DocumentLink.query.filter_by(document_id=doc.id, record_kind="SIGNING_REQUEST", record_id=request.id,
                                         project_id=project.id).count() == 1)


def test_quotation_refused_when_the_estimate_changed_after_approval(env):
    app, c, _u = env
    project, proposal, rev = _authorize(env)
    request = Q.create_quotation_request(proposal, user=_user(), invited_name=CUSTOMER[0], invited_email=CUSTOMER[1])
    from app.services.proposals import update_proposal

    update_proposal(db.session.get(Proposal, proposal.id), intro_text="Changed after Ben approved.")
    db.session.commit()
    with pytest.raises(Exception):
        Q.approve_quotation(request.id, user=_user())


def test_send_for_signature_from_the_proposal_then_the_signature_accepts_the_proposal(env):
    """Joel, 22 Dec 2026: Ben's approval -> send to the client on CaliSIGN (one office action) -> the client signs ->
    the signed copy is filed, the proposal is ACCEPTED, the contract is prepared, the office is alerted, and the client
    is emailed the executed PDF."""
    from app.models.proposal_acceptance import ProposalAcceptance
    from app.models.transactional_message import TransactionalMessage

    app, c, _u = env
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    project, proposal, rev = _authorize(env)
    page = c["owner"].get(f"/proposals/{proposal.id}")
    assert "data-quick-send-signature" in page and "Send for signature" in page
    c["owner"].post(f"/proposals/{proposal.id}/send-for-signature",
                    data={"client_name": CUSTOMER[0], "client_email": CUSTOMER[1]})
    db.session.expire_all()
    proposal = db.session.get(Proposal, proposal.id)
    assert proposal.status == "Issued"
    request = SigningRequest.query.filter_by(document_family="QUOTATION", source_record_id=proposal.id).one()
    assert request.status == "SENT" and request.frozen_artifact.sha256 == rev.pdf_sha256
    # Pressing it again changes nothing (no second request, no second email).
    c["owner"].post(f"/proposals/{proposal.id}/send-for-signature",
                    data={"client_name": CUSTOMER[0], "client_email": CUSTOMER[1]})
    assert SigningRequest.query.filter_by(document_family="QUOTATION").count() == 1
    link = _link(_mail(app)[-1])
    assert ProposalAcceptance.query.count() == 0
    _sign(c, link, CUSTOMER[0], start=READY)
    request = db.session.get(SigningRequest, request.id)
    assert request.status == STATUS_EXECUTED
    proposal = db.session.get(Proposal, proposal.id)
    assert proposal.status == "Accepted"
    acceptance = ProposalAcceptance.query.one()
    assert acceptance.accepted_name == CUSTOMER[0] and acceptance.proposal_id == proposal.id
    assert acceptance.requested_start_date == date.fromisoformat(READY)  # the date the project will be ready to start
    assert Q.file_signed_quotation(request) is not None  # filed (idempotent)
    from app.services import proposal_acceptance as pa

    assert pa.acceptance_for(proposal).id == acceptance.id
    from app.models.transactional_message import TEMPLATE_PROPOSAL_ACCEPTED_ALERT, TEMPLATE_SIGNING_COMPLETE

    alerts = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).all()
    assert {r.to_email for r in alerts} >= {"joel@example.invalid", "ben@example.invalid"}  # the office alert
    assert CUSTOMER[1] not in {r.to_email for r in alerts}
    done = TransactionalMessage.query.filter_by(template_id=TEMPLATE_SIGNING_COMPLETE, to_email=CUSTOMER[1]).all()
    assert len(done) == 1  # the client's confirmation, with the executed PDF
    # The Accept Proposal path is now closed: it was already accepted.
    with pytest.raises(pa.ProposalAcceptanceError):
        pa.record_office_acceptance(proposal, user=_user(), channel="Phone", client_name="X", note="dup")


def test_signing_a_quotation_asks_when_the_project_will_be_ready_and_will_not_sign_without_it(env):
    """Joel, 23 Dec 2026: the customer says when the project will be ready to start; Ben then schedules it. The date is
    required to sign, in plain words, and a refused signing leaves the request open."""
    app, c, _u = env
    project, proposal, rev = _authorize(env)
    c["owner"].post(f"/proposals/{proposal.id}/send-for-signature",
                    data={"client_name": CUSTOMER[0], "client_email": CUSTOMER[1]})
    link = _link(_mail(app)[-1])
    page = c["public"].http.get(link).get_data(as_text=True)
    assert "When will you be ready to start?" in page and 'name="requested_start_date"' in page
    assert 'data-step="start"><span class="sign-step-num">3</span>' in page
    assert 'data-step="adopt"><span class="sign-step-num">4</span>' in page
    assert 'data-step="sign"><span class="sign-step-num">5</span>' in page
    assert 'data-step="done"><span class="sign-step-num">6</span>' in page
    assert "start-date-picker.js" in page  # the calendar pop-out
    refused = c["public"].http.post(link + "/sign", data={"consent_accepted": "yes",
                                                            "confirmed_signer_name": CUSTOMER[0]})
    assert refused.status_code == 400 and "when your project will be ready to start" in refused.get_data(as_text=True)
    past = c["public"].http.post(link + "/sign", data={"consent_accepted": "yes", "confirmed_signer_name": CUSTOMER[0],
                                                         "requested_start_date": "2020-01-01"})
    assert past.status_code == 400 and "cannot be in the past" in past.get_data(as_text=True)
    request = SigningRequest.query.filter_by(document_family="QUOTATION", source_record_id=proposal.id).one()
    assert db.session.get(SigningRequest, request.id).status == "SENT"  # still open, nothing signed


def test_ben_is_told_to_schedule_the_project_with_the_ready_date_when_the_client_signs(env):
    """The schedule notice to Ben and Joel (built 21 Dec) fires from a CaliSIGN signature and carries the ready date."""
    from app.models.transactional_message import TEMPLATE_PROPOSAL_ACCEPTED_ALERT, TransactionalMessage

    app, c, _u = env
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@example.invalid, ben@example.invalid"
    project, proposal, rev = _authorize(env)
    c["owner"].post(f"/proposals/{proposal.id}/send-for-signature",
                    data={"client_name": CUSTOMER[0], "client_email": CUSTOMER[1]})
    _sign(c, _link(_mail(app)[-1]), CUSTOMER[0], start=READY)
    rows = TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT).all()
    assert {r.to_email for r in rows} >= {"joel@example.invalid", "ben@example.invalid"}
    from app.models.signing import SigningParticipant

    signer = SigningParticipant.query.filter_by(role="CUSTOMER").one()
    assert signer.requested_start_date == date.fromisoformat(READY)
