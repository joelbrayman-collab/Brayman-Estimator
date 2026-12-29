"""Delivery and receipts on the service-call screens (isolated PRE-M3-3/4 schema on a DISPOSABLE synthetic database; nothing hosted, no
chain migration). One receipt-aware profit for summary, close-out and the call page; exact Decimal coverage; a stock part needs a typed
cost; every id, line and quantity posted is read strictly and a refusal changes nothing; the assigned technician confirms a delivery
from the phone form (no prices on it) and the office posts its cost from the call page, with double presses and partial receipts
carried through to profit. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args

from decimal import Decimal as D

import pytest
import sqlalchemy as sa
from lxml import html as lx

from app import db
from app.models.service_job import ServiceJobEntry
from app.services import service_job as sj
from app.services import service_purchasing as SP
from app.services import service_receipt_profit as RP
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _worker_user  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import _material, _supplier, crew_as_field
from tests.test_v2_pre_m3_4_service_part_source_rehearsal import _po_on, _run, _second_call
from tests.test_v2_service_job_end_to_end import _call, _linked_worker
from tests.test_v2_service_receipts_profit import U, _breaker_call, _receive, _review_form, _ready

TOKEN = "cccccccc-0000-0000-0000-{:012d}"


def _count(table="delivery_confirmations"):
    return db.session.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar()


def _status(entry_id):
    db.session.expire_all()
    return db.session.get(ServiceJobEntry, entry_id).status


def _get(client, path):
    _fresh()
    return client.get(path, follow_redirects=True)


def _post(client, path, data=None):
    _fresh()
    return client.post(path, data=data or {}, follow_redirects=True)


# ---- one profit ---------------------------------------------------------------------------------------------------------------

def test_summary_close_out_and_profit_are_one_receipt_aware_answer_never_80_with_no_cost(app):
    owner, worker, w, t, po = _breaker_call()
    _receive(t, owner, po, 1, 1)
    for money in (sj.profit(ORG, w.id), RP.profit(ORG, w.id), sj.summary(ORG, w.id)["money"]):
        assert money["state"] == "INCOMPLETE" and {"profit", "margin", "total_cost"}.isdisjoint(money)
    closed = sj.close_out(ORG, w.id, user=owner, accept_balance_owing=True)["money"]
    assert closed["state"] == "INCOMPLETE" and "profit" not in closed
    _receive(t, owner, po, 3, 2)
    for money in (sj.profit(ORG, w.id), RP.profit(ORG, w.id), sj.summary(ORG, w.id)["money"]):
        assert (money["state"], money["revenue"], money["total_cost"], money["profit"]) == ("OK", D("80.00"), D("50.00"), D("30.00"))
    assert sj.summary(ORG, w.id)["money"]["parts_cost"] == D("50.00")          # counted once, not 50 from the receipt and 50 from the entry


def test_coverage_adds_decimal_quantities_exactly_so_one_tenth_and_two_tenths_are_three_tenths(app):
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    owner = _owner()
    worker = _linked_worker(owner)
    account, material, w = _supplier(), _material(), _call(owner, worker)
    t, po = _po_on(owner, w, account, material, qty="0.3", price="10.00")
    a = sj.add_part(ORG, w.id, user=worker, description="Sealant", quantity="0.1", submission_token="a")
    b = sj.add_part(ORG, w.id, user=worker, description="Sealant", quantity="0.2", submission_token="b")
    RP.approve_part(ORG, w.id, a.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    RP.approve_part(ORG, w.id, b.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    cid, _ = SP.confirm_delivery(t, user=owner, order_id=po, received={1: "0.3"}, client_uuid=U.format(1))
    SP.post_received_cost(t, user=owner, confirmation_id=cid)
    c = RP.coverage(ORG, w.id)[0]
    assert c["used"] == D("0.3") == c["posted"] == c["confirmed"]
    sw.technician_advance(ORG, w.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, w.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(w.id))
    sj.create_invoice(ORG, w.id, user=owner, bill_rate="95", tax_percent="0")
    assert sj.profit(ORG, w.id)["state"] == "OK" and sj.profit(ORG, w.id)["total_cost"] == D("3.00")


# ---- the Office approve form ----------------------------------------------------------------------------------------------------

def _part_form(client, w, entry_id):
    return _review_form(lx.fromstring(_get(client, f"/service/{w.id}").data), entry_id)


def test_a_stock_part_needs_a_typed_valid_cost_and_every_malformed_press_changes_nothing(app, client):
    owner, worker, account, material, w = _ready()
    part = sj.add_part(ORG, w.id, user=worker, description="Wire nuts", quantity="2", submission_token="p1")
    login_office_user(client)
    action = _part_form(client, w, part.id).get("action")
    bad = [dict(part_source="STOCK", unit_price="5"),                                    # blank cost is not zero
           dict(part_source="STOCK", unit_cost="", unit_price="5"),
           dict(part_source="STOCK", unit_cost="abc", unit_price="5"),
           dict(part_source="STOCK", unit_cost="1e2", unit_price="5"),
           dict(part_source="STOCK", unit_cost="-1", unit_price="5"),
           dict(part_source="STOCK", unit_cost="3", unit_price=""),
           dict(part_source="STOCK", unit_cost=["3", "4"], unit_price="5"),
           dict(part_source="STOCK", unit_cost="3", unit_price=["5", "6"]),
           dict(part_source="STOCK", unit_cost="3", unit_price="5", purchase_order_ref="1:1")]
    for data in bad:
        r = _post(client, action, {"decision": "approve", **data})
        assert r.status_code == 200 and _status(part.id) == "SUBMITTED", data
    ok = _post(client, action, {"decision": "approve", "part_source": "STOCK", "unit_cost": "0", "unit_price": "5"})   # an explicit 0 is a cost
    assert _status(part.id) == "APPROVED"
    row = db.session.execute(sa.text("SELECT unit_cost, part_source FROM service_job_entries WHERE id = :i"), {"i": part.id}).one()
    assert (D(str(row[0])), row[1]) == (D("0"), "STOCK")


def test_a_malformed_or_huge_purchase_order_reference_is_refused_with_no_write_then_the_corrected_press_works(app, client):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker", quantity="4", submission_token="p1")
    login_office_user(client)
    action = _part_form(client, w, part.id).get("action")
    for ref in (f"{po}:invalid", "invalid", f"{'9' * 24}:1", f"{po}:{'9' * 24}", f"{po}:", ":1", f"{po}:1:2", f"{po} :1", f"-{po}:1", f"{po}:0", "0:1"):
        r = _post(client, action, {"decision": "approve", "unit_price": "20", "part_source": "PURCHASE_ORDER", "purchase_order_ref": ref})
        assert r.status_code == 200 and _status(part.id) == "SUBMITTED", ref
    for refs in ([f"{po}:1", f"{po}:2"],):
        r = _post(client, action, {"decision": "approve", "unit_price": "20", "part_source": "PURCHASE_ORDER", "purchase_order_ref": refs})
        assert _status(part.id) == "SUBMITTED"
    _post(client, action, {"decision": "approve", "unit_price": "20", "part_source": "PURCHASE_ORDER", "purchase_order_ref": f"{po}:1"})
    assert _status(part.id) == "APPROVED"


# ---- the confirmation id and the input ----------------------------------------------------------------------------------------------

def test_delivery_input_that_repeats_adds_or_conflicts_is_refused_whole_and_an_exact_retry_is_safe(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    for received in ({1: 1, 2: 1}, {1: 1, "1": 2}, {1: 1, "1 ": 1}, {"x": 1}, {}, {1: "abc"}, {1: "NaN"}, {1: "1e1"}, {1: "-1"}, {1: "1.0005"},
                     {1: "1,5"}, {1: "9" * 30}, {0: 1}, {"٣": 1}):
        with pytest.raises(SP.ServicePurchasingError):
            SP.confirm_delivery(t, user=owner, order_id=po, received=received, client_uuid=TOKEN.format(1))
        assert _count() == 0, received
    c1, made = SP.confirm_delivery(t, user=owner, order_id=po, received={1: 1}, client_uuid=TOKEN.format(1), note="  truck 1  ")
    assert made
    assert SP.confirm_delivery(t, user=owner, order_id=po, received={"1": "1.000"}, client_uuid=TOKEN.format(1), note="truck 1") == (c1, False)
    for kwargs in (dict(received={1: 1}, note="truck 2"), dict(received={1: 1}, note=""), dict(received={1: 2}, note="truck 1")):
        with pytest.raises(SP.ServicePurchasingError, match="different delivery"):
            SP.confirm_delivery(t, user=owner, order_id=po, client_uuid=TOKEN.format(1), **kwargs)
    assert _count() == 1


def test_a_confirmation_id_is_never_shortened_to_match_an_older_one_and_bad_ids_and_orders_are_refused(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    base = "d" * 36
    c1, _ = SP.confirm_delivery(t, user=owner, order_id=po, received={1: 1}, client_uuid=base)
    for bad in (base + "e", base + "e" * 40, "has space", "semi;colon", "é" * 10, "", "   "):
        with pytest.raises(SP.ServicePurchasingError):
            SP.confirm_delivery(t, user=owner, order_id=po, received={1: 2}, client_uuid=bad)
    for bad_order in ("9" * 24, "abc", "-1", 0, "1;2", None):
        with pytest.raises(SP.ServicePurchasingError):
            SP.confirm_delivery(t, user=owner, order_id=bad_order, received={1: 1}, client_uuid=TOKEN.format(2))
    for bad_conf in ("9" * 24, "abc", 0, None, "-3"):
        with pytest.raises(SP.ServicePurchasingError):
            SP.post_received_cost(t, user=owner, confirmation_id=bad_conf)
    assert _count() == 1 and SP.received_by_line(po) == {1: D("1")}


# ---- the Field phone form and the Office posting form ------------------------------------------------------------------------------

def _field_client(app, worker):
    crew_as_field(worker)
    c = app.test_client()
    _fresh()
    assert c.post("/login", data={"email": worker.email, "password": "pw-crew-a"}).status_code == 302
    return c


def _delivery_form(page, number=None):
    forms = [f for f in page.xpath("//form[@data-service-delivery]")]
    return forms[0] if forms else None


def _served(form):
    return {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@type='hidden']") if el.get("name") not in ("csrf_token",)}


def _open_call(qty="4", on_po=10):
    """A call still under way (so it is on the technician's phone) with a purchase order and four breakers approved against it."""
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=on_po, price="12.50")
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity=qty, submission_token="p1")
    RP.approve_part(ORG, w.id, part.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    return owner, worker, w, t, po


def _invoice(owner, worker, w):
    sw.technician_advance(ORG, w.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, w.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(w.id))
    sj.create_invoice(ORG, w.id, user=owner, bill_rate="95", tax_percent="0")


def test_the_assigned_technician_confirms_partial_deliveries_on_the_phone_form_and_the_office_posts_them_through_to_profit(app, client):
    owner, worker, w, t, po = _open_call()
    field = _field_client(app, worker)
    page = lx.fromstring(_get(field, "/field/today").data)
    form = _delivery_form(page)
    assert form is not None and form.get("action") == f"/field/service/{w.id}/delivery/{po}"
    text = " ".join(page.xpath("//*[@data-field-service-calls]")[0].itertext())
    assert "12.50" not in text and "$" not in text and "total" not in text.lower()          # Field wall: quantities, never a price or cost
    assert "(10 still to come)" in text
    served = _served(form)
    assert len(served["client_uuid"]) >= 20
    _post(field, form.get("action"), {**served, "received_1": "1", "note": "first truck"})
    r2 = _post(field, form.get("action"), {**served, "received_1": "1", "note": "first truck"})          # a double press is one confirmation
    assert _count() == 1 and b"already confirmed" in r2.data
    r3 = _post(field, form.get("action"), {**served, "received_1": "2", "note": "first truck"})          # the same id with other quantities
    assert _count() == 1 and b"different delivery" in r3.data
    fresh = _served(_delivery_form(lx.fromstring(_get(field, "/field/today").data)))
    for bad in ({"received_1": "abc"}, {"received_1": "1", "received_2": "1"}, {"received_1": "1e1"}, {"received_9": "1"},
                {"received_1": ["1", "2"]}, {"received_1": "1", "client_uuid": [fresh["client_uuid"], "x"]}, {"received_1": ""}):
        _post(field, form.get("action"), {**fresh, **bad})
        assert _count() == 1, bad
    _post(field, form.get("action"), {**fresh, "received_1": "3"})                                       # the rest arrives later
    assert _count() == 2 and SP.received_by_line(po) == {1: D("4")}
    _invoice(owner, worker, w)
    money = sj.profit(ORG, w.id)
    assert money["state"] == "INCOMPLETE" and money["gaps"][0]["reason"] == "RECEIPT_NOT_POSTED"
    login_office_user(client)
    page = lx.fromstring(_get(client, f"/service/{w.id}").data)
    assert [r.get("data-receipt-posted") for r in page.xpath("//*[@data-receipt]")] == ["no", "no"]
    forms = page.xpath("//form[contains(@action,'/deliveries/')]")
    assert len(forms) == 2
    _post(client, forms[0].get("action"))                                                                 # one posted, one not: still no profit
    assert sj.profit(ORG, w.id)["state"] == "INCOMPLETE" and "profit" not in sj.profit(ORG, w.id)
    for f in forms:
        _post(client, f.get("action"))
        again = _post(client, f.get("action"))
        assert b"already posted" in again.data
    assert _count("project_direct_cost_actuals") == 2
    money = sj.profit(ORG, w.id)
    assert (money["state"], money["total_cost"], money["profit"]) == ("OK", D("50.00"), D("30.00"))
    page = lx.fromstring(_get(client, f"/service/{w.id}").data)
    assert [r.get("data-receipt-posted") for r in page.xpath("//*[@data-receipt]")] == ["yes", "yes"]
    assert not page.xpath("//form[contains(@action,'/deliveries/')]")


def test_another_technician_and_a_receipt_of_another_call_cannot_confirm_or_post(app, client):
    owner, worker, w, t, po = _open_call()
    field = _field_client(app, worker)
    served = _served(_delivery_form(lx.fromstring(_get(field, "/field/today").data)))
    other = crew_as_field(_worker_user(email="crew-b@example.com"))
    bcl = app.test_client()
    _fresh()
    assert bcl.post("/login", data={"email": other.email, "password": "pw-crew-a"}).status_code == 302
    assert _delivery_form(lx.fromstring(_get(bcl, "/field/today").data)) is None
    assert _post(bcl, f"/field/service/{w.id}/delivery/{po}", {**served, "received_1": "1"}).status_code == 404
    assert _count() == 0
    assert _post(field, f"/field/service/{w.id}/delivery/{po + 50}", {**served, "received_1": "1"}).status_code == 200 and _count() == 0
    _post(field, f"/field/service/{w.id}/delivery/{po}", {**served, "received_1": "4"})
    cid = db.session.execute(sa.text("SELECT id FROM delivery_confirmations")).scalar()
    _post(field, f"/service/{w.id}/deliveries/{cid}/post")                                                 # the crew cannot post cost
    assert _count("project_direct_cost_actuals") == 0
    second = _second_call(owner, worker)
    t2, po2 = _po_on(owner, second, _supplier(code="SYN-S2"), _material(code="SYN-B2"), qty=5, price="3.00")
    c2, _ = SP.confirm_delivery(t2, user=owner, order_id=po2, received={1: 5}, client_uuid=TOKEN.format(7))
    login_office_user(client)
    r = _post(client, f"/service/{w.id}/deliveries/{c2}/post")                                             # another call's receipt through this call
    assert _count("project_direct_cost_actuals") == 0
    _post(client, f"/service/{w.id}/deliveries/{'9' * 24}/post")
    assert _count("project_direct_cost_actuals") == 0


def test_without_the_isolated_schema_the_phone_and_office_screens_serve_no_delivery_forms(app, client):
    owner = _owner()
    worker = _linked_worker(owner)
    w = _call(owner, worker)
    field = _field_client(app, worker)
    assert _delivery_form(lx.fromstring(_get(field, "/field/today").data)) is None
    assert _post(field, f"/field/service/{w.id}/delivery/1", {"client_uuid": TOKEN.format(1), "received_1": "1"}).status_code == 404
    login_office_user(client)
    page = lx.fromstring(_get(client, f"/service/{w.id}").data)
    assert not page.xpath("//*[@data-receipts]") and client.post(f"/service/{w.id}/deliveries/1/post").status_code == 404
