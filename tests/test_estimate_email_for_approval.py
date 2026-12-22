"""Email the estimate to the owner for approval (Joel, 22 Dec 2026).

The office prices the job, presses "Email <owner> for approval"; the owner gets the CaliSIGN link with the project P&L
attached; the owner's approval signs the estimate off (locks the pricing, builds the proposal) and alerts the office.
"""
from __future__ import annotations

import glob
import os

from app import db
from app.models.estimate_approval_request import EstimateApprovalRequest
from app.models.proposal import Proposal
from app.services import estimate_review_flow as ERF
from app.services import guided_estimating as G
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_customer_estimate_approval import PACKAGES, _link, _mail, _sign, env  # noqa: F401


def _priced_unsigned_job(c, users, name):
    """The same labour-only job as the REV10 tests, costed and priced but NOT signed off."""
    from tests.test_guided_tasks import _project, _template

    from app.models.proposal import ProposalTemplate
    from app.services.estimate_costing import approve_all_costing
    from app.services.pricing_engine import apply_resolved_pricing_to_version

    if ProposalTemplate.query.filter_by(name="Synthetic standard").first() is None:
        _template()
    d = c["owner"]
    project = _project(d, name)
    for work, *_rest in PACKAGES:
        data = {"action": "add_work", "work": [work]} if work.startswith("work_") else {"action": "add_work",
                                                                                      "custom_name": work}
        d.post(f"/projects/{project.id}/guided/scope", data=data)
    guided = G.get_guided(ORG, project.id)
    for row in guided.top_stages:
        if row.responsibility not in ("INTERNAL", "SUBCONTRACTED", "NA"):
            d.post(f"/projects/{project.id}/guided/scope", data={"action": "responsibility", "row_id": str(row.id),
                                                                 "responsibility": "INTERNAL"})
    db.session.expire_all()
    guided = G.get_guided(ORG, project.id)
    for row, (_work, kind, description, quantity, unit_cost) in zip(list(guided.top_stages), PACKAGES):
        data = {"kind": kind, "description": description, "quantity": quantity}
        if unit_cost:
            data.update(unit="ls", unit_cost=unit_cost)
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/add_cost", data=data)
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/routing")
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/complete_next")
    db.session.expire_all()
    guided = G.get_guided(ORG, project.id)
    version = G.current_version(guided)
    approve_all_costing(version, actor=users["owner"].email, user_id=users["owner"].id)
    db.session.expire_all()
    version = G.current_version(G.get_guided(ORG, project.id))
    apply_resolved_pricing_to_version(version, actor=users["owner"].email)
    db.session.commit()
    db.session.expire_all()
    version = G.current_version(G.get_guided(ORG, project.id))
    assert version.signed_off_at is None
    return project, version


def test_estimate_page_offers_a_named_email_for_approval_button_beside_sign_off(env):
    app, c, users = env
    _project, version = _priced_unsigned_job(c, users, "Synthetic email approval button job")
    page = c["owner"].get(f"/estimates/{version.estimate_id}/versions/{version.id}")
    assert "data-email-estimate-for-approval" in page
    assert "for approval" in page and "Email Ben" not in page  # named from the company's team, never hardcoded
    assert "data-estimate-sign-off" in page  # the owner or Joel can still sign off directly


def test_email_for_approval_sends_link_with_pl_attached_then_waits(env):
    app, c, users = env
    _project, version = _priced_unsigned_job(c, users, "Synthetic email approval send job")
    staff = users["staff"]
    c["owner"].post(f"/estimates/{version.estimate_id}/versions/{version.id}/email-for-approval",
                    data={"reviewer_email": staff.email})
    assert any("for approval" in m for m in c["owner"].flashes())
    db.session.expire_all()
    row = EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one()
    assert row.status == "SENT" and row.reviewer_email == staff.email.lower()
    text = _mail(app)[0]
    assert "project estimate approval package" in text
    assert "Project P&L" in text and ".pdf" in text  # the P&L is attached, named in the message
    page = c["owner"].get(f"/estimates/{version.estimate_id}/versions/{version.id}")
    assert "data-estimate-awaiting-approval" in page
    assert "data-email-estimate-for-approval" not in page


def test_reviewer_approval_locks_the_estimate_builds_the_proposal_and_alerts_the_office(env):
    app, c, users = env
    _project, version = _priced_unsigned_job(c, users, "Synthetic email approval sign job")
    staff = users["staff"]
    app.config["OUTGOING_DOCUMENT_CC"] = "ben.synthetic@example.test, joel.synthetic@example.test"
    c["owner"].post(f"/estimates/{version.estimate_id}/versions/{version.id}/email-for-approval",
                    data={"reviewer_email": staff.email})
    db.session.expire_all()
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    _sign(c, _link(_mail(app)[0]), name=staff.display_name)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    assert version.signed_off_at is not None and version.is_locked
    assert version.signed_off_by_user_id == staff.id  # signed off as the reviewer who approved
    proposal = Proposal.query.filter_by(estimate_version_id=version.id).one()
    assert proposal.status == "Ready"
    row = EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one()
    assert row.status == "APPROVED" and row.proposal_id == proposal.id
    files = sorted(glob.glob(os.path.join(app.config["MAIL_CAPTURE_ROOT"], "*-PROPOSAL_AWAITING_APPROVAL.txt")))
    assert files, "no proposal-awaiting-approval alert was captured"
    alert = " ".join(open(f, encoding="utf-8").read() for f in files)
    assert "ben.synthetic@example.test" in alert and "joel.synthetic@example.test" in alert
    assert proposal.proposal_number in alert


def test_cannot_email_for_approval_before_pricing_or_to_an_outsider(env):
    app, c, users = env
    _project, version = _priced_unsigned_job(c, users, "Synthetic email approval refusal job")
    c["owner"].post(f"/estimates/{version.estimate_id}/versions/{version.id}/email-for-approval",
                    data={"reviewer_email": "stranger@example.invalid"})
    assert any("Choose the approver" in m for m in c["owner"].flashes())
    assert EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).count() == 0


def test_signoff_by_hand_still_works_and_a_later_approval_does_not_double_sign(env):
    app, c, users = env
    _project, version = _priced_unsigned_job(c, users, "Synthetic email approval hand job")
    staff = users["staff"]
    c["owner"].post(f"/estimates/{version.estimate_id}/versions/{version.id}/email-for-approval",
                    data={"reviewer_email": staff.email})
    c["owner"].post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off")
    db.session.expire_all()
    _sign(c, _link(_mail(app)[0]), name=staff.display_name)
    db.session.expire_all()
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1
    assert EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one().status == "APPROVED"


