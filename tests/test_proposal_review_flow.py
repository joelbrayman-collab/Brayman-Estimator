"""One-tap proposal flow: the reviewer is a member of the company (never hardcoded), Send to Client waits for approval."""
from __future__ import annotations

from app import db
from app.services import internal_approval as IA
from app.services import proposal_review_flow as RF
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_customer_estimate_approval import _earlier_revs, _link, _mail, _rev10_job, _sign, env  # noqa: F401


def test_reviewer_candidates_are_company_office_members_not_the_sender(env):
    app, c, users = env
    owner, staff = users["owner"], users["staff"]
    emails = {r.email for r in RF.reviewer_candidates(ORG, exclude_user_id=owner.id)}
    assert staff.email.lower() in emails
    assert owner.email.lower() not in emails


def test_page_shows_dynamic_reviewer_button_and_client_button_waits(env):
    app, c, users = env
    _project, _guided, proposal = _rev10_job(c, "Synthetic quick send job")
    page = c["owner"].get(f"/proposals/{proposal.id}")
    assert "data-quick-send-review" in page and "for Review" in page
    assert "Send to Ben" not in page  # not hardcoded: named from the company's own team
    assert "data-quick-send-client" in page and "disabled" in page  # client send is off until approval


def test_one_tap_review_freezes_sends_then_client_button_turns_on(env):
    app, c, users = env
    _project, _guided, proposal = _rev10_job(c, "Synthetic one tap job")
    staff = users["staff"]
    c["owner"].post(f"/proposals/{proposal.id}/send-for-review", data={"reviewer_email": staff.email})
    flashes = c["owner"].flashes()
    assert any("for review" in m for m in flashes), flashes
    db.session.expire_all()
    assert IA.customer_issue_status(proposal)["state"] == "awaiting"
    page = c["owner"].get(f"/proposals/{proposal.id}")
    assert 'data-quick-review-state="awaiting"' in page
    # The reviewer signs the existing CaliSIGN approval; then Send to Client is live.
    link = _link(_mail(app)[0])
    _sign(c, link, name=staff.display_name)
    page = c["owner"].get(f"/proposals/{proposal.id}")
    assert "data-quick-client-form" in page and "data-quick-send-client" in page


def test_cannot_send_for_review_to_someone_outside_the_company(env):
    app, c, users = env
    _project, _guided, proposal = _rev10_job(c, "Synthetic outsider job")
    c["owner"].post(f"/proposals/{proposal.id}/send-for-review", data={"reviewer_email": "stranger@example.invalid"})
    assert any("Choose a reviewer" in m for m in c["owner"].flashes())
    assert IA.customer_issue_status(proposal)["state"] in ("not_frozen",)


def test_proposal_preview_carries_powered_by_footer(env):
    app, c, users = env
    _project, _guided, proposal = _rev10_job(c, "Synthetic footer job")
    assert "Powered by CalibraytAI" in c["owner"].get(f"/proposals/{proposal.id}/preview")
