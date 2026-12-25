"""V2 M1: signing consent wording is owned by a company (pre-M3 reconciliation 2)."""
import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from app.models.organization import Organization
from app.models.signing import AUTHORITY_PRODUCTION, AUTHORITY_SYNTHETIC_UAT, SigningConsentVersion
from app.services import signing as S
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization


def _second_org():
    org = Organization(id="ORG-V2B", legal_name="Other Co", display_name="Other Co")
    db.session.add(org)
    db.session.commit()
    return org


def test_brayman_consent_texts_are_created_owned_by_brayman(app):
    ensure_default_organization()
    for make in (S.ensure_brayman_v1_consent_version, S.ensure_brayman_change_order_consent_version):
        assert make().organization_id == DEFAULT_ORGANIZATION_ID
    assert S.ensure_synthetic_consent_version().organization_id is None  # platform-owned training text
    db.session.commit()


def test_another_company_cannot_sign_under_brayman_wording(app):
    ensure_default_organization()
    _second_org()
    version = S.ensure_brayman_change_order_consent_version()
    db.session.commit()
    assert S.consent_usable_by(version, DEFAULT_ORGANIZATION_ID) is True
    assert S.consent_usable_by(version, "ORG-V2B") is False
    with pytest.raises(S.SigningServiceError) as e:
        S._pin_consent(version.id, AUTHORITY_PRODUCTION, "ORG-V2B")
    assert e.value.code == S.BLOCK_CONSENT_NOT_OWNED
    assert S._pin_consent(version.id, AUTHORITY_PRODUCTION, DEFAULT_ORGANIZATION_ID).id == version.id


def test_a_company_may_use_its_own_consent_and_the_synthetic_training_text(app):
    ensure_default_organization()
    _second_org()
    own = SigningConsentVersion(organization_id="ORG-V2B", version_code="CONSENT-OTHER-V1-001",
                                authority_class=AUTHORITY_PRODUCTION, body_text="x", created_by_identifier="t")
    db.session.add(own)
    synthetic = S.ensure_synthetic_consent_version()
    db.session.commit()
    assert S.consent_usable_by(own, "ORG-V2B") and not S.consent_usable_by(own, DEFAULT_ORGANIZATION_ID)
    assert S.consent_usable_by(synthetic, "ORG-V2B") and S.consent_usable_by(synthetic, DEFAULT_ORGANIZATION_ID)
    assert synthetic.authority_class == AUTHORITY_SYNTHETIC_UAT


def test_a_legacy_unowned_production_text_is_brayman_only(app):
    ensure_default_organization()
    _second_org()
    legacy = SigningConsentVersion(organization_id=None, version_code="CONSENT-LEGACY-001",
                                   authority_class=AUTHORITY_PRODUCTION, body_text="x", created_by_identifier="t")
    db.session.add(legacy)
    db.session.commit()
    assert S.consent_usable_by(legacy, DEFAULT_ORGANIZATION_ID) is True
    assert S.consent_usable_by(legacy, "ORG-V2B") is False


def test_the_same_version_code_may_exist_for_two_companies_but_not_twice_for_one(app):
    ensure_default_organization()
    _second_org()
    def row(org):
        return SigningConsentVersion(organization_id=org, version_code="CONSENT-SHARED-NAME-001",
                                     authority_class=AUTHORITY_PRODUCTION, body_text="x", created_by_identifier="t")
    db.session.add_all([row(DEFAULT_ORGANIZATION_ID), row("ORG-V2B")])
    db.session.commit()
    db.session.add(row("ORG-V2B"))
    with pytest.raises(Exception):
        db.session.commit()
    db.session.rollback()


def test_subcontract_checks_consent_before_rendering_or_freezing(app, monkeypatch):
    from types import SimpleNamespace
    from app.services import subcontract_signing as sub
    from app.models.signing import SigningRequest

    ensure_default_organization()
    other = _second_org()
    commitment = SimpleNamespace(
        organization_id=other.id, status=sub.COMMITMENT_APPROVED, signing_document_id=None,
        project=SimpleNamespace(client_id=1, organization_id=other.id),
    )
    monkeypatch.setattr(sub, "subcontract_pdf", lambda *_: pytest.fail("rendered before consent check"))
    with pytest.raises(sub.SubcontractSigningError, match="own approved signing consent"):
        sub.open_subcontract_signing(commitment, user=SimpleNamespace(id=1))
    assert commitment.signing_document_id is None
    assert SigningRequest.query.filter_by(organization_id=other.id).count() == 0
