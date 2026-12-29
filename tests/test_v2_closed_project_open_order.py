"""V2-006 gap 3: a project is closed while a supplier order is still confirmed. The close page lists it first; closing does not cancel
it; the phone no longer offers that job (no delivery is recorded); the office can still cancel it with a reason and the supplier
sees the cancellation. Synthetic rendered forms, captured mail only."""
from __future__ import annotations

from datetime import timedelta

from app import db
from app.models.field_operations import DeliveryConfirmation
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestEvent
from app.services.local_time import local_today
from app.services.project_operating_lifecycle import close_project
from tests.test_core_close_close_reopen_fg035 import _make_owner
from tests.test_deck_takeoff_workflow import _setup, app, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401
from tests.test_v2_purchase_order_address_after_site_change import _place


def test_closing_a_job_with_a_confirmed_order_leaves_it_open_for_the_office_and_closed_to_the_phone(app, client):
    project, _other, account = _setup()
    pid = project.id
    share_id, supplier = _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    oid = order.id
    supplier.post(f"/supplier/{account.supplier_id}/orders/{oid}/confirm",
                  data={**SIGN, "action": "confirm", "expected_delivery": (local_today() + timedelta(days=12)).isoformat()})
    db.session.expire_all()
    assert db.session.get(SupplierPurchaseOrder, oid).status == "CONFIRMED"
    user, _membership = _make_owner()                                                                   # closing is for the instance owner
    assert 'data-open-orders="1"' in client.get(f"/projects/{pid}/close").get_data(as_text=True)   # told before closing

    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    assert db.session.get(type(project), pid).operating_state == "CLOSED"
    assert db.session.get(SupplierPurchaseOrder, oid).status == "CONFIRMED"                           # closing cancelled nothing

    # the phone does not offer a closed job: nothing is recorded
    page = client.get(f"/field/projects/{pid}/deliveries/{oid}")
    assert page.status_code == 302
    posted = client.post(f"/field/projects/{pid}/deliveries/{oid}",
                         data={"outcome": "RECEIVED", "client_uuid": "44444444-4444-4444-8444-444444444444"})
    assert posted.status_code == 302
    db.session.expire_all()
    assert DeliveryConfirmation.query.filter_by(order_id=oid).count() == 0
    assert db.session.get(SupplierPurchaseOrder, oid).status == "CONFIRMED"

    # the office still cancels it, with a reason, once
    for _ in range(2):
        client.post(f"/projects/{pid}/orders/{oid}/cancel", data={"reason": "Job closed early"})
    db.session.expire_all()
    cancelled = db.session.get(SupplierPurchaseOrder, oid)
    assert cancelled.status == "CANCELLED"
    events = [e for e in SupplierRequestEvent.query.filter_by(share_id=share_id).all() if e.event_type == "ORDER_CANCELLED"]
    assert len(events) == 1 and "Job closed early" in (events[0].detail or "")
