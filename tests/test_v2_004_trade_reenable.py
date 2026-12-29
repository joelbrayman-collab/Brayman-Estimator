"""V2-004: turning a trade off and on again, including on the same day, never breaks the company's trade set. Synthetic only."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

from app import db
from app.models.cost_item import CostItem
from app.models.trade_profile import OrganizationTradeProfile
from app.services import trade_pricebooks as tpb
from app.services import trade_profiles as tp
from tests.test_v2_m1_trade_profiles import app, two_orgs  # noqa: F401

TODAY = date.today()


def _rows(org, key):
    profile = tp.TradeProfile.query.filter_by(key=key).one()
    return OrganizationTradeProfile.query.filter_by(organization_id=org, trade_profile_id=profile.id).all()


def _keys(org, on=None):
    return [p.key for p in tp.enabled_profiles(org, on)]


def test_a_trade_turned_off_and_on_the_same_day_comes_back_once_however_often_it_is_repeated(two_orgs):
    org, other = two_orgs
    tp.enable_trade(org, "electrical"); tp.enable_trade(org, "steel"); tp.enable_trade(other, "steel")
    db.session.commit()
    tpb.install_for_company(org)
    db.session.commit()
    prices = sorted((c.code, c.unit_cost, c.default_markup_percent, c.is_active) for c in CostItem.query.filter_by(organization_id=org))
    assert prices
    for _ in range(3):
        tp.disable_trade(org, "steel"); db.session.commit()
        assert "steel" not in _keys(org)
        tp.enable_trade(org, "steel"); db.session.commit()
        tp.enable_trade(org, "steel"); db.session.commit()                                   # pressed twice: nothing more
    assert _keys(org).count("steel") == 1 and set(_keys(org)) == {"electrical", "steel"}
    assert len(_rows(org, "steel")) == 1 and _rows(org, "steel")[0].active_to is None        # one row, open: no duplicate active rows
    assert sum(1 for r in OrganizationTradeProfile.query.filter_by(organization_id=org) if r.is_primary) == 1
    assert sorted((c.code, c.unit_cost, c.default_markup_percent, c.is_active) for c in CostItem.query.filter_by(organization_id=org)) == prices
    assert _keys(other) == ["steel"] and len(_rows(other, "steel")) == 1                      # the other company is untouched


def test_the_primary_trade_survives_an_off_and_on_the_same_day_and_a_new_primary_is_still_one_only(two_orgs):
    org, _other = two_orgs
    tp.enable_trade(org, "electrical"); tp.enable_trade(org, "steel", primary=True)
    db.session.commit()
    assert tp.primary_profile(org).key == "steel"
    tp.disable_trade(org, "steel"); db.session.commit()
    assert tp.primary_profile(org).key == "electrical"                                        # the primary moved on
    tp.enable_trade(org, "steel"); db.session.commit()
    assert set(_keys(org)) == {"electrical", "steel"} and tp.primary_profile(org).key == "electrical"
    tp.set_primary(org, "steel"); db.session.commit()
    assert tp.primary_profile(org).key == "steel"
    assert sum(1 for r in OrganizationTradeProfile.query.filter_by(organization_id=org) if r.is_primary) == 1


def test_earlier_history_and_inactive_periods_are_kept_when_a_trade_comes_back(two_orgs):
    org, _other = two_orgs
    tp.enable_trade(org, "electrical", on=TODAY - timedelta(days=30))
    tp.enable_trade(org, "steel", on=TODAY - timedelta(days=20))
    db.session.commit()
    tp.disable_trade(org, "steel", on=TODAY - timedelta(days=5))                              # off from 5 days ago
    db.session.commit()
    tp.enable_trade(org, "steel"); db.session.commit()                                        # back today
    rows = sorted(_rows(org, "steel"), key=lambda r: r.active_from)
    assert len(rows) == 2 and rows[0].active_to == TODAY - timedelta(days=6) and rows[1].active_from == TODAY and rows[1].active_to is None
    assert "steel" in _keys(org, TODAY - timedelta(days=10))                                  # history before the gap
    assert "steel" not in _keys(org, TODAY - timedelta(days=3))                               # the inactive period stays inactive
    assert "steel" in _keys(org)                                                              # and it is on again now
    assert _keys(org, TODAY - timedelta(days=3)).count("electrical") == 1


def test_enabling_on_a_past_start_day_after_a_same_day_off_never_clashes(two_orgs):
    org, _other = two_orgs
    day = TODAY - timedelta(days=2)
    tp.enable_trade(org, "steel", on=day); db.session.commit()
    tp.disable_trade(org, "steel", on=day); db.session.commit()                               # off on its first day: an empty period
    assert "steel" not in _keys(org, day)
    tp.enable_trade(org, "steel", on=day); db.session.commit()
    assert "steel" in _keys(org, day) and len(_rows(org, "steel")) == 1
