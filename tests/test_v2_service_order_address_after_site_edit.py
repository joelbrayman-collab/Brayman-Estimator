"""V2-006 (disposable rehearsal database only, the isolated revision is not in the migration chain): a service call's purchase order
keeps the address it was placed with when the site is corrected afterwards; an order placed after the correction carries the whole
corrected address. Synthetic only."""
from __future__ import annotations

import sqlalchemy as sa

from app import db
from app.models.company_admin import ClientLocation
from app.services import company_admin as CA
from app.services import service_purchasing as SP
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import _apply, _call, _material, _supplier


def _order(t, owner, account, material, note):
    rid, _ = SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=10, uom="EA", note=note)
    sid, _ = SP.request_quote(t, user=owner, requirement_ids=[rid], supplier_account_id=account.id)
    SP.return_quote(sid, ORG, prices={1: "12.50"}, quote_ref=f"Q-{note}")
    SP.approve_quote(t, user=owner, share_id=sid)
    oid, _ = SP.place_order(t, user=owner, share_id=sid)
    return oid


def _address(oid):
    return db.session.execute(sa.text("SELECT delivery_address FROM supplier_purchase_orders WHERE id = :i"), {"i": oid}).scalar()


def test_an_issued_service_order_keeps_its_address_and_a_later_order_carries_the_corrected_one(app):
    owner = _owner()
    account, material = _supplier(), _material()
    w = _call()
    loc = db.session.get(ClientLocation, w.location_id)
    loc.unit, loc.city, loc.province_state, loc.postal_code = "Unit 4", "Guelph", "Ontario", "N1H 6X1"
    db.session.commit()
    _apply()
    t = SP.one_target(organization_id=ORG, service_work_order_id=w.id)
    first = _order(t, owner, account, material, "first")
    assert _address(first) == "Shop, 1 Test St Unit 4, Guelph, Ontario, N1H 6X1"        # name, street and unit, city, province, postal

    CA.edit_location(ORG, loc.id, {**CA.site_values(loc), "street_address": "3 Test St", "unit": "Unit 9"})
    db.session.commit()
    second = _order(t, owner, account, material, "second")
    assert _address(second) == "Shop, 3 Test St Unit 9, Guelph, Ontario, N1H 6X1"
    assert _address(first) == "Shop, 1 Test St Unit 4, Guelph, Ontario, N1H 6X1"        # the issued order is exactly as it was placed


def test_delivery_and_posting_after_a_site_correction_are_once_each_and_leave_the_issued_address_alone(app):
    from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import crew_as_field
    from tests.auth_fixtures import create_membership, create_user
    owner = _owner()
    account, material = _supplier(), _material()
    crew = create_user(email="crew.addr@example.invalid", password="pw-crew-synth", display_name="Crew", is_active=True)
    create_membership(crew, ORG, is_active=True)
    db.session.commit()
    w = _call()
    loc = db.session.get(ClientLocation, w.location_id)
    _apply()
    t = SP.one_target(organization_id=ORG, service_work_order_id=w.id)
    oid = _order(t, owner, account, material, "only")
    issued = _address(oid)
    CA.edit_location(ORG, loc.id, {**CA.site_values(loc), "street_address": "99 Other St"})
    db.session.commit()
    uuid = "44444444-4444-4444-8444-444444444444"
    c1, made = SP.confirm_delivery(t, user=crew_as_field(crew), order_id=oid, received={1: 10}, client_uuid=uuid)
    assert made and SP.confirm_delivery(t, user=crew_as_field(crew), order_id=oid, received={1: 10}, client_uuid=uuid) == (c1, False)
    p1, made = SP.post_received_cost(t, user=owner, confirmation_id=c1)
    assert made and SP.post_received_cost(t, user=owner, confirmation_id=c1) == (p1, False)
    assert SP.commitment_summary(t)["posted"] == SP.commitment_summary(t)["committed"]
    assert _address(oid) == issued and "99 Other St" not in _address(oid)
