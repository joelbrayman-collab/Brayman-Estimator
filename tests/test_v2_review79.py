"""V2-006 review79: an estimate emailed for approval whose CaliSIGN request is declined, voided or expired no longer
leaves the office on "Waiting" with no way to ask again. History is kept, the changed-estimate message is unchanged, a
deliberate fresh review works, an old link is never revived and the estimate is approved exactly once. Synthetic only."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import db
from app.models.estimate_approval_request import EstimateApprovalRequest
from app.models.proposal import Proposal
from app.models.signing import SigningRequest
from app.services import estimate_review_flow as ERF
from app.services import guided_estimating as G
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_customer_estimate_approval import _link, _mail, _sign, env  # noqa: F401
from tests.test_v2_review62 import _mails, _mixed_unsigned_job, _send, _url


def _job(env, name):
    app, c, users = env
    project, version = _mixed_unsigned_job(c, users, name)
    app.config["OUTGOING_DOCUMENT_CC"] = "ben.synthetic@example.test, joel.synthetic@example.test"
    return app, c, users, project, version


def _page(c, version):
    return c["owner"].get(_url(version), status=200)


def _rows(version):
    db.session.expire_all()
    return EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).order_by(EstimateApprovalRequest.id).all()


def _stale(c, link, who):
    """A tab still holding a closed link: Sign is refused in words and nothing is recorded."""
    r = c["public"].http.post(link + "/sign", data={"consent_accepted": "yes", "confirmed_signer_name": who.display_name})
    assert r.status_code in (403, 404, 410) and "Nothing was signed" in r.get_data(as_text=True)
    db.session.expire_all()


def _decline(c, link):
    c["public"].post(link + "/decline", status=200)
    db.session.expire_all()


def test_a_declined_request_is_closed_says_so_and_a_fresh_review_can_be_sent(env):
    app, c, users, project, version = _job(env, "Synthetic review79 decline job")
    staff = users["staff"]
    _send(c, version, staff.email)
    old_link = _link(_mail(app)[0])
    assert "data-estimate-awaiting-approval" in _page(c, version)
    _decline(c, old_link)  # the reviewer taps Decline on a phone
    rows = _rows(version)
    assert [r.status for r in rows] == ["CANCELLED"]  # closed at once, kept as history
    page = _page(c, version)
    assert "data-estimate-awaiting-approval" not in page
    assert 'data-estimate-approval-ended="declined"' in page and "declined this estimate" in page
    assert "data-email-estimate-for-approval" in page  # a fresh review can be sent
    assert "data-estimate-changed-after-sent" not in page  # not the changed-estimate message
    assert ERF.outcome(version)["state"] == "declined" and not ERF.changed_after_sent(version)
    db.session.expire_all()
    assert not db.session.get(type(version), version.id).signed_off_at  # nothing approved or locked
    # a stale tab holding the old link: Sign fails safely and approves nothing
    _stale(c, old_link, staff)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    # the deliberate fresh review: a new request, a new link, one more email; the declined one stays as history
    before = len(_mail(app))
    _send(c, version, staff.email)
    rows = _rows(version)
    assert [r.status for r in rows] == ["CANCELLED", "SENT"] and rows[0].signing_request_id != rows[1].signing_request_id
    assert len(_mail(app)) == before + 1
    new_link = _link(_mail(app)[-1])
    assert new_link != old_link
    assert "data-estimate-awaiting-approval" in _page(c, version)
    # the old link is still dead after the fresh request exists
    _stale(c, old_link, staff)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    assert [r.status for r in _rows(version)] == ["CANCELLED", "SENT"]
    assert SigningRequest.query.get(rows[0].signing_request_id).status == "DECLINED"
    # the fresh link approves, exactly once, however many times it is pressed
    _sign(c, new_link, name=staff.display_name)
    again = c["public"].http.post(new_link + "/sign", data={"consent_accepted": "yes",
                                                           "confirmed_signer_name": staff.display_name})
    assert again.status_code == 409 and "already been signed" in again.get_data(as_text=True)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    rows = _rows(version)
    assert [r.status for r in rows] == ["CANCELLED", "APPROVED"]
    assert version.signed_off_at is not None and version.is_locked
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1
    assert len(_mails(app, "PROPOSAL_AWAITING_APPROVAL")) == 2  # one alert each for Ben and Joel, never more
    page = _page(c, version)
    assert "data-estimate-awaiting-approval" not in page and "data-estimate-approval-ended" not in page


def test_a_voided_request_is_closed_and_its_link_stays_dead(env):
    app, c, users, project, version = _job(env, "Synthetic review79 void job")
    staff = users["staff"]
    _send(c, version, staff.email)
    old_link = _link(_mail(app)[0])
    request = SigningRequest.query.filter_by(id=_rows(version)[0].signing_request_id).one()
    c["owner"].post(f"/signing-requests/{request.id}/void", data={"void_reason": "Sent to the wrong person (synthetic)"})
    db.session.expire_all()
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    page = _page(c, version)
    assert 'data-estimate-approval-ended="voided"' in page and "data-estimate-awaiting-approval" not in page
    _stale(c, old_link, staff)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    _send(c, version, staff.email)
    assert [r.status for r in _rows(version)] == ["CANCELLED", "SENT"]


def test_an_expired_request_is_closed_even_if_nobody_opened_the_old_link(env):
    app, c, users, project, version = _job(env, "Synthetic review79 expiry job")
    staff = users["staff"]
    _send(c, version, staff.email)
    old_link = _link(_mail(app)[0])
    request = SigningRequest.query.filter_by(id=_rows(version)[0].signing_request_id).one()
    request.expires_at = datetime.utcnow() - timedelta(hours=1)
    db.session.commit()
    page = _page(c, version)  # reading the estimate reconciles it
    assert 'data-estimate-approval-ended="expired"' in page and "data-estimate-awaiting-approval" not in page
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    assert SigningRequest.query.get(request.id).status == "EXPIRED"
    _stale(c, old_link, staff)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    _send(c, version, staff.email)
    assert [r.status for r in _rows(version)] == ["CANCELLED", "SENT"]


def test_an_existing_stuck_row_is_repaired_when_the_estimate_is_read_and_send_works_without_the_page(env):
    """The row the reported defect left behind: SENT, with its signing request already declined."""
    app, c, users, project, version = _job(env, "Synthetic review79 stuck row job")
    staff = users["staff"]
    _send(c, version, staff.email)
    row = _rows(version)[0]
    request = SigningRequest.query.get(row.signing_request_id)
    request.status, request.declined_at = "DECLINED", datetime.utcnow()  # the old code left the row as it was
    db.session.commit()
    row = _rows(version)[0]
    assert row.status == "SENT"
    # sending straight from a stale page (no page read first) reconciles and sends a fresh request
    _send(c, version, staff.email)
    assert [r.status for r in _rows(version)] == ["CANCELLED", "SENT"]
    assert not any("already out for approval" in m for m in c["owner"].flashes())


def test_changed_estimate_message_is_unchanged_and_is_not_mistaken_for_a_decline(env):
    app, c, users, project, version = _job(env, "Synthetic review79 changed job")
    staff = users["staff"]
    _send(c, version, staff.email)
    link = _link(_mail(app)[0])
    guided = G.get_guided(ORG, project.id)
    row = list(guided.top_stages)[2]
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/reopen", data={"reason": "Change after send"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/add_cost", data={
        "kind": "equipment", "description": "Extra lift day (synthetic)", "quantity": "1", "unit": "ls", "unit_cost": "1000"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/routing")
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/complete_next")
    db.session.expire_all()
    _stale(c, link, staff)  # review83: the old link is closed when the price changes, so it cannot be signed
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    assert ERF.outcome(version)["state"] == "changed" and ERF.changed_after_sent(version)
    page = _page(c, version)
    assert "data-estimate-changed-after-sent" in page and "data-estimate-approval-ended" not in page


def test_an_approved_request_is_not_touched_by_reconcile_and_a_second_approval_is_one_proposal(env):
    app, c, users, project, version = _job(env, "Synthetic review79 once job")
    staff = users["staff"]
    _send(c, version, staff.email)
    link = _link(_mail(app)[0])
    _sign(c, link, name=staff.display_name)
    version = db.session.get(type(version), version.id)
    for _ in range(3):
        ERF.reconcile(version)
        ERF.on_internal_approval_closed(SigningRequest.query.get(_rows(version)[0].signing_request_id))
    assert [r.status for r in _rows(version)] == ["APPROVED"]
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1
    assert len(_mails(app, "PROPOSAL_AWAITING_APPROVAL")) == 2
