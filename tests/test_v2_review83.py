"""V2-006 review83 (section 6 C and D): the price of an estimate changes in a second tab after it was sent for approval.
The old reviewer link is closed at once (it cannot be opened or signed), the office sees the plain "changed" message and no
Waiting or Withdraw, history is kept, a fresh review needs the pricing finished again, and the retry ends in exactly one
proposal built from the new figures with the version locked and the P&L consistent. Synthetic only."""
from __future__ import annotations

from app import db
from app.models.estimate_approval_request import EstimateApprovalRequest
from app.models.internal_summary import InternalSummaryRevision
from app.models.proposal import Proposal
from app.models.signing import SigningEvent, SigningRequest
from app.services import estimate_review_flow as ERF
from app.services import guided_estimating as G
from app.services import internal_approval as IA
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_customer_estimate_approval import _link, _mail, _sign, env  # noqa: F401
from tests.test_v2_review62 import _send
from tests.test_v2_review79 import _job, _page, _rows, _stale


def _change_price(c, project):
    row = list(G.get_guided(ORG, project.id).top_stages)[2]
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/reopen", data={"reason": "Change after send"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/add_cost", data={
        "kind": "equipment", "description": "Extra lift day (synthetic)", "quantity": "1", "unit": "ls", "unit_cost": "1000"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/routing")
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/complete_next")
    db.session.expire_all()


def _finish_pricing(c, users, project):
    from app.services.estimate_costing import approve_all_costing
    from app.services.pricing_engine import apply_resolved_pricing_to_version

    version = G.current_version(G.get_guided(ORG, project.id))
    approve_all_costing(version, actor=users["owner"].email, user_id=users["owner"].id)
    db.session.expire_all()
    version = G.current_version(G.get_guided(ORG, project.id))
    apply_resolved_pricing_to_version(version, actor=users["owner"].email)
    db.session.commit()
    db.session.expire_all()
    return G.current_version(G.get_guided(ORG, project.id))


def test_a_price_change_closes_the_link_before_the_reviewer_can_open_or_sign_it(env):
    app, c, users, project, version = _job(env, "Synthetic review83 two tabs")
    staff = users["staff"]
    _send(c, version, staff.email)
    old = _link(_mail(app)[0])
    assert c["public"].http.get(old).status_code == 200  # tab A: the reviewer has the page open
    _change_price(c, project)  # tab B: the office changes the price
    version = db.session.get(type(version), version.id)
    # tab A: Sign is refused in words and nothing is recorded
    _stale(c, old, staff)
    version = db.session.get(type(version), version.id)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0 and version.signed_off_at is None
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    request = SigningRequest.query.get(_rows(version)[0].signing_request_id)
    assert request.status == "VOIDED" and request.void_reason == ERF.CHANGED_REASON and request.voided_by_user_id is None
    assert [e.event_type for e in request.events].count("VOIDED") == 1  # history kept, not rewritten
    assert c["public"].http.get(old).status_code in (403, 404, 410)
    page = _page(c, version)
    assert "data-estimate-changed-after-sent" in page and "data-estimate-awaiting-approval" not in page
    assert "Withdraw review request" not in page and "data-estimate-approval-ended" not in page


def test_the_office_page_alone_closes_a_review_whose_price_changed_and_the_old_link_stays_dead(env):
    app, c, users, project, version = _job(env, "Synthetic review83 office read")
    _send(c, version, users["staff"].email)
    old = _link(_mail(app)[0])
    _change_price(c, project)
    version = db.session.get(type(version), version.id)
    page = _page(c, version)  # reading the page closes it; no one needs to open the link first
    assert "data-estimate-changed-after-sent" in page and "Withdraw review request" not in page
    _stale(c, old, users["staff"])
    assert ERF.outcome(version)["state"] == "changed"


def test_the_fresh_retry_needs_the_pricing_finished_and_ends_in_exactly_one_proposal_from_the_new_figures(env):
    app, c, users, project, version = _job(env, "Synthetic review83 retry")
    staff = users["staff"]
    _send(c, version, staff.email)
    old = _link(_mail(app)[0])
    _change_price(c, project)
    version = db.session.get(type(version), version.id)
    _stale(c, old, staff)
    _send(c, version, staff.email)  # pricing not approved again: refused in words, nothing sent
    assert any("Finish the pricing first" in f for f in c["owner"].flashes())
    assert [r.status for r in _rows(version)] == ["CANCELLED"]
    version = _finish_pricing(c, users, project)
    _send(c, version, staff.email)
    db.session.expire_all()
    rows = _rows(version)
    assert [r.status for r in rows] == ["CANCELLED", "SENT"] and rows[0].revision_id != rows[1].revision_id
    _send(c, version, staff.email)  # a duplicate send while waiting adds nothing
    db.session.expire_all()
    assert len(_rows(version)) == 2
    fresh = _link(_mail(app)[-1])
    assert fresh != old
    _stale(c, old, staff)
    _sign(c, fresh, name=staff.display_name)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    assert [r.status for r in _rows(version)] == ["CANCELLED", "APPROVED"]
    proposals = Proposal.query.filter_by(estimate_version_id=version.id).all()
    assert len(proposals) == 1 and version.signed_off_at is not None  # one proposal, version locked
    # the P&L the reviewer approved is the P&L of the locked version
    approved = db.session.get(InternalSummaryRevision, _rows(version)[-1].revision_id)
    first = db.session.get(InternalSummaryRevision, _rows(version)[0].revision_id)
    assert approved.estimate_version_id == version.id and approved.figures_sha256 != first.figures_sha256
    assert not ERF._changed_since_sent(_rows(version)[-1], version)
    # a second press of the fresh link approves nothing twice
    again = c["public"].http.post(fresh + "/sign", data={"consent_accepted": "yes", "confirmed_signer_name": staff.display_name})
    assert again.status_code == 409
    db.session.expire_all()
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1


def test_withdrawing_still_works_when_nothing_changed_and_is_not_called_a_price_change(env):
    app, c, users, project, version = _job(env, "Synthetic review83 withdraw vs change")
    _send(c, version, users["staff"].email)
    rid = _rows(version)[0].signing_request_id
    c["owner"].http.post(f"/signing-requests/{rid}/void", data={"void_reason": "Wrong person"})
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    assert ERF.outcome(version)["state"] == "voided" and "data-estimate-changed-after-sent" not in _page(c, version)


def test_opening_the_estimate_page_never_changes_the_priced_lines_or_the_pl_figures(env):
    """Reading the page used to write each line's selling price back as plain cost, losing the applied markup, so an unchanged
    estimate looked changed and the P&L the reviewer was sent no longer matched (found 27 Dec 2026)."""
    from app.services import internal_financial_summary as IFS

    app, c, users, project, version = _job(env, "Synthetic review83 read only")
    before = [str(line.sell_price) for s in version.sections for line in s.line_items]
    figures = IA._figures(IFS.data_for(version))
    for _ in range(2):
        c["owner"].get(f"/estimates/{version.estimate_id}/versions/{version.id}", status=200)
        c["owner"].get(f"/projects/{project.id}/guided/pricing", status=200)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    assert [str(line.sell_price) for s in version.sections for line in s.line_items] == before
    assert IA._figures(IFS.data_for(version)) == figures
    _send(c, version, users["staff"].email)
    db.session.expire_all()
    assert not ERF._changed_since_sent(_rows(version)[0], db.session.get(type(version), version.id))
