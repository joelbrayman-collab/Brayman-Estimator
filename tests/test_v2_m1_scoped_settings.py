"""V2 M1: scoped settings (platform default, company override, company+trade override)."""
import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from app.models.organization import Organization
from app.services import scoped_settings as ss


@pytest.fixture
def orgs(app):
    for oid in ("ORG-S1", "ORG-S2"):
        if db.session.get(Organization, oid) is None:
            db.session.add(Organization(id=oid, legal_name=oid, display_name=oid))
    db.session.commit()
    return "ORG-S1", "ORG-S2"


def test_most_specific_scope_wins_and_clearing_falls_back(orgs):
    a, _ = orgs
    ss.set_setting("labour.rate", 65, scope_type="PLATFORM")
    assert ss.get_setting("labour.rate", a) == 65 and ss.effective_source("labour.rate", a) == "PLATFORM"
    ss.set_setting("labour.rate", 75, scope_type="COMPANY", organization_id=a)
    assert ss.get_setting("labour.rate", a) == 75 and ss.effective_source("labour.rate", a) == "COMPANY"
    ss.set_setting("labour.rate", 90, scope_type="COMPANY_TRADE", organization_id=a, trade_key="electrical")
    assert ss.get_setting("labour.rate", a, "electrical") == 90
    assert ss.get_setting("labour.rate", a, "plumbing") == 75  # no plumbing override: company value
    assert ss.clear_setting("labour.rate", scope_type="COMPANY_TRADE", organization_id=a, trade_key="electrical")
    assert ss.get_setting("labour.rate", a, "electrical") == 75
    assert ss.clear_setting("labour.rate", scope_type="COMPANY", organization_id=a)
    assert ss.get_setting("labour.rate", a) == 65
    assert ss.clear_setting("labour.rate", scope_type="COMPANY", organization_id=a) is False


def test_one_companys_override_never_reaches_another_company_or_the_platform(orgs):
    a, b = orgs
    ss.set_setting("hst.percent", 13, scope_type="PLATFORM")
    ss.set_setting("hst.percent", 15, scope_type="COMPANY", organization_id=a)
    assert ss.get_setting("hst.percent", a) == 15
    assert ss.get_setting("hst.percent", b) == 13
    assert ss.get_setting("hst.percent") == 13


def test_default_when_nothing_is_set_and_structured_values_round_trip(orgs):
    a, _ = orgs
    assert ss.get_setting("missing", a, default="x") == "x" and ss.effective_source("missing", a) is None
    ss.set_setting("pricing.tiers", {"a": [1, 2], "b": None, "c": True}, scope_type="COMPANY", organization_id=a)
    assert ss.get_setting("pricing.tiers", a) == {"a": [1, 2], "b": None, "c": True}
    ss.set_setting("pricing.tiers", [], scope_type="COMPANY", organization_id=a)  # update in place, no duplicate
    from app.models.company_admin import ScopedSetting
    assert ScopedSetting.query.filter_by(setting_key="pricing.tiers").count() == 1
    assert ss.get_setting("pricing.tiers", a) == []


def test_bad_input_is_refused(orgs):
    a, _ = orgs
    for kwargs, code in (
        (dict(scope_type="COMPANY"), "COMPANY_REQUIRED"),
        (dict(scope_type="COMPANY_TRADE", organization_id=a), "TRADE_REQUIRED"),
        (dict(scope_type="GLOBAL", organization_id=a), "UNKNOWN_SCOPE"),
    ):
        with pytest.raises(ss.ScopedSettingError) as e:
            ss.set_setting("k", 1, **kwargs)
        assert e.value.code == code
    with pytest.raises(ss.ScopedSettingError) as e:
        ss.set_setting("  ", 1, scope_type="PLATFORM")
    assert e.value.code == "KEY_REQUIRED"


def test_confidential_settings_never_inherit_from_the_platform_or_another_company(orgs):
    a, b = orgs
    for key in ("finance.bank_name", "email.recipients.estimate_approval", "confidential.notes", "tax.registration_number"):
        assert ss.is_confidential(key)
        with pytest.raises(ss.ScopedSettingError) as e:
            ss.set_setting(key, "x", scope_type="PLATFORM")
        assert e.value.code == "CONFIDENTIAL_NOT_PLATFORM"
    ss.set_setting("email.recipients.estimate_approval", ["ben@a.example"], scope_type="COMPANY", organization_id=a)
    assert ss.get_setting("email.recipients.estimate_approval", a) == ["ben@a.example"]
    assert ss.get_setting("email.recipients.estimate_approval", b) is None  # company B never sees A's recipients
    assert ss.get_setting("email.recipients.estimate_approval", b, default=[]) == []
    assert ss.get_setting("email.recipients.estimate_approval") is None
    assert ss.effective_source("email.recipients.estimate_approval", b) is None
    # a stray platform row (e.g. written by some other path) is still ignored for a confidential key
    from app.models.company_admin import ScopedSetting
    db.session.add(ScopedSetting(setting_key="finance.bank_name", scope_type="PLATFORM", scope_ref="-", value_json='"LEAK"'))
    db.session.commit()
    assert ss.get_setting("finance.bank_name", a) is None and ss.effective_source("finance.bank_name", a) is None


def test_company_trade_override_of_a_confidential_setting_stays_inside_that_company(orgs):
    a, b = orgs
    ss.set_setting("finance.payment_terms", "net 30", scope_type="COMPANY", organization_id=a)
    ss.set_setting("finance.payment_terms", "net 10", scope_type="COMPANY_TRADE", organization_id=a, trade_key="electrical")
    assert ss.get_setting("finance.payment_terms", a, "electrical") == "net 10"
    assert ss.get_setting("finance.payment_terms", a, "plumbing") == "net 30"
    assert ss.get_setting("finance.payment_terms", b, "electrical") is None


def test_credentials_and_secrets_are_refused_for_every_scope(orgs):
    a, _ = orgs
    for key in ("credentials.smtp_password", "secret.api", "api_key.stripe", "token.qbo", "password.reset"):
        for kwargs in (dict(scope_type="PLATFORM"), dict(scope_type="COMPANY", organization_id=a)):
            with pytest.raises(ss.ScopedSettingError) as e:
                ss.set_setting(key, "hunter2", **kwargs)
            assert e.value.code == "SECRET_NOT_STORED_HERE"
    assert ss.get_setting("labour.rate", a) is None  # safe keys are unaffected
    ss.set_setting("labour.rate", 70, scope_type="PLATFORM")
    assert ss.get_setting("labour.rate", a) == 70
