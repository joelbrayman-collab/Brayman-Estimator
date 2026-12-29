"""V2-006 closed project and new supplier commitments (synthetic rendered forms, captured mail only). A closed project takes no new
purchase order, even from an Office form served before it was closed; a fresh page says so; reopening makes ordering work again.
Cancelling an order that is already open (placed, confirmed or with a reported problem) stays possible after close, once, with its
reason, and an order already placed keeps its record."""
from __future__ import annotations

from datetime import timedelta

from lxml import html as lxml_html

from app import db
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestEvent, SupplierRequestShare
from app.services.local_time import local_today
from app.services.project_operating_lifecycle import close_project, reopen_project
from tests.procurement_support import allow_early_order
from tests.test_core_close_close_reopen_fg035 import _make_owner
from tests.test_deck_takeoff_workflow import RESPONSE_DATE, VALID_UNTIL, _issue, _setup, app, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401
from tests.test_v2_purchase_order_address_after_site_change import _place

CLOSED_WORDS = "closed"


def _ready_to_order(app, client, project, account):
    """The same real flow as _place, stopped just before the Office presses Place order. Returns (share_id, supplier)."""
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
    return share.id, supplier


def _order_form(project_id, share_id):
    return {**SIGN, "delivery_date": (local_today() + timedelta(days=12)).isoformat(), "site_contact": "Ben"}


def test_a_stale_office_order_form_cannot_commit_a_closed_project_and_ordering_works_after_reopening(app, client):
    project, _other, account = _setup()
    pid = project.id
    share_id, _supplier = _ready_to_order(app, client, project, account)
    user, _membership = _make_owner()
    page = client.get(f"/projects/{pid}/supplier-requests").get_data(as_text=True)          # the Office page, served while active
    assert f"/supplier-requests/{share_id}/order" in page
    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()

    stale = client.post(f"/projects/{pid}/supplier-requests/{share_id}/order", data=_order_form(pid, share_id), follow_redirects=True)
    assert b"closed" in stale.data.lower() and b"Reopen it" in stale.data
    db.session.expire_all()
    assert SupplierPurchaseOrder.query.count() == 0                                          # nothing was ordered, signed or sent
    assert SupplierRequestEvent.query.filter_by(share_id=share_id, event_type="ORDER_PLACED").count() == 0
    again = client.post(f"/projects/{pid}/supplier-requests/{share_id}/order", data=_order_form(pid, share_id), follow_redirects=True)
    assert b"Reopen it" in again.data and SupplierPurchaseOrder.query.count() == 0           # a retry changes nothing

    reopen_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    fresh = client.post(f"/projects/{pid}/supplier-requests/{share_id}/order", data=_order_form(pid, share_id), follow_redirects=True)
    assert b"It is agreed when they sign and confirm it" in fresh.data
    assert SupplierPurchaseOrder.query.count() == 1


def test_a_reported_problem_order_is_still_cancelled_once_after_close_and_keeps_its_record(app, client):
    project, _other, account = _setup()
    pid = project.id
    share_id, supplier = _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    oid, address = order.id, order.delivery_address
    supplier.post(f"/supplier/{account.supplier_id}/orders/{oid}/confirm", data={"action": "problem", "note": "Out of stock"})
    db.session.expire_all()
    assert db.session.get(SupplierPurchaseOrder, oid).status == "PROBLEM"
    user, _membership = _make_owner()
    close_project(db.session.get(type(project), pid), user)
    for _ in range(2):
        client.post(f"/projects/{pid}/orders/{oid}/cancel", data={"reason": "Job closed with the order in question"})
    db.session.expire_all()
    row = db.session.get(SupplierPurchaseOrder, oid)
    assert row.status == "CANCELLED" and row.delivery_address == address
    events = [e for e in SupplierRequestEvent.query.filter_by(share_id=share_id).all() if e.event_type == "ORDER_CANCELLED"]
    assert len(events) == 1 and "Job closed with the order in question" in (events[0].detail or "")
    assert db.session.get(type(project), pid).operating_state == "CLOSED"


def test_a_fresh_closed_page_offers_no_new_order_keeps_existing_orders_and_their_cancel_and_comes_back_after_reopening(app, client):
    project, _other, account = _setup()
    pid = project.id
    share_id, _supplier = _ready_to_order(app, client, project, account)
    user, _membership = _make_owner()

    def page():
        return lxml_html.fromstring(client.get(f"/projects/{pid}/supplier-requests").data)

    assert page().xpath(f"//form[@data-place-order='{share_id}']")                           # active: the order form is offered
    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    closed = page()
    assert not closed.xpath("//form[@data-place-order]")                                    # closed: no order form at all
    note = closed.xpath(f"//*[@data-project-closed-order='{share_id}']")
    assert note and "Reopen the Project" in note[0].text_content()
    reopen_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    assert page().xpath(f"//form[@data-place-order='{share_id}']")                           # reopened: it is back
    assert not page().xpath("//*[@data-project-closed-order]")


def test_an_order_already_placed_keeps_its_page_and_cancel_on_a_closed_project(app, client):
    project, _other, account = _setup()
    pid = project.id
    _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    user, _membership = _make_owner()
    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    page = lxml_html.fromstring(client.get(f"/projects/{pid}/supplier-requests").data)
    assert page.xpath(f"//*[@data-cancel-order='{order.id}']")                               # still cancellable from the closed project's page
    assert order.number in page.text_content()


def _unexcepted_share(app, client, project, account):
    """A returned quote on an unaccepted proposal with no Early Procurement Exception recorded yet."""
    from app.services import procurement_gate

    share_id, supplier = _ready_to_order(app, client, project, account)
    share = db.session.get(SupplierRequestShare, share_id)
    exception = procurement_gate.open_exception_for_share(share)
    if exception is not None:
        procurement_gate.withdraw_exception(exception, actor_name="Synthetic test")
        db.session.commit()
    db.session.expire_all()
    assert procurement_gate.open_exception_for_share(db.session.get(SupplierRequestShare, share_id)) is None
    return share_id


def _exception_form():
    return {"reason": "Long-lead supplier slot (synthetic)", "proposed_commitment": "Deck order (synthetic)",
            "financial_exposure": "1500.00", "approving_authority": "Joel Brayman, owner (synthetic)"}


def test_a_closed_project_records_no_early_procurement_exception_from_a_stale_form_and_works_after_reopening(app, client):
    from app.models import EarlyProcurementException

    project, _other, account = _setup()
    pid = project.id
    share_id = _unexcepted_share(app, client, project, account)
    user, _membership = _make_owner()
    url = f"/projects/{pid}/supplier-requests/{share_id}/early-exception"
    page = client.get(f"/projects/{pid}/supplier-requests").get_data(as_text=True)          # served while active, offers the form
    assert f"data-early-exception=\"{share_id}\"" in page
    before = EarlyProcurementException.query.count()
    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()

    fresh = client.get(f"/projects/{pid}/supplier-requests").get_data(as_text=True)
    root = lxml_html.fromstring(fresh)
    assert root.xpath(f"//form[@data-early-exception='{share_id}']") == []                  # a fresh closed page offers none
    assert root.xpath(f"//*[@data-project-closed-order='{share_id}']")

    stale = client.post(url, data=_exception_form(), follow_redirects=True)
    assert b"Reopen it" in stale.data
    db.session.expire_all()
    assert EarlyProcurementException.query.count() == before                                 # no new commitment record
    again = client.post(url, data=_exception_form(), follow_redirects=True)
    assert b"Reopen it" in again.data and EarlyProcurementException.query.count() == before

    reopen_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    ok = client.post(url, data=_exception_form(), follow_redirects=True)
    assert b"Early Procurement Exception #" in ok.data
    assert EarlyProcurementException.query.count() == before + 1
