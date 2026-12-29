"""V2-006 confirmed and problem orders through an address change, cancellation and re-placement (synthetic rendered forms, captured mail
only, nothing amended): the old order stays exactly as issued and cancelled, the supplier sees the old address on the old order and the
new one on the new order, the new order is delivered once from the phone, and a repeated delivery press is one confirmation."""
from __future__ import annotations

from datetime import timedelta

import pytest
from lxml import html as lxml_html

from app import db
from app.models.field_operations import DeliveryConfirmation
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestShare
from app.services.local_time import local_today
from tests.procurement_support import allow_early_order
from tests.test_deck_takeoff_workflow import RESPONSE_DATE, VALID_UNTIL, _issue, _setup, app, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401
from tests.test_v2_purchase_order_address_after_site_change import _page, _place


def _set_street(client, pid, street):
    action = f"/projects/{pid}/location/edit"
    form = lxml_html.fromstring(client.get(action).data).xpath("//form[.//input[@name='street']]")[0]
    data = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]")}
    data.update({"street": street, "municipality": "Winchester", "province_state": "ON"})
    assert client.post(form.get("action") or action, data=data).status_code in (200, 302)


def _order_again(app, client, project, account, supplier):
    """After a cancel: withdraw the request, send it again, the supplier quotes it again, the office orders again."""
    from app.services.deck_takeoff import storage
    old = SupplierRequestShare.query.order_by(SupplierRequestShare.id.desc()).first()
    client.post(f"/projects/{project.id}/supplier-requests/{old.id}/withdraw")
    _pdf, fields, keys = _issue(client, project, account)
    client.post(f"/projects/{project.id}/deck-takeoff/requests/{fields['request_id']['/V']}/send-to-supplier",
                data={"needed_by": (local_today() + timedelta(days=10)).isoformat()})
    share = SupplierRequestShare.query.order_by(SupplierRequestShare.id.desc()).first()
    assert share.id != old.id
    first = next(iter(keys.values()))
    supplier.get(f"/supplier/{account.supplier_id}/requests/{share.id}")
    supplier.post(f"/supplier/{account.supplier_id}/requests/{share.id}/quote",
                  data={f"sku_{first}": "TEST-SKU-1", f"unit_cost_{first}": "10.00", f"discount_{first}": "10", "bmr_contact": DARCY[0],
                        "response_date": RESPONSE_DATE, "valid_until": VALID_UNTIL, "minutes_reported": "12"}, follow_redirects=True)
    share = db.session.get(SupplierRequestShare, share.id)
    allow_early_order(share)
    client.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/record", data={})
    follow = next(r for r in storage.list_responses(project.organization_id, project.id) if r.get("records_response") == share.response_ref)
    for result in follow["results"]:
        if result.get("recorded"):
            client.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/approve",
                        data={"canonical_material_id": result["canonical_material_id"], "status": "APPROVED"})
    allow_early_order(share)
    placed = client.post(f"/projects/{project.id}/supplier-requests/{share.id}/order",
                         data={**SIGN, "delivery_date": (local_today() + timedelta(days=12)).isoformat(), "site_contact": "Ben"}, follow_redirects=True)
    assert b"It is agreed when they sign and confirm it" in placed.data
    return share


@pytest.mark.parametrize("answer", ["confirmed", "problem"])
def test_an_order_the_supplier_confirmed_or_queried_is_cancelled_and_placed_again_at_the_new_address(app, client, answer):
    project, _other, account = _setup()
    project.address = ""
    db.session.commit()
    pid = project.id
    _set_street(client, pid, "7 Quarry Lane")
    share_id, supplier = _place(app, client, project, account)
    old = SupplierPurchaseOrder.query.one()
    if answer == "confirmed":
        supplier.post(f"/supplier/{account.supplier_id}/orders/{old.id}/confirm",
                      data={**SIGN, "action": "confirm", "expected_delivery": (local_today() + timedelta(days=12)).isoformat()})
    else:
        supplier.post(f"/supplier/{account.supplier_id}/orders/{old.id}/confirm", data={"action": "problem", "note": "Out of stock"})
    db.session.expire_all()
    assert db.session.get(SupplierPurchaseOrder, old.id).status == ("CONFIRMED" if answer == "confirmed" else "PROBLEM")

    _set_street(client, pid, "9 Quarry Lane")
    notice = lxml_html.fromstring(_page(client, project)).xpath(f"//*[@data-address-changed='{old.id}']")
    assert notice and "7 Quarry Lane" in notice[0].text_content() and "9 Quarry Lane" in notice[0].text_content()
    before = supplier.get(f"/supplier/{account.supplier_id}/requests/{share_id}").get_data(as_text=True)
    assert "7 Quarry Lane" in before and "9 Quarry Lane" not in before          # the supplier is not silently changed under them

    # cancel with a reason: the old order is closed and still reads exactly as issued; the notice goes away
    client.post(f"/projects/{pid}/orders/{old.id}/cancel", data={"reason": "Job address corrected"})
    db.session.expire_all()
    cancelled = db.session.get(SupplierPurchaseOrder, old.id)
    assert cancelled.status == "CANCELLED" and "7 Quarry Lane" in cancelled.delivery_address and "9 Quarry Lane" not in cancelled.delivery_address
    assert "data-address-changed" not in _page(client, project)
    gone = supplier.get(f"/supplier/{account.supplier_id}/requests/{share_id}").get_data(as_text=True)
    assert "Job address corrected" in gone and "7 Quarry Lane" in gone

    # placed again: the new order carries the new address; the old one is untouched; the supplier sees each as it is
    new_share = _order_again(app, client, project, account, supplier)
    db.session.expire_all()
    orders = SupplierPurchaseOrder.query.order_by(SupplierPurchaseOrder.id).all()
    assert [o.status for o in orders] == ["CANCELLED", "PLACED"] and orders[0].id == old.id
    new = orders[1]
    assert "9 Quarry Lane" in new.delivery_address and "7 Quarry Lane" not in new.delivery_address
    assert "7 Quarry Lane" in orders[0].delivery_address
    assert "data-address-changed" not in _page(client, project)                     # the new order is already right
    seen = supplier.get(f"/supplier/{account.supplier_id}/requests/{new_share.id}").get_data(as_text=True)
    assert "9 Quarry Lane" in seen and "7 Quarry Lane" not in seen
    assert supplier.get(f"/supplier/{account.supplier_id}/requests/{share_id}").get_data(as_text=True).count("9 Quarry Lane") == 0

    # the supplier confirms the new order; the phone confirms the delivery; pressed twice it is one confirmation and one delivered order
    supplier.post(f"/supplier/{account.supplier_id}/orders/{new.id}/confirm",
                  data={**SIGN, "action": "confirm", "expected_delivery": (local_today() + timedelta(days=12)).isoformat()})
    db.session.expire_all()
    assert db.session.get(SupplierPurchaseOrder, new.id).status == "CONFIRMED"
    page = lxml_html.fromstring(client.get(f"/field/projects/{pid}/deliveries/{new.id}").data)
    form = page.xpath("//form[.//input[@name='client_uuid']]")[0]
    data = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]") if i.get("type") != "file"}
    data["outcome"] = "RECEIVED"
    data["client_uuid"] = "22222222-2222-4222-8222-222222222222"              # the phone's own script fills this one in
    for _ in range(2):
        client.post(form.get("action") or f"/field/projects/{pid}/deliveries/{new.id}", data=data)
    db.session.expire_all()
    assert DeliveryConfirmation.query.filter_by(order_id=new.id).count() == 1
    assert DeliveryConfirmation.query.filter_by(order_id=old.id).count() == 0
    # the cancelled order can no longer be confirmed on site
    client.post(f"/field/projects/{pid}/deliveries/{old.id}", data={**data, "client_uuid": "33333333-3333-4333-8333-333333333333"})
    assert DeliveryConfirmation.query.filter_by(order_id=old.id).count() == 0
    assert db.session.get(SupplierPurchaseOrder, new.id).status == "DELIVERED"
    _set_street(client, pid, "11 Quarry Lane")                                        # a delivered order is closed: no notice, never changed
    assert "data-address-changed" not in _page(client, project)
    assert "9 Quarry Lane" in db.session.get(SupplierPurchaseOrder, new.id).delivery_address
