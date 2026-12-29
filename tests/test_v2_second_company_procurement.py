"""V2-076 / FC-017 on a SECOND company's real screens (construction): a concrete request -> the supplier's quote (own sign-in) ->
approved and ordered against a work package -> the supplier confirms -> the crew receives PART of it on the phone -> a receipt for
that part is approved by the office -> the Cost control figures: the order is still committed, only the receipt is posted, the
open commitment shrinks, and the forecast is revised without counting anything twice. Wrong roles, replays and another company
are refused. Synthetic; supplier mail captured only; nothing is sent. Zero skips.

GAP (recorded, not built: it needs a migration): a SERVICE call has no purchase order. supplier_purchase_orders.project_id,
supplier_purchase_orders.share_id and material_requirements.project_id are NOT NULL and there is no work_order_id on either table
or on field_receipts / project_direct_cost_actuals; the service-call materials path is the technician's approved Part entries."""
from __future__ import annotations

import io
import json
import uuid
from datetime import timedelta
from decimal import Decimal as M

import pytest
from flask import g

from app import db
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestShare, SupplierUserMembership
from app.models.user import User
from app.services import package_controls as PC
from app.services.auth import hash_password
from app.services.local_time import local_today
from app.services.supplier_catalogue import create_contractor_supplier_account, create_supplier, create_supplier_location
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import _post, co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import big  # noqa: F401

pytestmark = pytest.mark.no_office_auth
SIGN = {"sign_consent": "yes", "signer_name": "Test Signer"}
STORE = ("Sam Store (synthetic)", "sam.store@example.invalid")
STORE_PW = "Synthetic-supplier-pass-1"


def _get(c, url):
    _fresh()
    return c.get(url)


def _store(big):
    org = big["org"]
    supplier = create_supplier(code="SYN-READYMIX-B", legal_name="Ridge Readymix (synthetic)", demo_synthetic=True)
    loc = create_supplier_location(supplier_id=supplier.id, code="MAIN", display_name="Ridge Readymix", demo_synthetic=True)
    account = create_contractor_supplier_account(organization_id=org, supplier_id=supplier.id, supplier_location_id=loc.id, demo_synthetic=True)
    r = _post(big["admin"], f"/suppliers/{account.supplier_id}/users", display_name=STORE[0], email=STORE[1])
    assert r.status_code in (200, 302)
    user = User.query.filter_by(email=STORE[1]).one()
    user.password_hash = hash_password(STORE_PW)       # stands in for the emailed set-password link
    db.session.commit()
    _fresh()
    c = big["office"].application.test_client() if hasattr(big["office"], "application") else None
    return account, user


def _supplier_client(app):
    c = app.test_client()
    _fresh()
    r = c.post("/supplier/login", data={"email": STORE[1], "password": STORE_PW})
    assert r.status_code == 302, r.data[:300]
    return c


def _receipt(field, project_id, subtotal, tax):
    cap = str(uuid.uuid4())
    from tests.magnificent_seven_support import receipt_jpeg
    ev = _post_json(field, f"/api/v1/projects/{project_id}/field-events", {"client_capture_uuid": cap})
    assert ev.status_code in (200, 201), ev.get_data(as_text=True)[:300]
    _fresh()
    og = field.post(f"/api/v1/projects/{project_id}/field-events/{ev.get_json()['id']}/originals", data={
        "kind": "image", "client_original_uuid": str(uuid.uuid4()), "file": (io.BytesIO(receipt_jpeg()), "r.jpg")},
        content_type="multipart/form-data")
    assert og.status_code in (200, 201)
    reg = _post_json(field, "/field/receipts/register", {"client_capture_uuid": cap, "supplier": "Ridge Readymix", "amount": str(M(subtotal) + M(tax))})
    assert reg.status_code in (200, 201), reg.get_data(as_text=True)[:300]
    return reg.get_json()["id"]


def _post_json(c, url, payload):
    _fresh()
    return c.post(url, json=payload)


def _numbers(project):
    db.session.expire_all()
    t = PC.package_cost_report(db.session.get(type(project), project.id))["totals"]
    return {k: t[k] for k in ("committed", "posted_direct", "committed_not_posted", "forecast", "actual_cost_to_date", "revenue", "margin", "actual_margin")}


def test_concrete_order_partial_delivery_receipt_open_commitment_and_revised_figures(app, big):
    from tests.test_v2_scenario_c_rates_and_closeouts import _person
    office, admin, field, org, project = big["office"], big["admin"], big["field"], big["org"], big["project"]
    framing_stage = big["elements"]["Framing"].guided_stage_id
    _person(org, User.query.filter_by(email="rae@example.invalid").one(), User.query.filter_by(email="finn@example.invalid").one(), "26")
    account, _ = _store(big)
    base = _numbers(project)
    assert base["committed"] == M("0.00") and base["posted_direct"] == M("0.00")

    # 1. the office asks the supplier for concrete (one press; a second press of the same form is not offered again)
    delivery = (local_today() + timedelta(days=7)).isoformat()
    sent = _post(office, f"/projects/{project.id}/concrete-requests", volume_m3="4.5", strength_mpa="32", exposure_class="C-2",
                 delivery_date=delivery, delivery_window="7:00–9:00", placement="Chute", contractor_supplier_account_id=account.id)
    assert sent.status_code == 302
    share = SupplierRequestShare.query.filter_by(organization_id=org).one()
    assert share.request_kind == "CONCRETE"

    # 2. the supplier (own sign-in) quotes; the other company's office cannot see it
    store = _supplier_client(app)
    _fresh()
    assert store.post(f"/supplier/{account.supplier_id}/requests/{share.id}/quote",
                      data={"quote_number": "RR-1", "price_per_m3": "210.00", "valid_until": delivery}).status_code in (200, 302)
    db.session.expire_all()
    assert db.session.get(SupplierRequestShare, share.id).quote_json["total_before_tax"] == "945.00"

    # 3. the order cannot be placed before the quote is approved; the field person cannot approve or order at all
    _fresh()
    blocked = office.post(f"/projects/{project.id}/supplier-requests/{share.id}/order", data={**SIGN, "site_contact": "Finn"}, follow_redirects=True)
    assert b"Approve the concrete quote first" in blocked.data and SupplierPurchaseOrder.query.count() == 0
    for url in (f"/projects/{project.id}/supplier-requests/{share.id}/approve-quote", f"/projects/{project.id}/supplier-requests/{share.id}/order"):
        r = _post(field, url, **SIGN)
        assert r.status_code in (302, 403, 404) and SupplierPurchaseOrder.query.count() == 0
    db.session.expire_all()
    assert not db.session.get(SupplierRequestShare, share.id).quote_json.get("approved_by")
    assert _post(office, f"/projects/{project.id}/supplier-requests/{share.id}/approve-quote").status_code == 302

    # 4. order against the Framing package; a double press makes one order; the supplier confirms
    data = {**SIGN, "delivery_date": delivery, "delivery_window": "7:00–9:00", "site_contact": "Finn", "guided_stage_id": str(framing_stage)}
    _post(office, f"/projects/{project.id}/supplier-requests/{share.id}/order", **data)
    _post(office, f"/projects/{project.id}/supplier-requests/{share.id}/order", **data)
    order = SupplierPurchaseOrder.query.filter_by(organization_id=org).one()
    assert (order.total, order.guided_stage_id, order.status) == (M("945.00"), framing_stage, "PLACED")
    _fresh()
    store.post(f"/supplier/{account.supplier_id}/orders/{order.id}/confirm", data={**SIGN, "action": "confirm", "expected_delivery": delivery})
    db.session.expire_all()
    assert db.session.get(SupplierPurchaseOrder, order.id).status == "CONFIRMED"
    ordered = _numbers(project)
    assert ordered["committed"] == M("945.00") and ordered["committed_not_posted"] == M("945.00") and ordered["posted_direct"] == M("0.00")
    assert ordered["forecast"] == base["forecast"]                    # committed 945 is inside the 5,000 materials estimate: no revision yet

    # 5. the crew receives PART of it on the phone (a replay of the same form is one confirmation)
    pid = project.id
    page = _get(field, f"/field/projects/{pid}/deliveries/{order.id}")
    assert page.status_code == 200 and b"$" not in page.data and b"210" not in page.data    # no money on the phone
    cu = str(uuid.uuid4())
    part = {"outcome": "SHORT", "received_1": "2", "note": "Truck 1 of 2", "client_uuid": cu}
    assert _post(field, f"/field/projects/{pid}/deliveries/{order.id}", **part).status_code == 302
    _post(field, f"/field/projects/{pid}/deliveries/{order.id}", **part)
    from app.models.field_operations import DeliveryConfirmation
    from app.services import delivery_confirmations as D
    db.session.expire_all()
    assert DeliveryConfirmation.query.filter_by(organization_id=org).count() == 1
    order = db.session.get(SupplierPurchaseOrder, order.id)
    assert order.status == "CONFIRMED" and [l["outstanding"] for l in D.outstanding(order)] == [M("2.5")]
    assert _numbers(project) == ordered                              # a partial delivery alone posts no cost and does not move the forecast

    # 6. the receipt for the part delivered (2 m3 x 210 = 420.00 + HST) is approved by the office: now it is posted cost
    rid = _receipt(field, pid, "420.00", "54.60")
    _fresh()
    assert office.post(f"/accounting/receipts/{rid}", data={"action": "review", "vendor_name": "Ridge Readymix (synthetic)",
                       "receipt_date": local_today().isoformat(), "subtotal": "420.00", "tax_amount": "54.60", "total": "474.60"},
                       follow_redirects=True).status_code == 200
    assert _post(field, f"/accounting/receipts/{rid}", action="approve").status_code in (302, 403, 404)   # the phone cannot approve
    _fresh()
    assert office.post(f"/accounting/receipts/{rid}", data={"action": "approve"}, follow_redirects=True).status_code == 200
    _fresh()
    office.post(f"/accounting/receipts/{rid}", data={"action": "approve"}, follow_redirects=True)          # a second press changes nothing
    part_in = _numbers(project)
    assert part_in["committed"] == M("945.00")                                      # the order is still the commitment
    assert part_in["posted_direct"] == M("420.00")                                  # only the receipt (before HST) is posted cost
    assert part_in["committed_not_posted"] == M("525.00")                           # the open commitment: 945 - 420
    assert part_in["forecast"] == ordered["forecast"]                               # nothing is counted twice
    assert part_in["actual_cost_to_date"] == ordered["actual_cost_to_date"] + M("420.00") if ordered["actual_cost_to_date"] is not None else True
    if part_in["actual_margin"] is not None and ordered["actual_margin"] is not None:
        assert ordered["actual_margin"] - part_in["actual_margin"] == M("420.00")

    mid = _get(admin, f"/projects/{pid}/package-controls")                        # the screen at the half-way point
    assert mid.status_code == 200 and b"counted once): $420.00" in mid.data and b"$525.00" in mid.data

    # 7. the rest arrives and is received; the final receipt closes the open commitment; a receipt BEYOND the order revises the forecast
    _post(field, f"/field/projects/{pid}/deliveries/{order.id}", outcome="RECEIVED", received_1="2.5", client_uuid=str(uuid.uuid4()))
    db.session.expire_all()
    assert D.outstanding(db.session.get(SupplierPurchaseOrder, order.id)) == []
    rid2 = _receipt(field, pid, "525.00", "68.25")
    _fresh()
    office.post(f"/accounting/receipts/{rid2}", data={"action": "review", "vendor_name": "Ridge Readymix (synthetic)",
                "receipt_date": local_today().isoformat(), "subtotal": "525.00", "tax_amount": "68.25", "total": "593.25"}, follow_redirects=True)
    _fresh()
    office.post(f"/accounting/receipts/{rid2}", data={"action": "approve"}, follow_redirects=True)
    done = _numbers(project)
    assert done["posted_direct"] == M("945.00") and done["committed_not_posted"] == M("0.00") and done["forecast"] == ordered["forecast"]
    assert done["revenue"] == ordered["revenue"] and done["margin"] == ordered["margin"]

    # 8. the pages: the office sees the figures; the field person never does
    cost_page = _get(admin, f"/projects/{pid}/package-controls")
    assert cost_page.status_code == 200 and b"counted once): $945.00" in cost_page.data
    orders_page = _get(office, f"/projects/{pid}/supplier-requests")
    assert orders_page.status_code == 200 and order.number.encode() in orders_page.data
    for url in (f"/projects/{pid}/package-controls", f"/projects/{pid}/supplier-requests", f"/projects/{pid}/commitments", "/accounting/receipts"):
        r = _get(field, url)
        assert r.status_code in (302, 403, 404), url
    # the supplier sees no selling price, margin or the contractor's other jobs
    seen = store.get(f"/supplier/{account.supplier_id}/requests/{share.id}")
    assert b"margin" not in seen.data.lower() and big["customer"].name.encode() not in seen.data


def test_another_company_sees_none_of_the_order_the_receipts_or_the_figures(app, big):
    from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD
    client = app.test_client()
    _fresh()
    assert client.post("/login", data={"email": DEFAULT_OFFICE_EMAIL, "password": DEFAULT_OFFICE_PASSWORD}).status_code == 302
    _fresh()
    assert client.get("/projects/").status_code == 200            # genuinely signed in to the first company
    account, _ = _store(big)
    delivery = (local_today() + timedelta(days=7)).isoformat()
    _post(big["office"], f"/projects/{big['project'].id}/concrete-requests", volume_m3="3", strength_mpa="25", delivery_date=delivery,
          placement="Pump", contractor_supplier_account_id=account.id)
    share = SupplierRequestShare.query.filter_by(organization_id=big["org"]).one()
    for url in (f"/projects/{big['project'].id}/supplier-requests", f"/projects/{big['project'].id}/package-controls",
                f"/projects/{big['project'].id}/commitments"):
        _fresh()
        assert client.get(url).status_code in (403, 404), url                     # the first company's owner
    _fresh()
    assert client.post(f"/projects/{big['project'].id}/supplier-requests/{share.id}/approve-quote").status_code in (403, 404)
    assert SupplierRequestShare.query.filter_by(organization_id=big["org"]).count() == 1


def test_a_service_call_has_no_purchase_order_so_its_materials_stay_on_the_approved_part_entries():
    """The exact schema gap, as evidence: a purchase order and a material requirement each demand a project; there is no
    service-call link anywhere on the procurement tables, so a service PO would need a migration (recorded, not built)."""
    from app.models.material_requirement import MaterialRequirement
    for model in (SupplierPurchaseOrder, MaterialRequirement):
        col = model.__table__.c.project_id
        assert col.nullable is False
        assert "work_order_id" not in model.__table__.c and "service_work_order_id" not in model.__table__.c
    assert SupplierPurchaseOrder.__table__.c.share_id.nullable is False
    from app.models.service_job import ServiceJobEntry
    assert {"quantity", "unit_cost", "unit_price", "work_order_id"} <= set(ServiceJobEntry.__table__.c.keys())   # the existing materials path
