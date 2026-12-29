"""V2-006 C/F: the contract revision and the proposal's pointer to it are saved together or not at all. A failure while
linking leaves NO second contract (never "both exist, proposal points at the old one"), the correction can be retried, the
acceptance and signatures are untouched, an intentional revert still works, and a stale or repeated press creates no
duplicate. Synthetic only."""
from __future__ import annotations

import pytest

from app import db
from app.models.project_contract import GeneratedProjectContract
from app.models.proposal_acceptance import ProposalAcceptance
from app.models.signing import SigningRequest
from app.services import contract_revision as CR
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_contract_revisions import _address, _generate, _own_signing_wording, _proposal_page, _send
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import unsigned  # noqa: F401
from tests.test_v2_second_company_screens_approval import _ready_for_contract


def _rows(project):
    db.session.expire_all()
    return GeneratedProjectContract.query.filter_by(project_id=project.id).order_by(GeneratedProjectContract.id).all()


def _pointer(proposal):
    db.session.expire_all()
    return ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one().contract_id


def test_interrupted_link_leaves_no_half_revision_and_retry_completes(app, unsigned, monkeypatch):
    u = unsigned
    office, project, org = u["office"], u["project"], u["org"]
    proposal, form = _ready_for_contract(u)
    _generate(office, project, form)
    first = _rows(project)[0]
    _own_signing_wording(org)
    accepted = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    facts = (accepted.accepted_name, accepted.accepted_at, accepted.method, accepted.office_note)

    _address(office, project, "9 Corrected Lane")
    import app.routes.project_contract as pc
    real = pc._link_acceptance

    def broken(*a, **k):
        real(*a, **k)           # the pointer is moved, then the save fails
        raise RuntimeError("simulated commit failure while linking")
    monkeypatch.setattr(pc, "_link_acceptance", broken)
    page = _generate(office, project, form).get_data(as_text=True)
    assert "could not be saved, so nothing was changed" in page and "Press Generate contract again" in page
    # Fail closed: one contract, pointer unchanged, the old one is still the one that is current AND sendable.
    assert [r.id for r in _rows(project)] == [first.id] and _pointer(proposal) == first.id
    assert CR.send_blocker(first, org, {}) is None and CR.info(first, org)["is_current"]
    assert f"contract-snapshot-{first.id}" in _proposal_page(office, proposal)
    assert db.session.query(db.func.count()).select_from(GeneratedProjectContract).filter_by(project_id=project.id).scalar() == 1

    # Retry (the same button) now completes both together.
    monkeypatch.setattr(pc, "_link_acceptance", real)
    _generate(office, project, form)
    rows = _rows(project)
    assert len(rows) == 2 and _pointer(proposal) == rows[1].id
    assert CR.send_blocker(rows[0], org, {}) is not None and "tick that you reviewed" in CR.send_blocker(rows[1], org, {})
    after = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    assert (after.accepted_name, after.accepted_at, after.method, after.office_note) == facts


def test_failed_commit_itself_rolls_both_back_and_double_press_makes_no_duplicate(app, unsigned, monkeypatch):
    u = unsigned
    office, project, org = u["office"], u["project"], u["org"]
    proposal, form = _ready_for_contract(u)
    _generate(office, project, form)
    first = _rows(project)[0]
    _address(office, project, "9 Corrected Lane")

    real_commit = db.session.commit
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated database failure at save")
        return real_commit()
    monkeypatch.setattr(db.session, "commit", flaky)
    assert "could not be saved" in _generate(office, project, form).get_data(as_text=True)
    assert [r.id for r in _rows(project)] == [first.id] and _pointer(proposal) == first.id

    _generate(office, project, form)            # retry
    _generate(office, project, form)            # a second press / delayed retry of the same correction
    rows = _rows(project)
    assert len(rows) == 2 and _pointer(proposal) == rows[1].id


def test_intentional_revert_survives_an_interrupted_press_and_leaves_no_copy(app, unsigned, monkeypatch):
    u = unsigned
    office, project, org = u["office"], u["project"], u["org"]
    proposal, form = _ready_for_contract(u)
    _generate(office, project, form)
    first = _rows(project)[0]
    _address(office, project, "9 Corrected Lane")
    _generate(office, project, form)
    second = _rows(project)[1]
    assert _pointer(proposal) == second.id
    _address(office, project, "2 Mill Road")  # the original facts again
    import app.routes.project_contract as pc
    real = pc._link_acceptance
    monkeypatch.setattr(pc, "_link_acceptance", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert "could not be saved" in _generate(office, project, form).get_data(as_text=True)
    assert _pointer(proposal) == second.id and len(_rows(project)) == 2   # still exactly as before the press
    monkeypatch.setattr(pc, "_link_acceptance", real)
    assert "no second copy" in _generate(office, project, form).get_data(as_text=True)
    assert len(_rows(project)) == 2 and _pointer(proposal) == first.id
    assert CR.info(second, org)["replaced_by"].id == first.id
    assert SigningRequest.query.count() == 0


def test_stale_send_after_interrupted_correction_and_repeat_press(app, unsigned, monkeypatch):
    u = unsigned
    office, project, org = u["office"], u["project"], u["org"]
    proposal, form = _ready_for_contract(u)
    _generate(office, project, form)
    first = _rows(project)[0]
    _own_signing_wording(org)
    _address(office, project, "9 Corrected Lane")
    import app.routes.project_contract as pc
    monkeypatch.setattr(pc, "_link_acceptance", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    _generate(office, project, form)
    # The office page is still consistent: sending the (only, current) contract is not blocked by a ghost revision.
    page, _f = _send(office, project, first.id, reviewed=None)
    assert "replaced by" not in page
    assert SigningRequest.query.filter_by(source_record_id=first.id).count() == 1
    # Now that it is out for signature, a retried correction must be refused plainly at send time.
    monkeypatch.undo()
    _generate(office, project, form)
    rows = _rows(project)
    assert len(rows) == 2
    second = rows[1]
    blocked, _f = _send(office, project, second.id, reviewed=True)
    assert "already out for signature" in blocked
    assert SigningRequest.query.filter_by(source_record_id=second.id).count() == 0
