"""V2-006 withdraw82: an estimate waiting on an internal reviewer can be withdrawn on purpose from the estimate page and from
Review Pricing. It uses the existing signing void POST (reason, CSRF, a safe return), keeps history, kills the old link,
refuses a repeat, and a fresh review can then be sent and approved once. Synthetic only."""
from __future__ import annotations

import re

from app import db
from app.models.estimate_approval_request import EstimateApprovalRequest
from app.models.proposal import Proposal
from app.models.signing import SigningRequest
from tests.test_customer_estimate_approval import _link, _mail, env  # noqa: F401
from tests.test_v2_review62 import _send, _url
from tests.test_v2_review79 import _job, _page, _rows, _stale


def _form(page):
    m = re.search(r'<form[^>]*data-withdraw-review-request[^>]*action="([^"]+)"|<form method="post" action="([^"]+)"[^>]*data-withdraw-review-request', page)
    return (m.group(1) or m.group(2)) if m else None


def _pending(c, version, who):
    app = c["app"] if isinstance(c, dict) and "app" in c else None
    _send(c, version, who.email)
    db.session.expire_all()
    return _rows(version)[-1]


def test_the_waiting_estimate_offers_withdraw_and_it_voids_with_a_reason_and_returns_to_the_estimate(env):
    app, c, users, project, version = _job(env, "Synthetic withdraw82 job")
    staff = users["staff"]
    _send(c, version, staff.email)
    old_link = _link(_mail(app)[0])
    page = _page(c, version)
    assert "data-estimate-awaiting-approval" in page and "Withdraw review request" in page
    request = SigningRequest.query.filter_by(id=_rows(version)[0].signing_request_id).one()
    assert f"/signing-requests/{request.id}/void" in page and 'name="csrf_token"' in page and 'name="void_reason"' in page
    r = c["owner"].http.post(f"/signing-requests/{request.id}/void", data={"void_reason": "  "})
    assert [x.status for x in _rows(version)] == ["SENT"], "a reason is required"
    done = c["owner"].http.post(f"/signing-requests/{request.id}/void",
                                data={"void_reason": "Wrong reviewer (synthetic)", "return_to": _url(version)})
    assert done.status_code == 302 and done.headers["Location"].endswith(_url(version))
    db.session.expire_all()
    assert [x.status for x in _rows(version)] == ["CANCELLED"]
    assert SigningRequest.query.get(request.id).status == "VOIDED"
    after = _page(c, version)
    assert 'data-estimate-approval-ended="voided"' in after and "data-estimate-awaiting-approval" not in after
    _stale(c, old_link, staff)
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0


def test_the_return_is_same_site_only_and_defaults_to_the_estimate(env):
    app, c, users, project, version = _job(env, "Synthetic withdraw82 return job")
    _send(c, version, users["staff"].email)
    rid = _rows(version)[0].signing_request_id
    done = c["owner"].http.post(f"/signing-requests/{rid}/void", data={"void_reason": "No longer needed", "return_to": "https://evil.example/x"})
    assert done.status_code == 302 and "evil.example" not in done.headers["Location"] and done.headers["Location"].endswith(_url(version))


def test_a_second_press_is_refused_and_nothing_is_duplicated_and_history_is_kept(env):
    app, c, users, project, version = _job(env, "Synthetic withdraw82 twice job")
    _send(c, version, users["staff"].email)
    rid = _rows(version)[0].signing_request_id
    for _ in range(2):
        c["owner"].http.post(f"/signing-requests/{rid}/void", data={"void_reason": "Changed my mind"})
    db.session.expire_all()
    assert [x.status for x in _rows(version)] == ["CANCELLED"] and SigningRequest.query.filter_by(id=rid).count() == 1


def test_a_fresh_review_can_be_sent_after_a_withdrawal_and_is_approved_exactly_once(env):
    from tests.test_customer_estimate_approval import _sign
    app, c, users, project, version = _job(env, "Synthetic withdraw82 retry job")
    staff = users["staff"]
    _send(c, version, staff.email)
    first = _link(_mail(app)[0])
    c["owner"].http.post(f"/signing-requests/{_rows(version)[0].signing_request_id}/void", data={"void_reason": "Fix the price first"})
    _send(c, version, staff.email)
    db.session.expire_all()
    assert [x.status for x in _rows(version)] == ["CANCELLED", "SENT"]
    _send(c, version, staff.email)  # a duplicate send while one is waiting adds nothing
    db.session.expire_all()
    assert [x.status for x in _rows(version)] == ["CANCELLED", "SENT"]
    # Check navigation as well as submitting an already-open form.
    closed = c["public"].http.get(first, follow_redirects=True)
    assert closed.status_code in (403, 404, 410)
    assert b"data-sign-submit" not in closed.data
    _stale(c, first, staff)
    new_link = _link(_mail(app)[-1])
    assert new_link != first
    _sign(c, new_link, staff)
    db.session.expire_all()
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1
    assert [x.status for x in _rows(version)] == ["CANCELLED", "APPROVED"]


def test_only_someone_who_may_manage_the_approval_sees_or_can_use_withdraw(env):
    app, c, users, project, version = _job(env, "Synthetic withdraw82 roles job")
    _send(c, version, users["staff"].email)
    rid = _rows(version)[0].signing_request_id
    assert c["crew"].http.post(f"/signing-requests/{rid}/void", data={"void_reason": "x"}).status_code in (302, 403, 404)
    db.session.expire_all()
    assert [x.status for x in _rows(version)] == ["SENT"]
    assert SigningRequest.query.get(rid).status != "VOIDED"
    # no control once the review is over
    c["owner"].http.post(f"/signing-requests/{rid}/void", data={"void_reason": "done"})
    assert "Withdraw review request" not in _page(c, version)


def test_review_pricing_offers_withdraw_for_the_waiting_summary_and_returns_there(env):
    app, c, users, project, version = _job(env, "Synthetic withdraw82 pricing job")
    _send(c, version, users["staff"].email)
    page = c["owner"].get(f"/projects/{project.id}/guided/pricing").text if hasattr(c["owner"].get(f"/projects/{project.id}/guided/pricing"), "text") else c["owner"].get(f"/projects/{project.id}/guided/pricing")
    assert "data-withdraw-review-request" in page and "Withdraw review request" in page
    assert f"/projects/{project.id}/guided/pricing#ts-review-internal-approval" in page
