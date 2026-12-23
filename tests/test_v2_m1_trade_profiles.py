"""V2 M1 / P1: Trade Profiles (register V2-003, V2-004). Configuration as data; union of trades; one primary."""
from datetime import date, timedelta

import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from app.models.organization import Organization
from app.services import trade_profiles as tp
from app.services.organizations import ensure_default_organization


def _org(org_id):
    org = db.session.get(Organization, org_id)
    if org is None:
        org = Organization(id=org_id, legal_name=org_id + " Ltd", display_name=org_id)
        db.session.add(org)
        db.session.commit()
    return org


@pytest.fixture
def two_orgs(app):
    ensure_default_organization()
    _org("ORG-V2A")
    tp.seed_starter_profiles()
    db.session.commit()
    return "ORG-001", "ORG-V2A"


def test_seed_is_idempotent_and_never_edits_an_adapted_profile(app):
    tp.seed_starter_profiles()
    row = tp.TradeProfile.query.filter_by(key="electrical").one()
    row.name = "Electrical (owner edit)"
    db.session.commit()
    tp.seed_starter_profiles()
    assert tp.TradeProfile.query.count() == len(tp.STARTER_PROFILES)
    assert tp.TradeProfile.query.filter_by(key="electrical").one().name == "Electrical (owner edit)"


def test_framing_roofing_hvac_painting_exist_as_configuration_only(app):
    tp.seed_starter_profiles()
    keys = {p.key for p in tp.TradeProfile.query.all()}
    assert {"framing", "roofing", "hvac", "painting", "electrical", "plumbing", "steel", "general_contractor"} <= keys


def test_first_trade_is_primary_and_two_trades_union_without_duplicates(two_orgs):
    _, org = two_orgs
    tp.enable_trade(org, "electrical")
    tp.enable_trade(org, "plumbing")
    db.session.commit()
    assert tp.primary_profile(org).key == "electrical"
    assert [p.key for p in tp.enabled_profiles(org)] == ["electrical", "plumbing"]
    cfg = tp.configuration(org)
    assert cfg["templates"] == ["service_quote"]  # shared by both, listed once
    assert cfg["calculators"] == ["wire_size", "voltage_drop", "pipe_sizing"]
    assert cfg["catalogues"] == ["electrical", "plumbing"]


def test_enabling_is_idempotent_and_one_primary_only(two_orgs):
    _, org = two_orgs
    tp.enable_trade(org, "electrical")
    tp.enable_trade(org, "electrical")
    tp.enable_trade(org, "plumbing", primary=True)
    db.session.commit()
    rows = tp.OrganizationTradeProfile.query.filter_by(organization_id=org).all()
    assert len(rows) == 2 and sum(r.is_primary for r in rows) == 1
    assert tp.primary_profile(org).key == "plumbing"


def test_disabling_moves_primary_and_keeps_history(two_orgs):
    _, org = two_orgs
    today = date.today()
    tp.enable_trade(org, "electrical", on=today - timedelta(days=30))
    tp.enable_trade(org, "plumbing", on=today - timedelta(days=30))
    tp.disable_trade(org, "electrical", on=today)
    db.session.commit()
    assert tp.primary_profile(org).key == "plumbing"
    assert [p.key for p in tp.enabled_profiles(org)] == ["plumbing"]
    # history is retained and readable as of an earlier date
    assert {p.key for p in tp.enabled_profiles(org, today - timedelta(days=10))} == {"electrical", "plumbing"}
    assert tp.OrganizationTradeProfile.query.filter_by(organization_id=org).count() == 2


def test_unknown_or_not_enabled_trade_is_refused(two_orgs):
    _, org = two_orgs
    with pytest.raises(tp.TradeProfileError) as e:
        tp.enable_trade(org, "basket_weaving")
    assert e.value.code == "UNKNOWN_TRADE"
    with pytest.raises(tp.TradeProfileError) as e:
        tp.set_primary(org, "plumbing")
    assert e.value.code == "NOT_ENABLED"


def test_trades_are_per_company_and_a_company_with_none_sees_everything(two_orgs):
    brayman, other = two_orgs
    tp.enable_trade(other, "electrical")
    db.session.commit()
    assert tp.enabled_profiles(brayman) == []
    assert tp.is_visible(brayman, "calculators", "concrete_slab") is True  # nothing existing disappears
    assert tp.is_visible(other, "calculators", "wire_size") is True
    assert tp.is_visible(other, "calculators", "concrete_slab") is False
    assert tp.enabled_profiles(other)[0].key == "electrical"


def test_enabling_a_trade_never_grants_authorization(two_orgs):
    # The module has no permission, role or membership surface at all (V2 P1: a trade never elevates access).
    import inspect

    src = inspect.getsource(tp)
    for word in ("Membership", "grant", "role", "permission"):
        assert word.lower() not in src.lower().replace("authorization", "")
