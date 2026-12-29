"""V2-006 C/F: one accepted proposal, several revisions of its contract. The acceptance and each signing history are kept;
exactly one revision is current; the proposal page points at it; a replaced or stale revision cannot be sent; a revision
needs an explicit review tick; an earlier one out for signature must be voided first; changed-then-reverted facts return to
the first contract without a copy. Synthetic only; every button is the one on the page."""
from __future__ import annotations

from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import unsigned  # noqa: F401
from tests.test_v2_second_company_screens_approval import _ready_for_contract
from tests.test_v2_second_company_visible_controls_to_closeout import press

from app import db
from app.models.project_contract import GeneratedProjectContract
from app.models.proposal_acceptance import ProposalAcceptance
from app.models.signing import SigningRequest
from app.services import contract_revision as CR


def _own_signing_wording(org):
    """The platform owner gives the company its OWN signing wording (synthetic here); without it nothing can be sent."""
    from app.models.signing import AUTHORITY_PRODUCTION, SigningConsentVersion
    row = SigningConsentVersion(organization_id=org, version_code="SYNTH-OWN-CONSENT-001", authority_class=AUTHORITY_PRODUCTION,
                                body_text="Synthetic test consent wording for this company only.", created_by_identifier="platform owner (test)")
    db.session.add(row)
    db.session.commit()


def _address(office, project, street):
    _fresh()
    office.post(f"/projects/{project.id}/location/edit", data=dict(
        street=street, municipality="Ottawa", province_state="Ontario", postal_zip="K1A 0B1", country="Canada",
        permit_context_class="", updated_by="Ola Office"), follow_redirects=True)


def _generate(office, project, form):
    _fresh()
    return office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)


def _proposal_page(office, proposal):
    _fresh()
    return office.get(f"/proposals/{proposal.id}").get_data(as_text=True)


def _send(office, project, contract_id, *, reviewed):
    fields = {"signer_name": "Mill Owner (synthetic)", "signer_email": "owner@example.invalid"}
    if reviewed:
        fields["reviewed_revision"] = "yes"
    _fresh()
    page = office.get(f"/projects/{project.id}/contract")
    from lxml.html import fromstring
    form = next((f for f in fromstring(page.get_data(as_text=True)).findall(".//form")
                 if (f.get("action") or "").endswith(f"/contract/{contract_id}/send-for-signature")), None)
    assert form is not None, f"no send control for contract {contract_id}"
    data = {i.attrib["name"]: i.get("value", "") for i in form.findall(".//input") if i.get("name") and i.get("type") == "hidden"}
    data.update(fields)
    if reviewed is None:
        data.pop("reviewed_revision", None)
    _fresh()
    return office.post(form.attrib["action"], data=data, follow_redirects=True).get_data(as_text=True), form


def test_revisions_keep_history_point_at_the_current_one_and_guard_send(app, unsigned):
    u = unsigned
    office, project = u["office"], u["project"]
    proposal, form = _ready_for_contract(u)
    org = u["org"]
    _generate(office, project, form)
    db.session.expire_all()
    first = GeneratedProjectContract.query.filter_by(project_id=project.id).one()
    # without the company's own signing wording the send is refused plainly, and nothing is created
    refused, _f = _send(office, project, first.id, reviewed=None)
    assert "has not set up its own signing wording" in refused and SigningRequest.query.count() == 0
    _own_signing_wording(org)
    accepted = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    facts = (accepted.accepted_name, accepted.accepted_at, accepted.method, accepted.office_channel, accepted.office_note)
    assert accepted.contract_id == first.id
    assert f"contract-snapshot-{first.id}" in _proposal_page(office, proposal)
    assert "data-contract-revised" not in _proposal_page(office, proposal)

    # --- the address is corrected: a second contract; the page now targets it and says what stands and what changed
    _address(office, project, "9 Corrected Lane")
    _generate(office, project, form)
    db.session.expire_all()
    rows = GeneratedProjectContract.query.filter_by(project_id=project.id).order_by(GeneratedProjectContract.id).all()
    assert len(rows) == 2
    second = rows[1]
    accepted = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    assert accepted.contract_id == second.id
    assert (accepted.accepted_name, accepted.accepted_at, accepted.method, accepted.office_channel, accepted.office_note) == facts, \
        "the client's acceptance is untouched by a revision"
    page = _proposal_page(office, proposal)
    assert f"contract-snapshot-{second.id}" in page and f"contract-snapshot-{first.id}" not in page
    assert "data-contract-revised" in page and "not a new acceptance" in page and "site address" in page
    info = CR.info(second, org)
    assert info["is_current"] and info["is_revision"] and any("site address" in c for c in info["changes"])
    assert CR.info(first, org)["replaced_by"].id == second.id
    review = office.get(f"/projects/{project.id}/contract").get_data(as_text=True)
    assert 'data-contract-revision="current"' in review and 'data-contract-revision="replaced"' in review
    assert f"/contract/{first.id}/send-for-signature" not in review, "a replaced revision shows no send control"
    assert "data-revision-review" in review, "the current revision asks for an explicit review tick"
    from app.services.proposal_acceptance import acceptance_for_contract
    assert acceptance_for_contract(first.id, org).id == acceptance_for_contract(second.id, org).id == accepted.id

    # --- stale revision and missing review are refused; nothing is created
    stale = office.post(f"/projects/{project.id}/contract/{first.id}/send-for-signature",
                        data={"signer_name": "X", "signer_email": "x@example.invalid"}, follow_redirects=True).get_data(as_text=True)
    assert f"was replaced by {second.contract_number}" in stale
    unreviewed, _f = _send(office, project, second.id, reviewed=None)
    assert "tick that you reviewed it" in unreviewed
    db.session.expire_all(); assert SigningRequest.query.count() == 0

    # --- reviewed: it goes out (local outbox only); a second correction cannot be sent while that one is out
    ok, _f = _send(office, project, second.id, reviewed=True)
    db.session.expire_all()
    out = SigningRequest.query.one()
    assert out.source_record_id == second.id
    _address(office, project, "12 Third Street")
    _generate(office, project, form)
    db.session.expire_all()
    third = GeneratedProjectContract.query.filter_by(project_id=project.id).order_by(GeneratedProjectContract.id).all()[-1]
    assert third.id not in (first.id, second.id)
    blocked, _f = _send(office, project, third.id, reviewed=True)
    assert f"Contract {second.contract_number} is already out for signature" in blocked
    db.session.expire_all(); assert SigningRequest.query.count() == 1

    # --- void the old request from its own control; now the current revision can be sent; the old history stays
    press(office, f"/projects/{project.id}/contract", f"/signing-requests/{out.id}/void", {"void_reason": "Address was corrected"})
    sent, _f = _send(office, project, third.id, reviewed=True)
    db.session.expire_all()
    assert SigningRequest.query.count() == 2
    assert {r.source_record_id for r in SigningRequest.query.all()} == {second.id, third.id}
    assert SigningRequest.query.filter_by(source_record_id=second.id).one().status == "VOIDED"
    assert GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 3


def test_changed_then_reverted_facts_return_to_the_first_contract_without_a_copy(app, unsigned):
    u = unsigned
    office, project = u["office"], u["project"]
    proposal, form = _ready_for_contract(u)
    org = u["org"]
    _own_signing_wording(org)
    _generate(office, project, form)
    db.session.expire_all()
    first = GeneratedProjectContract.query.filter_by(project_id=project.id).one()
    _address(office, project, "9 Corrected Lane")
    _generate(office, project, form)
    db.session.expire_all()
    second = GeneratedProjectContract.query.filter_by(project_id=project.id).order_by(GeneratedProjectContract.id).all()[-1]
    assert CR.current_contract(proposal.id, org).id == second.id
    _address(office, project, "2 Mill Road")  # reverted to the original facts
    again = _generate(office, project, form).get_data(as_text=True)
    assert "no second copy" in again
    db.session.expire_all()
    assert GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 2
    assert CR.current_contract(proposal.id, org).id == first.id, "the contract that matches the facts is current again"
    assert CR.info(second, org)["replaced_by"].id == first.id
    page = _proposal_page(office, proposal)
    assert f"contract-snapshot-{first.id}" in page and "data-contract-revised" in page
    # the first was never sent, so after the revert it needs no review tick; the replaced one cannot be sent
    sent, _f = _send(office, project, first.id, reviewed=None)
    db.session.expire_all()
    assert SigningRequest.query.filter_by(source_record_id=first.id).count() == 1
    stale = office.post(f"/projects/{project.id}/contract/{second.id}/send-for-signature",
                        data={"signer_name": "X", "signer_email": "x@example.invalid"}, follow_redirects=True).get_data(as_text=True)
    assert f"was replaced by {first.contract_number}" in stale
