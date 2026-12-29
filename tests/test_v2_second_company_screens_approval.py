"""V2-006 (automated, synthetic): in a provisioned second company, sign-off, sending (to the local outbox only), and the office's
recorded acceptance happen on the real authenticated screens by a real signed-in person; the filed internal summary carries that
person's id and nothing is logged as a filing error; roles and the other company are kept apart."""
from __future__ import annotations

import logging

import pytest

from app import db
from app.models.proposal_acceptance import ProposalAcceptance
from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION, TransactionalMessage
from app.models.user import User
from app.services import proposal_acceptance as PA
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import _post, co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import unsigned  # noqa: F401
from tests.test_change_order_review_workflow import app  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def test_sign_off_send_and_recorded_acceptance_on_the_screens_in_the_second_company(app, unsigned, caplog):  # noqa: C901
    u = unsigned
    a, office, field = u["admin"], u["office"], u["field"]
    version = u["version"]
    base = f"/estimates/{version.estimate_id}/versions/{version.id}"
    caplog.set_level(logging.WARNING)
    # a field-only person cannot sign off; nothing changes
    _fresh(); assert field.post(base + "/sign-off").status_code in (302, 403)
    db.session.expire_all()
    assert db.session.get(type(version), version.id).signed_off_at is None
    # the admin signs off on the screen
    r = _post(a, base + "/sign-off")
    assert r.status_code == 302
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    rae = User.query.filter_by(email="rae@example.invalid").one()
    assert version.signed_off_at is not None and version.signed_off_by_user_id == rae.id
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    assert proposal.status == "Ready" and proposal.organization_id == u["org"]
    # sending goes to the local outbox only; a second press is not a second proposal
    sent = _post(a, f"/proposals/{proposal.id}/send-to-client", client_name="Mill Owner (synthetic)",
                 client_email="owner@example.invalid", valid_days="14")
    assert sent.status_code == 302
    db.session.expire_all()
    proposal = db.session.get(PA.Proposal, proposal.id)
    assert proposal.status == "Issued"
    assert TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).count() == 1
    # the office records the acceptance; a repeat changes nothing
    d = dict(channel="Phone", client_name="Mill Owner (synthetic)", note="Phoned Monday, accepted the price")
    _fresh(); rec = office.post(f"/proposals/{proposal.id}/record-acceptance", data=d, follow_redirects=True)
    page = rec.get_data(as_text=True)
    assert "Acceptance recorded." in page and "contract was generated and is ready to send" not in page
    assert "could not be made yet" in page
    db.session.expire_all()
    rows = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).all()
    assert len(rows) == 1 and rows[0].recorded_by_user_id is not None
    assert db.session.get(PA.Proposal, proposal.id).status == "Accepted"
    # the second company has no commercial facts for a contract yet: the screen says so instead of claiming one was made
    assert rows[0].contract_id is None and rows[0].contract_block_code
    assert _post(office, f"/proposals/{proposal.id}/record-acceptance", **d).status_code == 302
    assert ProposalAcceptance.query.filter_by(proposal_id=proposal.id).count() == 1
    # filing the internal summary did not fail (the old fixture's id-less signer logged a TypeError here)
    assert not [x for x in caplog.records if "internal" in x.getMessage().lower() and x.levelno >= logging.WARNING], \
        [x.getMessage() for x in caplog.records]
    assert not [x for x in caplog.records if x.exc_info and x.exc_info[0] is TypeError]
    # the default company sees none of it
    assert PA.Proposal.query.filter_by(organization_id=ORG, id=proposal.id).count() == 0


def test_a_blocked_contract_says_exactly_what_is_missing_links_only_what_the_person_may_fix_and_retries_on_the_screen(app, unsigned):
    u = unsigned
    a, office, field = u["admin"], u["office"], u["field"]
    version, project = u["version"], u["project"]
    base = f"/estimates/{version.estimate_id}/versions/{version.id}"
    _post(a, base + "/sign-off")
    db.session.expire_all()
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    _post(a, f"/proposals/{proposal.id}/send-to-client", client_name="Mill Owner (synthetic)", client_email="owner@example.invalid",
          valid_days="14")
    d = dict(channel="Phone", client_name="Mill Owner (synthetic)", note="Phoned Monday, accepted the price")
    _fresh(); page = office.post(f"/proposals/{proposal.id}/record-acceptance", data=d, follow_redirects=True).get_data(as_text=True)
    # no raw code anywhere on the page; the missing fact is named, with the screen that fixes it
    assert "MISSING_COMMERCIAL_FACTS" not in page and "CONTRACT_GENERATION_ERROR" not in page
    assert 'data-contract-gap="ADDRESS"' in page and "The job has no street address and municipality." in page
    assert f"/projects/{project.id}/location/edit" in page
    # the Contract page says the same and the failed Generate press names it in plain words, still without a code
    _fresh(); cpage = office.get(f"/projects/{project.id}/contract").get_data(as_text=True)
    assert 'data-contract-gap="ADDRESS"' in cpage
    form = dict(estimate_version_id=version.id, proposal_id=proposal.id)
    _fresh(); r = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    t = r.get_data(as_text=True)
    assert "Missing:" in t and "street address" in t and "MISSING_COMMERCIAL_FACTS" not in t
    # a field-only person cannot reach the fix or the retry
    _fresh(); assert field.get(f"/projects/{project.id}/location/edit").status_code in (302, 403, 404)
    # the office adds the real address on the screen; nothing is defaulted in for them
    db.session.expire_all()
    assert (db.session.get(type(project), project.id).address or "") == ""
    _fresh(); fix = office.post(f"/projects/{project.id}/location/edit", data=dict(
        street="2 Mill Road", municipality="Ottawa", province_state="ON", postal_zip="K1A 0B1", country="Canada",
        permit_context_class="", updated_by="Ola Office"), follow_redirects=True)
    assert fix.status_code == 200
    # the retry now gets past the address; whatever still stands in the way is named, and is not something this person can skip
    _fresh(); r2 = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    t2 = r2.get_data(as_text=True)
    assert "MISSING_COMMERCIAL_FACTS" not in t2 and "NO_ACTIVE_PACKAGE" not in t2 and "Office detail" not in t2
    assert "Missing:" in t2 and "street address" not in t2.split("Missing:")[-1].split("</div>")[0]
    assert "Ask the platform owner to set it up for this company; it cannot be skipped." in t2
    assert "/platform/companies" not in t2  # a company's own office is not offered the platform owner's setup screen
    _fresh(); cpage2 = office.get(f"/projects/{project.id}/contract").get_data(as_text=True)
    assert 'data-contract-gap="ADDRESS"' not in cpage2 and "Ask the platform owner" in cpage2
    # nothing was made up to get past it: still no contract, the address is the one typed
    from app.models.project_contract import GeneratedProjectContract
    assert GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 0


def test_the_setup_link_is_offered_to_the_platform_owner_only(app, unsigned):
    from app.models.user import User
    from app.services.contract_readiness import setup_gap

    org = unsigned["org"]
    owner = User.query.filter_by(email="rae@example.invalid").one()  # the second company's admin: not the platform owner
    with app.test_request_context("/"):
        assert setup_gap("NO_ACTIVE_PACKAGE", org, owner)["fix_url"] is None
        from tests.auth_fixtures import ensure_office_user

        platform_owner = ensure_office_user()
        gap = setup_gap("NO_ACTIVE_PACKAGE", org, platform_owner)
        assert gap["fix_url"] == f"/platform/companies/{org}/setup" and gap["who"] == "platform owner"
        assert setup_gap("SOMETHING_ELSE", org, platform_owner) is None


def _accept_on_screens(u):
    a, office = u["admin"], u["office"]
    version = u["version"]
    base = f"/estimates/{version.estimate_id}/versions/{version.id}"
    _post(a, base + "/sign-off")
    db.session.expire_all()
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    _post(a, f"/proposals/{proposal.id}/send-to-client", client_name="Mill Owner (synthetic)", client_email="owner@example.invalid",
          valid_days="14")
    _post(office, f"/proposals/{proposal.id}/record-acceptance", channel="Phone", client_name="Mill Owner (synthetic)",
          note="Phoned Monday, accepted the price")
    db.session.expire_all()
    return proposal


def test_second_company_contract_is_made_on_retry_once_synthetic_wording_is_active_and_the_address_is_real(app, unsigned):
    from datetime import date

    from app.models.project_contract import GeneratedProjectContract
    from app.services.jurisdiction import ensure_jurisdiction_seed
    from tests.test_contract_generation_fg024 import SYNTHETIC_WARRANTY_BODY, _object, _package

    u = unsigned
    office, project = u["office"], u["project"]
    ensure_jurisdiction_seed(commit=True)
    proposal = _accept_on_screens(u)
    form = dict(estimate_version_id=u["version"].id, proposal_id=proposal.id)
    # 1. address missing -> named; the office adds it on the screen (Ontario, structured)
    _fresh(); fix = office.post(f"/projects/{project.id}/location/edit", data=dict(
        street="2 Mill Road", municipality="Ottawa", province_state="Ontario", postal_zip="K1A 0B1", country="Canada",
        permit_context_class="", updated_by="Ola Office"), follow_redirects=True)
    assert fix.status_code == 200
    # 2. no contract wording is active yet: named as platform-owner setup, nothing generated, no bypass
    _fresh(); t = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True).get_data(as_text=True)
    assert "Ask the platform owner" in t and GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 0
    # 3. the platform owner's side (here a synthetic, test-only package and clauses, never the approved template) becomes active
    package = _package(code="TEST-ON-ACTIVE-V2", jurisdiction_code="CA-ON", library_state="ACTIVE",
                       counsel_approved_by="Counsel Test", effective_from=date(2026, 1, 1))
    _object(package)
    _object(package, kind="warranty", body=SYNTHETIC_WARRANTY_BODY)
    # 4. the same Generate button is the retry
    _fresh(); t2 = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True).get_data(as_text=True)
    rows = GeneratedProjectContract.query.filter_by(project_id=project.id).all()
    assert len(rows) == 1 and rows[0].organization_id == u["org"]
    # the acceptance on the proposal now points at the contract, and the page no longer says it could not be made
    from app.models.proposal_acceptance import ProposalAcceptance
    db.session.expire_all()
    acc = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    assert acc.contract_id == rows[0].id and acc.contract_block_code is None
    _fresh(); page = office.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "data-contract-ready" in page and "data-contract-blocked" not in page
    # tenancy and roles: the field-only person and the default company cannot fetch it
    _fresh(); assert u["field"].get(f"/projects/{project.id}/contract/{rows[0].id}/download").status_code in (302, 403, 404)
    assert GeneratedProjectContract.query.filter_by(organization_id=ORG).count() == 0
    # a second press, and a delayed retry on a later day, make no second contract for the same acceptance
    from datetime import timedelta
    _fresh(); office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    for row in GeneratedProjectContract.query.filter_by(project_id=project.id).all():
        row.generated_at = row.generated_at - timedelta(days=2)
        snap = row.snapshot
        snap.commercial_variables_json = {**snap.commercial_variables_json, "contract_date": "2020-01-01"}
    db.session.commit()
    _fresh(); late = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True).get_data(as_text=True)
    assert "no second copy" in late
    db.session.expire_all()
    assert GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 1
    # a legitimate revision (the site address was corrected) is its own contract, and the first one is untouched
    first_id = rows[0].id
    _fresh(); office.post(f"/projects/{project.id}/location/edit", data=dict(
        street="9 Corrected Lane", municipality="Ottawa", province_state="Ontario", postal_zip="K1A 0B1", country="Canada",
        permit_context_class="", updated_by="Ola Office"), follow_redirects=True)
    _fresh(); office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    db.session.expire_all()
    ids = sorted(r.id for r in GeneratedProjectContract.query.filter_by(project_id=project.id).all())
    assert len(ids) == 2 and ids[0] == first_id
    # and pressing it again with nothing changed adds nothing more
    _fresh(); office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    db.session.expire_all()
    assert GeneratedProjectContract.query.filter_by(project_id=project.id).count() == 2


def test_field_only_person_is_denied_pricing_and_profit_screens_before_and_after_approval(app, unsigned):
    u = unsigned
    project, field = u["project"], u["field"]
    version = u["version"]
    urls = [f"/projects/{project.id}/package-controls", f"/projects/{project.id}/contract", f"/projects/{project.id}/closeout"]
    def check():
        for url in urls:
            _fresh()
            r = field.get(url, follow_redirects=False)
            body = r.get_data(as_text=True)
            assert r.status_code in (302, 303, 403, 404), (url, r.status_code)
            if r.status_code == 200:
                assert "margin" not in body.lower()
    def sign_off_denied():
        _fresh()
        r = field.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", data={}, follow_redirects=False)
        assert r.status_code in (302, 303, 403, 404)
        from app.models.proposal import Proposal
        db.session.expire_all()
        assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0, "a field-only user must not sign off"
    check(); sign_off_denied()
    _accept_on_screens(u)
    check()


def _ready_for_contract(u):
    """Accepted proposal, real address, active synthetic wording: everything but the contract itself."""
    from datetime import date

    from app.services.jurisdiction import ensure_jurisdiction_seed
    from tests.test_contract_generation_fg024 import SYNTHETIC_WARRANTY_BODY, _object, _package

    ensure_jurisdiction_seed(commit=True)
    proposal = _accept_on_screens(u)
    _fresh(); u["office"].post(f"/projects/{u['project'].id}/location/edit", data=dict(
        street="2 Mill Road", municipality="Ottawa", province_state="Ontario", postal_zip="K1A 0B1", country="Canada",
        permit_context_class="", updated_by="Ola Office"), follow_redirects=True)
    package = _package(code="TEST-ON-ACTIVE-LINK", jurisdiction_code="CA-ON", library_state="ACTIVE",
                       counsel_approved_by="Counsel Test", effective_from=date(2026, 1, 1))
    _object(package)
    _object(package, kind="warranty", body=SYNTHETIC_WARRANTY_BODY)
    return proposal, dict(estimate_version_id=u["version"].id, proposal_id=proposal.id)


def test_interrupted_link_is_restored_by_the_next_generate_without_a_duplicate_or_crash(app, unsigned, monkeypatch):
    """Since wt3-atomic the contract and the acceptance link are saved together: an interrupted link keeps NOTHING (no
    contract with an empty link), the page still answers, and the next Generate makes it once and links it."""
    from app.models.project_contract import GeneratedProjectContract
    from app.routes import project_contract as route

    u = unsigned
    office, project = u["office"], u["project"]
    proposal, form = _ready_for_contract(u)
    count = lambda: GeneratedProjectContract.query.filter_by(project_id=project.id).count()
    real = route._link_acceptance

    def broken(*a, **k):
        raise RuntimeError("link interrupted")
    monkeypatch.setattr(route, "_link_acceptance", broken)
    _fresh()
    r = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    assert r.status_code == 200 and b"nothing was changed" in r.data
    _fresh()
    assert count() == 0
    assert ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one().contract_id is None

    monkeypatch.setattr(route, "_link_acceptance", real)
    _fresh(); r = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)
    assert r.status_code == 200
    _fresh(); r = office.post(f"/projects/{project.id}/contract/generate", data=form, follow_redirects=True)  # delayed repeat
    assert b"no second copy" in r.data
    db.session.expire_all()
    only = GeneratedProjectContract.query.filter_by(project_id=project.id).one()
    assert ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one().contract_id == only.id


def test_automatic_retry_after_acceptance_also_restores_the_link_once(app, unsigned):
    from app.models.project_contract import GeneratedProjectContract
    from app.services.proposal_acceptance import _generate_contract

    u = unsigned
    project = u["project"]
    proposal, form = _ready_for_contract(u)
    _fresh()
    acc = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    assert acc.contract_id is None
    _generate_contract(acc, actor="Ola Office")
    _generate_contract(db.session.get(ProposalAcceptance, acc.id), actor="Ola Office")  # delayed second try
    db.session.expire_all()
    only = GeneratedProjectContract.query.filter_by(project_id=project.id).one()
    acc = ProposalAcceptance.query.filter_by(proposal_id=proposal.id).one()
    assert acc.contract_id == only.id and acc.contract_block_code is None
