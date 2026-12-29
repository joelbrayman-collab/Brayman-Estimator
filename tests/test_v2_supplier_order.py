"""Supplier quote entry -> cost approval -> order placement on the real forms (synthetic, capture only). A supplier's typed price is
read exactly one way; a refused quote returns nothing and can be corrected and re-sent; a quote or an order cannot be made twice;
another supplier or company cannot touch it; the Field worker never sees a price."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest
from werkzeug.datastructures import MultiDict

from app.models import FieldMaterialRequest
from app.models.canonical_material import CanonicalMaterial
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestShare
from app.services.deck_takeoff import storage
from app.services.local_time import local_today
from tests.test_magnificent_seven import ORG, SIGN, Person, _fresh, allow_early_order, env  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _sent(app, facts, qty="30"):
    material = CanonicalMaterial.query.filter_by(status="ACTIVE", canonical_uom="EA").order_by(CanonicalMaterial.id).first()
    kevin = Person(app, "kevin")
    kevin.post(f"/field/projects/{facts['project'].id}/materials", data={
        "canonical_material_id": str(material.id), "quantity": qty, "unit": "EA", "client_request_uuid": str(uuid.uuid4())})
    row = FieldMaterialRequest.query.one()
    ben = Person(app, "ben")
    ben.post(f"/operations/material-requests/{row.id}", data={"action": "approve", "approved_quantity": qty, "approved_unit": "EA"})
    ben.post(f"/operations/material-requests/{row.id}", data={"action": "send", "account_id": str(facts["account"].id)})
    return kevin, ben, _fresh(FieldMaterialRequest, row.id).share


def _quote(unit_cost="4.00", discount="0", **extra):
    return {"sku_01": "S-1", "unit_cost_01": unit_cost, "discount_01": discount, "bmr_contact": "Darcy",
            "response_date": local_today().isoformat(), "valid_until": (local_today() + timedelta(days=30)).isoformat(),
            "minutes_reported": "5", **extra}


def _q_url(facts, share):
    return f"/supplier/{facts['account'].supplier_id}/requests/{share.id}/quote"


def _approve_costs(ben, project, share):
    ben.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/record", data={})
    follow = next(r for r in storage.list_responses(ORG, project.id) if r.get("records_response") == share.response_ref)
    for result in follow["results"]:
        if result.get("recorded"):
            ben.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/approve",
                     data={"canonical_material_id": result["canonical_material_id"], "status": "APPROVED"})


def _order_data(**extra):
    return {**SIGN, "delivery_date": (local_today() + timedelta(days=2)).isoformat(), "site_contact": "Kevin", **extra}


def test_a_supplier_price_is_read_one_way_a_refused_quote_returns_nothing_and_the_corrected_quote_works_once(env):
    app, facts = env
    kevin, ben, share = _sent(app, facts)
    darcy = Person(app, "darcy")
    darcy.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    for bad in ("1,5", "1e1", "12.34567", "٣", "1_0", "-4", "ten", "100000000", "NaN"):
        darcy.flash_after(_q_url(facts, share), _quote(unit_cost=bad))
        assert _fresh(SupplierRequestShare, share.id).status in ("SENT", "OPENED"), bad
    for bad in ("101", "-1", "1,5", "1e1", "12.345"):
        darcy.flash_after(_q_url(facts, share), _quote(discount=bad))
        assert _fresh(SupplierRequestShare, share.id).status in ("SENT", "OPENED"), bad
    for bad in ("1e1", "-5", "9" * 30, "1_0", "٣", "1441"):
        darcy.flash_after(_q_url(facts, share), _quote(minutes_reported=bad))
        assert _fresh(SupplierRequestShare, share.id).status in ("SENT", "OPENED"), bad
    darcy.flash_after(_q_url(facts, share), _quote(unit_cost="4,000.50", discount="12.5"))                 # valid thousands comma and decimals
    share = _fresh(SupplierRequestShare, share.id)
    assert share.status == "RETURNED"
    ref = share.response_ref
    out = darcy.flash_after(_q_url(facts, share), _quote(unit_cost="1.00"))                                   # a second quote
    assert "already returned" in out and _fresh(SupplierRequestShare, share.id).response_ref == ref
    assert len([r for r in storage.list_responses(ORG, facts["project"].id) if r.get("records_response") == ref or r.get("response_id") == ref]) >= 1


def test_the_priced_quote_orders_the_corrected_quantity_once_and_a_double_order_is_refused(env):
    app, facts = env
    kevin, ben, share = _sent(app, facts, qty="30")
    project = facts["project"]
    darcy = Person(app, "darcy")
    darcy.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    darcy.post(_q_url(facts, share), data=_quote(unit_cost="4.255", discount="10"))                          # 4.255 less 10% = 3.8295 -> 3.83
    share = _fresh(SupplierRequestShare, share.id)
    out = ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())
    first = SupplierPurchaseOrder.query.filter_by(share_id=share.id).count()
    assert first == 0                                                                                          # cost not approved yet: no order
    _approve_costs(ben, project, share)
    allow_early_order(share)
    for bad in ({"schedule_item_id": "9" * 30}, {"schedule_item_id": "abc"}, {"guided_stage_id": "9" * 30}, {"guided_stage_id": "x"},
                {"delivery_date": "2026-13-45"}, {"delivery_date": "9999-99-99"}):
        ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data(**bad))
        assert SupplierPurchaseOrder.query.filter_by(share_id=share.id).count() == 0, bad
    ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())
    po = SupplierPurchaseOrder.query.filter_by(share_id=share.id).one()
    assert [D(str(l["quantity"])) for l in po.lines_json] == [D("30")]
    assert po.total == D(str(po.lines_json[0]["line_value"])) and po.total == (D("3.83") * 30).quantize(D("0.01"))
    again = ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())     # double press
    assert "already placed" in again and SupplierPurchaseOrder.query.filter_by(share_id=share.id).count() == 1
    # Field privacy
    for url in ("/field/requests", f"/field/projects/{project.id}/deliveries", f"/field/projects/{project.id}/deliveries/{po.id}"):
        page = kevin.get(url)
        assert "$" not in page and "3.83" not in page and "4.25" not in page, url


def test_another_supplier_and_another_company_cannot_quote_approve_or_order(env):
    app, facts = env
    kevin, ben, share = _sent(app, facts)
    other = Person(app, "other")
    project = facts["project"]
    other.http.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    for url, data in ((_q_url(facts, share), _quote()),
                      (f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())):
        r = other.http.post(url, data=data)
        assert r.status_code in (302, 403, 404), url
    assert _fresh(SupplierRequestShare, share.id).status in ("SENT", "OPENED")
    assert SupplierPurchaseOrder.query.filter_by(share_id=share.id).count() == 0
    for bad_id in ("9" * 30, "0"):
        r = ben.http.post(f"/projects/{project.id}/supplier-requests/{bad_id}/order", data=_order_data())
        assert r.status_code in (404, 405)


def test_cost_approval_form_refuses_bad_ids_and_a_second_press_adds_no_row(env):
    from app.models.contractor_cost_approval import ContractorCostApproval  # noqa

    app, facts = env
    kevin, ben, share = _sent(app, facts)
    project = facts["project"]
    darcy = Person(app, "darcy")
    darcy.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    darcy.post(_q_url(facts, share), data=_quote())
    share = _fresh(SupplierRequestShare, share.id)
    ben.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/record", data={})
    follow = next(r for r in storage.list_responses(ORG, project.id) if r.get("records_response") == share.response_ref)
    material_id = next(r["canonical_material_id"] for r in follow["results"] if r.get("recorded"))
    url = f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/approve"
    for bad in ("9" * 40, "abc", "-1", "٣", "", "1e1"):
        ben.http.post(url, data={"canonical_material_id": bad, "status": "APPROVED"})
        assert ContractorCostApproval.query.count() == 0, bad
    ben.http.post(url, data=MultiDict([("canonical_material_id", str(material_id)), ("canonical_material_id", "1"), ("status", "APPROVED")]))
    assert ContractorCostApproval.query.count() == 0
    ben.http.post(url, data={"canonical_material_id": str(material_id), "status": "APPROVED"})
    ben.http.post(url, data={"canonical_material_id": str(material_id), "status": "APPROVED"})        # double press
    assert ContractorCostApproval.query.count() == 1
    ben.http.post(url, data={"canonical_material_id": str(material_id), "status": "REJECTED"})        # a real change is history
    assert ContractorCostApproval.query.count() == 2


def _concrete(ben, facts, **extra):
    data = {"volume_m3": "12.5", "strength_mpa": "32", "exposure_class": "C-2", "placement": "Pump", "delivery_date": (local_today() + timedelta(days=10)).isoformat(),
            "contractor_supplier_account_id": str(facts["account"].id), **extra}
    return ben.flash_after(f"/projects/{facts['project'].id}/concrete-requests", data)


def test_concrete_request_and_quote_read_numbers_one_way_with_no_partial_writes_then_the_corrected_quote_works_once(env):
    from app.models.supplier_portal import ConcreteRequest

    app, facts = env
    ben, darcy, project = Person(app, "ben"), Person(app, "darcy"), facts["project"]
    for bad in ({"volume_m3": "1,5"}, {"volume_m3": "1e1"}, {"volume_m3": "0"}, {"volume_m3": "٣"}, {"volume_m3": "9" * 20},
                {"volume_m3": "12.5555"}, {"strength_mpa": "1_0"}, {"strength_mpa": "٣٢"}, {"strength_mpa": "9" * 30}, {"slump_mm": "1_0"},
                {"slump_mm": "-5"}):
        _concrete(ben, facts, **bad)
        assert ConcreteRequest.query.count() == 0, bad
    for bad in ("9" * 40, "abc", "-1", "0", "٣"):
        _concrete(ben, facts, contractor_supplier_account_id=bad)
        assert SupplierRequestShare.query.filter_by(request_kind="CONCRETE").count() == 0, bad
        assert ConcreteRequest.query.count() == 0, bad           # an unusable supplier saves nothing
    _concrete(ben, facts, volume_m3="1,012.5")
    concrete = ConcreteRequest.query.one()
    assert concrete.volume_m3 == D("1012.50")
    share = SupplierRequestShare.query.filter_by(request_kind="CONCRETE").one()
    again = ben.flash_after(f"/projects/{project.id}/concrete-requests/{concrete.id}/send", {"contractor_supplier_account_id": str(facts["account"].id)})
    assert "already with" in again and SupplierRequestShare.query.filter_by(request_kind="CONCRETE").count() == 1
    darcy.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    good = {"price_per_m3": "185.50", "pump_charge": "450", "valid_until": (local_today() + timedelta(days=14)).isoformat(),
            "quote_number": "Q-1", "minutes_reported": "5"}
    for field, bad in (("price_per_m3", "1,5"), ("price_per_m3", "1e2"), ("price_per_m3", "-3"), ("price_per_m3", "0"), ("price_per_m3", "185.555"),
                       ("price_per_m3", "9" * 20), ("pump_charge", "1,5"), ("pump_charge", "-1"), ("pump_charge", "٣"), ("short_load_charge", "1e1"),
                       ("other_charge", "NaN"), ("valid_until", "2026-13-40"), ("minutes_reported", "1_0")):
        darcy.flash_after(_q_url(facts, share), {**good, field: bad})
        assert _fresh(SupplierRequestShare, share.id).status in ("SENT", "OPENED"), (field, bad)
        assert _fresh(SupplierRequestShare, share.id).quote_json in (None, {}), (field, bad)
    darcy.flash_after(_q_url(facts, share), {**good, "price_per_m3": "1,185.50", "pump_charge": "1,450.00"})
    share = _fresh(SupplierRequestShare, share.id)
    assert share.status == "RETURNED" and D(share.quote_json["total_before_tax"]) == (D("1185.50") * D("1012.50") + D("1450")).quantize(D("0.01"))
    assert "already returned" in darcy.flash_after(_q_url(facts, share), {**good, "price_per_m3": "1.00"})
    assert D(_fresh(SupplierRequestShare, share.id).quote_json["price_per_m3"]) == D("1185.50")
    url = f"/projects/{project.id}/supplier-requests/{share.id}/approve-quote"
    ben.flash_after(url, {})
    assert "already approved" in ben.flash_after(url, {})
    allow_early_order(share, exposure="10000000")
    ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())
    ben.flash_after(f"/projects/{project.id}/supplier-requests/{share.id}/order", _order_data())
    po = SupplierPurchaseOrder.query.filter_by(share_id=share.id).one()
    assert po.total == D(share.quote_json["total_before_tax"])
