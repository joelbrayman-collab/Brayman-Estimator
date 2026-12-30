"""Assigned Field material request -> Office correction -> supplier account -> supplier request -> order -> delivery reconciliation,
through the real forms. Capture only: the supplier request is created inside the synthetic database, nothing is sent outside.
Malformed and foreign ids, double presses, stale corrections and changed retries record nothing wrong and never crash."""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest
from werkzeug.datastructures import MultiDict

from app import db
from app.models import FieldMaterialRequest
from app.models.supplier_portal import SupplierRequestShare
from app.services import material_requests as M
from app.services.local_time import local_today
from tests.magnificent_seven_support import OTHER_ORG
from tests.test_magnificent_seven import ORG, Person, _fresh, env  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _request(app, facts, qty="24", unit="EA", **extra):
    kevin = Person(app, "kevin")
    kevin.post(f"/field/projects/{facts['project'].id}/materials", data={
        "description": "Deck screws (synthetic)", "quantity": qty, "unit": unit, "client_request_uuid": str(uuid.uuid4()), **extra})
    return kevin, FieldMaterialRequest.query.order_by(FieldMaterialRequest.id.desc()).first()


def _shares():
    return SupplierRequestShare.query.filter_by(source_kind="FIELD_REQUEST").count()


def _foreign(facts):
    from app.models import Project
    from app.services.supplier_catalogue import create_contractor_supplier_account, create_supplier, create_supplier_location

    supplier = create_supplier(code="OTH-S", legal_name="Other Co Supplier (synthetic)", demo_synthetic=True)
    loc = create_supplier_location(supplier_id=supplier.id, code="MAIN", display_name="Main", demo_synthetic=True)
    account = create_contractor_supplier_account(organization_id=OTHER_ORG, supplier_id=supplier.id, supplier_location_id=loc.id,
                                                 demo_synthetic=True)
    project = Project(name="Other Co job (synthetic)", client_id=facts["project"].client_id, organization_id=OTHER_ORG, status="ACTIVE")
    db.session.add(project)
    db.session.flush()
    row = FieldMaterialRequest(organization_id=OTHER_ORG, project_id=project.id, description="Foreign", quantity=D("5"), unit="EA",
                               requested_by_name="Other", status="APPROVED")
    db.session.add(row)
    db.session.commit()
    return account, row


def test_malformed_and_foreign_ids_are_refused_with_nothing_sent(env):
    app, facts = env
    kevin, row = _request(app, facts)
    ben = Person(app, "ben")
    ben.post(f"/operations/material-requests/{row.id}", data={"action": "approve", "approved_quantity": "24", "approved_unit": "EA"})
    foreign_account, foreign_row = _foreign(facts)
    own = facts["account"].id
    ben.get(f"/operations/material-requests/{'9' * 40}", status=404)
    ben.get(f"/operations/material-requests/{foreign_row.id}", status=404)
    for bad in ("9" * 40, "٣", "-1", "0", "abc", "", "1e1", str(foreign_account.id), str(own) + "x"):
        out = ben.flash_after(f"/operations/material-requests/{row.id}", {"action": "send", "account_id": bad})
        assert "Choose one of your supplier accounts" in out, bad
        assert _shares() == 0 and _fresh(FieldMaterialRequest, row.id).status == "APPROVED"
    for ids in (["²"], ["9" * 40], ["abc"], [str(foreign_row.id)], [str(row.id), str(foreign_row.id)], [str(row.id), "x"], []):
        out = ben.flash_after("/operations/material-requests/send", MultiDict([("account_id", str(own))] + [("request_ids", i) for i in ids]))
        assert "Nothing was sent" in out, ids
        assert _shares() == 0 and _fresh(FieldMaterialRequest, row.id).status == "APPROVED"
    assert _fresh(FieldMaterialRequest, foreign_row.id).status == "APPROVED"
    # the same request chosen twice is one request, one supplier request
    out = ben.flash_after("/operations/material-requests/send", MultiDict([("account_id", str(own)), ("request_ids", str(row.id)), ("request_ids", str(row.id))]))
    assert _shares() == 1 and "with 1 request" in out
    assert "already sent" in ben.flash_after("/operations/material-requests/send", MultiDict([("account_id", str(own)), ("request_ids", str(row.id))]))
    assert _shares() == 1


def test_correction_form_refuses_bad_stale_and_repeated_input_with_no_change_and_a_double_press_is_one_save(env):
    app, facts = env
    kevin, row = _request(app, facts)
    ben = Person(app, "ben")
    url = f"/operations/material-requests/{row.id}"
    page = ben.get(url)
    assert 'name="seen_quantity"' in page
    seen = {"seen_quantity": "24", "seen_unit": "EA"}
    base = {"action": "correct", "approved_unit": "EA", **seen}
    for bad in ("1e1", "1,5", "0", "-2", "٣", "9" * 30, "12.0005", ""):
        ben.flash_after(url, {**base, "approved_quantity": bad})
        r = _fresh(FieldMaterialRequest, row.id)
        assert r.approved_quantity is None and r.quantity == D("24"), bad
    for extra in ({"approved_unit": "bogus-unit"}, {"canonical_material_id": "abc"}, {"canonical_material_id": "9" * 30}):
        ben.flash_after(url, {**base, "approved_quantity": "30", **extra})
        assert _fresh(FieldMaterialRequest, row.id).approved_quantity is None, extra
    ben.flash_after(url, MultiDict(list({**base, "approved_quantity": "30"}.items()) + [("approved_quantity", "99")]))
    assert _fresh(FieldMaterialRequest, row.id).approved_quantity is None
    ben.flash_after(url, {**base, "approved_quantity": "30"})
    ben.flash_after(url, {**base, "approved_quantity": "30"})                          # double press: same values, no error, one save
    assert _fresh(FieldMaterialRequest, row.id).approved_quantity == D("30")
    # a stale tab (still showing 24) tries another quantity: refused, the newer correction stands
    out = ben.flash_after(url, {**base, "approved_quantity": "25"})
    assert "changed by someone else" in out and _fresh(FieldMaterialRequest, row.id).approved_quantity == D("30")
    # reloaded, it can be changed
    ben.flash_after(url, {**base, "approved_quantity": "25", "seen_quantity": "30"})
    assert _fresh(FieldMaterialRequest, row.id).approved_quantity == D("25")


def test_double_approve_and_stale_actions_after_send_change_nothing(env):
    app, facts = env
    kevin, row = _request(app, facts)
    ben, url = Person(app, "ben"), None
    url = f"/operations/material-requests/{row.id}"
    ben.post(url, data={"action": "approve", "approved_quantity": "24", "approved_unit": "EA", "seen_quantity": "24", "seen_unit": "EA"})
    out = ben.flash_after(url, {"action": "approve", "approved_quantity": "24", "approved_unit": "EA", "seen_quantity": "24", "seen_unit": "EA"})
    assert "Only a request waiting" in out
    ben.flash_after(url, {"action": "send", "account_id": str(facts["account"].id)})
    assert _shares() == 1
    sent = _fresh(FieldMaterialRequest, row.id)
    assert sent.status == "REQUESTED"
    for data in ({"action": "correct", "approved_quantity": "99", "approved_unit": "EA"}, {"action": "decline", "decline_reason": "late"},
                 {"action": "approve"}):
        ben.flash_after(url, data)
        again = _fresh(FieldMaterialRequest, row.id)
        assert again.status == "REQUESTED" and again.approved_quantity == D("24")
    # a copy of the row loaded earlier (a second tab's service call) cannot send a second request
    with pytest.raises(M.MaterialRequestError, match="not approved yet"):
        M.send_to_supplier([sent], facts["ben"], account_id=facts["account"].id)
    db.session.rollback()
    assert _shares() == 1


def test_corrected_quantity_is_what_is_requested_ordered_and_delivered_and_the_field_never_sees_a_price(env):
    app, facts = env
    from app.models.canonical_material import CanonicalMaterial

    material = CanonicalMaterial.query.filter_by(status="ACTIVE", canonical_uom="EA").order_by(CanonicalMaterial.id).first()
    kevin, row = _request(app, facts, qty="24", canonical_material_id=str(material.id))
    ben, project = Person(app, "ben"), facts["project"]
    ben.post(f"/operations/material-requests/{row.id}", data={"action": "approve", "approved_quantity": "30", "approved_unit": "EA",
                                                              "seen_quantity": "24", "seen_unit": "EA"})
    ben.post(f"/operations/material-requests/{row.id}", data={"action": "send", "account_id": str(facts["account"].id)})
    share = _fresh(FieldMaterialRequest, row.id).share
    assert share.shared_json["lines"][0]["qty"] == "30" and _shares() == 1
    from tests.test_magnificent_seven import SIGN, allow_early_order
    from app.models.supplier_portal import SupplierPurchaseOrder
    from app.services.deck_takeoff import storage

    darcy = Person(app, "darcy")
    darcy.get(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}")
    darcy.post(f"/supplier/{facts['account'].supplier_id}/requests/{share.id}/quote", data={
        "sku_01": "S-1", "unit_cost_01": "4.00", "discount_01": "0", "bmr_contact": "Darcy", "response_date": local_today().isoformat(),
        "valid_until": (local_today() + timedelta(days=30)).isoformat(), "minutes_reported": "5"})
    share = _fresh(SupplierRequestShare, share.id)
    ben.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/record", data={})
    follow = next(r for r in storage.list_responses(ORG, project.id) if r.get("records_response") == share.response_ref)
    for result in follow["results"]:
        if result.get("recorded"):
            ben.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/approve",
                     data={"canonical_material_id": result["canonical_material_id"], "status": "APPROVED"})
    allow_early_order(share)
    ben.post(f"/projects/{project.id}/supplier-requests/{share.id}/order",
             data={**SIGN, "delivery_date": (local_today() + timedelta(days=2)).isoformat(), "site_contact": "Kevin"})
    order = SupplierPurchaseOrder.query.filter_by(share_id=share.id).one()
    assert order.total == D("120.00") and [D(str(l["quantity"])) for l in order.lines_json] == [D("30")]       # 30 x $4.00, not 24
    url = f"/field/projects/{project.id}/deliveries/{order.id}"
    for page in (kevin.get(url), kevin.get(f"/field/projects/{project.id}/deliveries")):
        assert "$" not in page and "4.00" not in page
    from app.models import DeliveryConfirmation

    out = kevin.flash_after(url, {"outcome": "RECEIVED", "received_1": "31", "client_uuid": str(uuid.uuid4())})      # more than ordered
    assert "still to come" in out and DeliveryConfirmation.query.count() == 0
    token = str(uuid.uuid4())
    kevin.flash_after(url, {"outcome": "SHORT", "received_1": "20", "note": "10 to come", "client_uuid": token})
    kevin.flash_after(url, {"outcome": "SHORT", "received_1": "20", "note": "10 to come", "client_uuid": token})        # double press
    assert DeliveryConfirmation.query.count() == 1
    kevin.flash_after(url, {"outcome": "RECEIVED", "received_1": "11", "client_uuid": str(uuid.uuid4())})            # only 10 left
    assert DeliveryConfirmation.query.count() == 1
    rest = str(uuid.uuid4())
    kevin.flash_after(url, {"outcome": "RECEIVED", "client_uuid": rest})                                               # the rest
    kevin.flash_after(url, {"outcome": "RECEIVED", "client_uuid": rest})                                               # double press
    assert DeliveryConfirmation.query.count() == 2
    order = _fresh(SupplierPurchaseOrder, order.id)
    from app.services import delivery_confirmations as D_

    assert D_.outstanding(order) == []


def test_empty_quantity_cannot_approve_the_old_value(env):
    app, facts = env
    _, row = _request(app, facts)
    ben = Person(app, "ben")
    url = f"/operations/material-requests/{row.id}"
    for blank in ("", "  "):
        result = ben.flash_after(url, {"action": "approve", "approved_quantity": blank,
                                       "approved_unit": "EA", "office_note": "Hold for pickup"})
        assert "Quantity: enter a number" in result
        current = _fresh(FieldMaterialRequest, row.id)
        assert current.status == "SUBMITTED" and current.approved_quantity is None
        assert _shares() == 0
    ben.post(url, data={"action": "approve", "approved_quantity": "27", "approved_unit": "EA"})
    current = _fresh(FieldMaterialRequest, row.id)
    assert current.status == "APPROVED" and current.order_quantity == D("27")
    assert _shares() == 0


def test_field_material_pdf_uses_current_contractor_identity(env):
    from io import BytesIO
    from pypdf import PdfReader
    from app.services.brand_profile import ensure_current_brand_profile
    from app.services.deck_takeoff import storage

    app, facts = env
    profile = ensure_current_brand_profile(ORG)
    profile.customer_facing_name = "Harbour Services"
    profile.legal_name = "Harbour Services Ltd"
    profile.address = "42 Synthetic Lane"
    db.session.commit()
    _, row = _request(app, facts)
    ben = Person(app, "ben")
    url = f"/operations/material-requests/{row.id}"
    ben.post(url, data={"action": "approve", "approved_quantity": "24", "approved_unit": "EA",
                        "seen_quantity": "24", "seen_unit": "EA"})
    ben.flash_after(url, {"action": "send", "account_id": str(facts["account"].id)})
    share = SupplierRequestShare.query.filter_by(source_kind="FIELD_REQUEST").one()
    reader = PdfReader(BytesIO(storage.request_pdf(ORG, facts["project"].id, share.source_ref)))
    assert reader.metadata.author == "Harbour Services"
    for page in reader.pages:
        text = page.extract_text()
        assert "Harbour Services" in text and "42 Synthetic Lane" in text
        assert "brayman" not in text.lower()
