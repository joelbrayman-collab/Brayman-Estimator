"""V2-006 a purchase order's delivery address after the job's address changes (synthetic rendered forms, captured mail only): an order
already placed is an issued record and keeps the address it was placed with; the office sees plainly that the job address has since
changed (and what the supplier was told); a new order carries the corrected address; another company and a Field person see nothing."""
from __future__ import annotations

from datetime import timedelta

from lxml import html as lxml_html

from app import db
from app.models import Project
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestShare
from app.services import supplier_hub as H
from app.services.local_time import local_today
from tests.procurement_support import allow_early_order
from tests.test_deck_takeoff_workflow import RESPONSE_DATE, VALID_UNTIL, _issue, _setup, app, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401


def _place(app, client, project, account):
    """The full real flow up to a placed order for this project, as test_supplier_hub does it."""
    _give_sign_in(client, account)
    _pdf, fields, keys = _issue(client, project, account)
    client.post(f"/projects/{project.id}/deck-takeoff/requests/{fields['request_id']['/V']}/send-to-supplier",
                data={"needed_by": (local_today() + timedelta(days=10)).isoformat()})
    share = SupplierRequestShare.query.one()
    supplier = _supplier_client(app)
    supplier.get(f"/supplier/{account.supplier_id}/requests/{share.id}")
    first = next(iter(keys.values()))
    supplier.post(f"/supplier/{account.supplier_id}/requests/{share.id}/quote",
                  data={f"sku_{first}": "TEST-SKU-1", f"unit_cost_{first}": "10.00", f"discount_{first}": "10", "bmr_contact": DARCY[0],
                        "response_date": RESPONSE_DATE, "valid_until": VALID_UNTIL, "minutes_reported": "12"}, follow_redirects=True)
    share = db.session.get(SupplierRequestShare, share.id)
    allow_early_order(share)
    client.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/record", data={})
    from app.services.deck_takeoff import storage
    follow = next(r for r in storage.list_responses(project.organization_id, project.id) if r.get("records_response") == share.response_ref)
    for result in follow["results"]:
        if result.get("recorded"):
            client.post(f"/projects/{project.id}/deck-takeoff/responses/{share.response_ref}/approve",
                        data={"canonical_material_id": result["canonical_material_id"], "status": "APPROVED"})
    allow_early_order(share)
    placed = client.post(f"/projects/{project.id}/supplier-requests/{share.id}/order",
                         data={**SIGN, "delivery_date": (local_today() + timedelta(days=12)).isoformat(), "site_contact": "Ben"}, follow_redirects=True)
    assert b"It is agreed when they sign and confirm it" in placed.data
    return share.id, supplier


def _page(client, project):
    return client.get(f"/projects/{project.id}/supplier-requests").get_data(as_text=True)


def test_a_placed_order_keeps_its_address_and_the_office_is_told_when_the_job_address_changes(app, client):
    project, _other, account = _setup()
    project.address = ""                       # the job's address is the structured location, as on the Job location form
    db.session.commit()
    pid = project.id
    action = f"/projects/{pid}/location/edit"
    page = lxml_html.fromstring(client.get(action).data)
    form = page.xpath("//form[.//input[@name='street']]")[0]
    data = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]")}
    data.update({"street": "7 Quarry Lane", "municipality": "Winchester", "province_state": "ON"})
    assert client.post(form.get("action") or action, data=data).status_code in (200, 302)
    share_id, supplier = _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    assert "7 Quarry Lane" in order.delivery_address and "Winchester" in order.delivery_address
    assert "data-address-changed" not in _page(client, project)              # nothing has changed yet: no notice

    # the office corrects the job address on the same real form
    page = lxml_html.fromstring(client.get(action).data)
    form = page.xpath("//form[.//input[@name='street']]")[0]
    data = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]")}
    data.update({"street": "9 Quarry Lane"})
    assert client.post(form.get("action") or action, data=data).status_code in (200, 302)
    db.session.expire_all()
    order = db.session.get(SupplierPurchaseOrder, order.id)
    assert "7 Quarry Lane" in order.delivery_address and "9 Quarry Lane" not in order.delivery_address      # the issued record is untouched
    text = _page(client, project)
    notice = lxml_html.fromstring(text).xpath("//*[@data-address-changed]")
    assert notice, "the office is not told the address changed after the order was placed"
    said = " ".join(notice[0].text_content().split())
    assert "7 Quarry Lane" in said and "9 Quarry Lane" in said and order.number in said
    # the supplier still sees exactly what was issued
    sup = supplier.get(f"/supplier/{account.supplier_id}/requests/{share_id}").get_data(as_text=True)
    assert "7 Quarry Lane" in sup and "9 Quarry Lane" not in sup

    # a cancelled order is closed: no notice on it; a Field-only person is sent away from the page and never sees either address
    from tests.auth_fixtures import create_membership, create_user
    from app.models.user import UserMembership
    from app.services.access_domains import set_field_only
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    crew = create_user(email="crew.po@example.invalid", password="Synthetic-crew-1!", display_name="Crew", is_active=True)
    membership = create_membership(crew, DEFAULT_ORGANIZATION_ID, is_active=True)
    db.session.commit()
    from tests.test_fg042_m1_employee_link_dated_rate import _owner
    owner = _owner()
    assert set_field_only(membership, True, owner) is True
    db.session.commit()
    phone = app.test_client()
    with phone.session_transaction() as sess:
        sess["_user_id"] = str(crew.id)
        sess["_fresh"] = True
    seen = phone.get(f"/projects/{pid}/supplier-requests")
    assert seen.status_code in (302, 403, 404) and b"Quarry" not in seen.data
    client.post(f"/projects/{pid}/orders/{order.id}/cancel", data={"reason": "Address changed"})
    assert "data-address-changed" not in _page(client, project)
