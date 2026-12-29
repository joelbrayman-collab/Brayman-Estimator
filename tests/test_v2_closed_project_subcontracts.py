"""A closed Project takes no new subcontract commitment: proposing, approving or recording an exception is refused from a stale
Office form, rejecting and everything already approved are kept, and reopening restores the actions. Synthetic data only."""

from __future__ import annotations

from app import db
from app.models import EarlyProcurementException, SubcontractCommitment
from app.services import procurement_gate as P
from app.services.project_operating_lifecycle import close_project, reopen_project
from tests.test_core_close_close_reopen_fg035 import _make_owner
from tests.test_procurement_gate_20261030 import JOEL, app, build_paulusse  # noqa: F401


def _office(app):
    from app.models.user import UserMembership
    from app.services.access_domains import ACCESS_DOMAIN_COMPANY_MANAGEMENT, grant_access_domain
    from tests.auth_fixtures import ensure_office_user, login_office_user

    office = ensure_office_user()
    grant_access_domain(membership_id=UserMembership.query.filter_by(user_id=office.id).one().id,
                        domain_key=ACCESS_DOMAIN_COMPANY_MANAGEMENT)
    db.session.commit()
    http = app.test_client()
    login_office_user(http)
    return http


def _propose(project, name, amount="1900"):
    return P.propose_subcontract(project, actor_name="Ben Brayman (synthetic)", subcontractor_name=name,
                                 scope_text="Exterior trim (synthetic)", amount=amount)


def _state(commitment_id):
    db.session.expire_all()
    return db.session.get(SubcontractCommitment, commitment_id).status


def test_a_closed_project_takes_no_new_subcontract_commitment_from_stale_forms_and_keeps_its_records(app):
    http = _office(app)
    guided, _version, _packages = build_paulusse()
    project = guided.project
    pid = project.id
    url = f"/projects/{pid}/commitments"
    waiting = _propose(project, "Waiting Co (synthetic)")                    # proposed, no exception yet
    excepted = _propose(project, "Excepted Co (synthetic)")                  # proposed, exception recorded before close
    http.post(url, data={"action": "early_exception", "commitment_id": excepted.id, "reason": "Crew booking (synthetic)",
                         "financial_exposure": "2000", "approving_authority": "Joel Brayman, owner (synthetic)"})
    assert EarlyProcurementException.query.count() == 1
    rejectable = _propose(project, "Rejected Co (synthetic)")
    ids = (waiting.id, excepted.id, rejectable.id)
    page = http.get(url).get_data(as_text=True)                              # served while active: offers every action
    assert "data-propose-subcontract" in page
    user, _membership = _make_owner()
    close_project(project, user)
    db.session.expire_all()

    closed = http.get(url).get_data(as_text=True)
    assert "data-closed-subcontracts" in closed
    assert 'value="reject"' in closed
    for control in ("data-propose-subcontract", "data-approve-commitment", "data-commitment-exception"):
        assert control not in closed

    count = SubcontractCommitment.query.count()
    proposed = http.post(url, data={"action": "propose", "subcontractor_name": "New Co (synthetic)", "scope_text": "More work",
                                    "amount": "500"}, follow_redirects=True)
    assert b"Reopen it" in proposed.data and SubcontractCommitment.query.count() == count
    approved = http.post(url, data={"action": "approve", "commitment_id": excepted.id}, follow_redirects=True)
    assert b"Reopen it" in approved.data and _state(excepted.id) == "PROPOSED"
    exc = http.post(url, data={"action": "early_exception", "commitment_id": waiting.id, "reason": "x",
                               "financial_exposure": "2000", "approving_authority": "Joel (synthetic)"}, follow_redirects=True)
    assert b"Reopen it" in exc.data and EarlyProcurementException.query.count() == 1
    rejected = http.post(url, data={"action": "reject", "commitment_id": rejectable.id, "note": "Closed job (synthetic)"})
    assert _state(rejectable.id) == "REJECTED"                               # declining a commitment stays possible
    assert EarlyProcurementException.query.count() == 1 and SubcontractCommitment.query.count() == count
    assert _state(waiting.id) == "PROPOSED"

    reopen_project(db.session.get(type(project), pid), user)
    reopened = http.get(url).get_data(as_text=True)
    for control in ("data-propose-subcontract", "data-approve-commitment", "data-commitment-exception"):
        assert control in reopened
    db.session.expire_all()
    http.post(url, data={"action": "approve", "commitment_id": excepted.id})
    assert _state(excepted.id) == "APPROVED"                                 # the same form works once reopened
    http.post(url, data={"action": "propose", "subcontractor_name": "New Co (synthetic)", "scope_text": "More work",
                         "amount": "500"})
    assert SubcontractCommitment.query.count() == count + 1
