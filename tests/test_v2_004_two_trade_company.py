"""V2-004 acceptance on the real Office screens: ONE company with two trades enabled (electrical has a starter price list, steel does
not) uses its calculators, builds an assembly across both trades' prices, and switching the primary trade or turning a trade off and
on changes no price and no assembly; another company sees none of it. Synthetic data only; nothing is sent.

EVIDENCE of what is NOT built (pinned so a change is noticed, not endorsed): see test_profile_listed_calculators_without_a_screen."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

from app import db
from app.models.assembly import Assembly
from app.models.cost_item import CostItem
from app.services import trade_pricebooks as tpb
from app.services import trade_profiles as tp
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _client_for, _fresh, world  # noqa: F401


def _two_trades(world):
    org = world["org"]
    tp.enable_trade(org, "electrical")
    tp.enable_trade(org, "steel", on=date.today() - timedelta(days=10))
    db.session.commit()
    assert {p.key for p in tp.enabled_profiles(org)} >= {"electrical", "steel"}
    return org


def test_two_trades_one_without_starter_prices_each_keep_their_own_prices_assembly_spans_both_and_switching_changes_nothing(app, world):
    org = _two_trades(world)
    admin = _client_for(app, world["admin"])
    assert "steel" not in tpb.STARTER and "electrical" in tpb.STARTER

    _fresh()
    pressed = admin.post("/service/pricebook/starter", follow_redirects=True)
    assert b"There is no starter list for" in pressed.data and b"Steel and fabrication" in pressed.data      # told plainly, with where to go
    electrical = CostItem.query.filter_by(organization_id=org).all()
    assert len(electrical) >= len(tpb.STARTER["electrical"])
    assert not [c for c in electrical if c.code.startswith("ST-")]                                         # nothing invented for steel

    _fresh()
    made = admin.post("/cost-library/new", data={"code": "ST-BEAM-W200", "name": "W200 beam (synthetic)", "category": "Material",
                                                 "unit": "m", "unit_cost": "88.00", "default_markup_percent": "25"}, follow_redirects=True)
    assert made.status_code == 200
    beam = CostItem.query.filter_by(organization_id=org, code="ST-BEAM-W200").one()
    wire = CostItem.query.filter(CostItem.organization_id == org, CostItem.code.like("EL-%"), CostItem.unit_cost > 0).first()
    assert wire is not None
    wire_cost, beam_cost = wire.unit_cost, beam.unit_cost

    _fresh()
    admin.post("/assemblies/new", data={"code": "ASM-MIXED", "name": "Beam with panel feed (synthetic)", "category": "Mixed",
                                        "unit": "ea", "default_markup_percent": "10"})
    assembly = Assembly.query.filter_by(organization_id=org, code="ASM-MIXED").one()
    for item, qty in ((wire, "2"), (beam, "3")):
        _fresh()
        admin.post(f"/assemblies/{assembly.id}/items/add", data={"cost_item_id": item.id, "quantity": qty, "waste_percent": "0"})
    db.session.expire_all()
    expected = D(2) * wire_cost + D(3) * beam_cost
    assert Assembly.query.get(assembly.id).base_unit_cost == expected                                      # both trades' prices in one assembly

    # switching: the other trade becomes primary, then steel is turned off and on again
    before = sorted((c.code, c.unit_cost, c.is_active) for c in CostItem.query.filter_by(organization_id=org))
    tp.set_primary(org, "steel")
    db.session.commit()
    tp.disable_trade(org, "steel", on=date.today() - timedelta(days=1))
    db.session.commit()
    assert "steel" not in {p.key for p in tp.enabled_profiles(org)}
    tp.enable_trade(org, "steel")
    tp.set_primary(org, "electrical")
    db.session.commit()
    db.session.expire_all()
    assert sorted((c.code, c.unit_cost, c.is_active) for c in CostItem.query.filter_by(organization_id=org)) == before
    assert Assembly.query.get(assembly.id).base_unit_cost == expected
    _fresh()
    page = admin.get(f"/assemblies/{assembly.id}")
    assert page.status_code == 200 and b"W200 beam" in page.data

    # the existing calculators open for this company whichever trade is primary
    for url in ("/calculators/concrete", "/calculators/stairs", "/calculators/roofing", "/calculators/footing"):
        _fresh()
        assert admin.get(url).status_code == 200, url

    # another company sees none of it
    from tests.auth_fixtures import login_office_user
    other = app.test_client()
    _fresh()
    login_office_user(other)
    assert b"ASM-MIXED" not in other.get("/assemblies/").data and b"ST-BEAM-W200" not in other.get("/cost-library/").data
    assert other.get(f"/assemblies/{assembly.id}").status_code == 404
    assert CostItem.query.filter_by(code="ST-BEAM-W200").count() == 1


def test_profile_listed_calculators_without_a_screen(app, world):
    """EVIDENCE, not an endorsement. Each enabled trade's profile names calculators; this records which of them have a route in
    /calculators today. The names that have none are missing functionality, not missing test evidence."""
    org = _two_trades(world)
    listed = set(tp.configuration(org)["calculators"])
    served = {rule.rule for rule in app.url_map.iter_rules() if rule.rule.startswith("/calculators/")}
    slugs = {r.rsplit("/", 1)[-1].replace("-", "_") for r in served}
    without_screen = sorted(name for name in listed if name not in slugs)
    assert {"wire_size", "voltage_drop", "steel_weight"} <= set(without_screen)
    assert set(without_screen) <= {"wire_size", "voltage_drop", "steel_weight", "pipe_sizing", "duct_sizing"}
