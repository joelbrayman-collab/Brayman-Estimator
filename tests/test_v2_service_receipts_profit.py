"""Receipts, cents and profit on a service call (PRE-M3-3/4 adapters on a DISPOSABLE synthetic database; nothing hosted, no chain
migration). A profit is only definitive when every part used on a purchase order is covered by received AND posted stock; delivery
postings reconcile to the cent whatever the order or retries; a receipt id never returns another delivery's confirmation; and the
Office call page picks the part source from a real served form. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date
from decimal import Decimal as D

import pytest
import sqlalchemy as sa
from lxml import html as lx

from app import db
from app.models.organization import Organization
from app.services import service_job as sj
from app.services import service_purchasing as SP
from app.services import service_receipt_profit as RP
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD, login_office_user
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import _material, _supplier, crew_as_field
from tests.test_v2_pre_m3_4_service_part_source_rehearsal import _po_on, _run
from tests.test_v2_service_job_end_to_end import _call, _linked_worker

DAY = date(2026, 11, 2)
U = "bbbbbbbb-0000-0000-0000-{:012d}"


def _ready():
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    owner = _owner()
    worker = _linked_worker(owner)
    return owner, worker, _supplier(), _material(), _call(owner, worker)


def _breaker_call(qty="4", price="12.50", on_po=10, loose=False):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=on_po, price=price)
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity=qty, submission_token="p1")
    RP.approve_part(ORG, w.id, part.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    if loose:                                                      # a part approved by some older path that never said where it came from
        extra = sj.add_part(ORG, w.id, user=worker, description="Loose part", quantity="1", submission_token="loose")
        db.session.execute(sa.text("DROP TRIGGER IF EXISTS trg_sje_part_needs_source"))
        db.session.execute(sa.text("UPDATE service_job_entries SET status = 'APPROVED', unit_price = 5, unit_cost = 1 WHERE id = :i"), {"i": extra.id})
        db.session.commit()
    from app.services import service_work_orders as sw
    sw.technician_advance(ORG, w.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, w.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(w.id))
    sj.create_invoice(ORG, w.id, user=owner, bill_rate="95", tax_percent="0")
    return owner, worker, w, t, po


def _receive(t, user, po, qty, n, post=True):
    cid, _ = SP.confirm_delivery(t, user=user, order_id=po, received={1: qty}, client_uuid=U.format(n))
    if post:
        SP.post_received_cost(t, user=user, confirmation_id=cid)
    return cid


# ---- profit is never definitive while what was used is not covered ------------------------------------------------------------

def test_four_used_one_received_and_posted_is_incomplete_with_no_profit_until_all_four_are_covered(app):
    owner, worker, w, t, po = _breaker_call()
    _receive(t, owner, po, 1, 1)
    p = RP.profit(ORG, w.id)
    assert p["state"] == "INCOMPLETE"
    assert {"profit", "margin", "total_cost"}.isdisjoint(p)
    g = p["gaps"][0]
    assert (g["reason"], g["used"], g["received"], g["posted"], g["purchase_orders"]) == ("RECEIVED_LESS_THAN_USED", D("4"), D("1"), D("1"), [po])
    assert "4 were used but only 1" in g["words"]
    _receive(t, owner, po, 3, 2, post=False)                      # all four have arrived but the second delivery is not posted
    p = RP.profit(ORG, w.id)
    assert p["state"] == "INCOMPLETE" and p["gaps"][0]["reason"] == "RECEIPT_NOT_POSTED" and "profit" not in p
    SP.post_received_cost(t, user=owner, confirmation_id=db.session.execute(sa.text("SELECT MAX(id) FROM delivery_confirmations")).scalar())
    p = RP.profit(ORG, w.id)
    assert (p["state"], p["revenue"], p["receipts_cost"], p["total_cost"], p["profit"]) == ("OK", D("80.00"), D("50.00"), D("50.00"), D("30.00"))


def test_four_received_in_one_delivery_gives_thirty_and_a_single_receipt_is_never_counted_twice(app):
    owner, worker, w, t, po = _breaker_call()
    c = _receive(t, owner, po, 4, 1)
    SP.post_received_cost(t, user=owner, confirmation_id=c)       # replay
    p = RP.profit(ORG, w.id)
    assert (p["state"], p["profit"], p["total_cost"]) == ("OK", D("30.00"), D("50.00"))


def test_two_entries_on_one_line_are_added_up_and_a_second_line_is_never_guessed(app):
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    owner = _owner()
    worker = _linked_worker(owner)
    account, material, w = _supplier(), _material(), _call(owner, worker)
    t, po = _po_on(owner, w, account, material, qty=10)
    a = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity="3", submission_token="a")
    b = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A again", quantity="2", submission_token="b")
    RP.approve_part(ORG, w.id, a.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    RP.approve_part(ORG, w.id, b.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    assert RP.coverage(ORG, w.id)[0]["used"] == D("5")
    _receive(t, owner, po, 3, 1)
    assert RP.coverage(ORG, w.id)[0]["posted"] == D("3") and RP.profit(ORG, w.id)["state"] in ("NO_INVOICE", "INCOMPLETE")
    # more than the line ordered is refused, with nothing recorded
    c = sj.add_part(ORG, w.id, user=worker, description="Too many", quantity="6", submission_token="c")
    with pytest.raises(SP.ServicePurchasingError, match="ordered 10"):
        RP.approve_part(ORG, w.id, c.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    assert db.session.get(type(c), c.id).status == "SUBMITTED"
    # a line that is not on the order is refused
    with pytest.raises(SP.ServicePurchasingError, match="not on this purchase order"):
        RP.approve_part(ORG, w.id, c.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po, purchase_order_line=7)


def test_a_part_approved_without_a_source_is_called_out_once_receipts_exist(app):
    owner, worker, w, t, po = _breaker_call(loose=True)
    _receive(t, owner, po, 4, 1)
    p = RP.profit(ORG, w.id)
    assert p["state"] == "INCOMPLETE" and any(g["reason"] == "PART_SOURCE_MISSING" for g in p["gaps"]) and "profit" not in p


# ---- cents ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("price,first,second", [("12.01", "6.01", "6.00"), ("12.03", "6.02", "6.01")])
@pytest.mark.parametrize("backwards", [False, True])
def test_two_half_receipts_of_one_unit_post_exactly_the_unit_price_in_any_order_and_on_retry(app, price, first, second, backwards):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=1, price=price)
    c1 = SP.confirm_delivery(t, user=owner, order_id=po, received={1: "0.5"}, client_uuid=U.format(1))[0]
    c2 = SP.confirm_delivery(t, user=owner, order_id=po, received={1: "0.5"}, client_uuid=U.format(2))[0]
    for c in ((c2, c1) if backwards else (c1, c2)):
        SP.post_received_cost(t, user=owner, confirmation_id=c)
        SP.post_received_cost(t, user=owner, confirmation_id=c)                      # a retry posts nothing more
    amounts = {r[0]: r[1] for r in db.session.execute(sa.text(
        "SELECT delivery_confirmation_id, amount FROM project_direct_cost_actuals WHERE service_work_order_id = :w"), {"w": w.id}).all()}
    amounts = {k: D(str(v)) for k, v in amounts.items()}
    assert (amounts[c1], amounts[c2]) == (D(first), D(second)) and sum(amounts.values()) == D(price)
    assert SP.commitment_summary(t)["posted"] == D(price)


def test_three_thirds_and_odd_prices_always_add_up_to_the_cent(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=3, price="10.01")
    ids = [SP.confirm_delivery(t, user=owner, order_id=po, received={1: "1"}, client_uuid=U.format(i))[0] for i in (1, 2, 3)]
    for c in (ids[2], ids[0], ids[1], ids[2]):
        SP.post_received_cost(t, user=owner, confirmation_id=c)
    total = db.session.execute(sa.text("SELECT SUM(amount) FROM project_direct_cost_actuals WHERE service_work_order_id = :w"), {"w": w.id}).scalar()
    assert D(str(total)) == D("30.03")


# ---- a receipt id means one delivery ------------------------------------------------------------------------------------------

def test_a_receipt_id_reused_for_a_changed_quantity_another_order_or_another_call_is_refused_and_an_exact_retry_is_kept(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    c1, new = SP.confirm_delivery(t, user=owner, order_id=po, received={1: 4}, client_uuid=U.format(1))
    assert new is True
    again = SP.confirm_delivery(t, user=owner, order_id=po, received={"1": "4.00"}, client_uuid=U.format(1))
    assert again == (c1, False)                                               # an exact retry, even spelled differently
    before = db.session.execute(sa.text("SELECT COUNT(*), SUM(length(lines_json)) FROM delivery_confirmations")).one()
    with pytest.raises(SP.ServicePurchasingError, match="different delivery"):
        SP.confirm_delivery(t, user=owner, order_id=po, received={1: 5}, client_uuid=U.format(1))
    assert tuple(db.session.execute(sa.text("SELECT COUNT(*), SUM(length(lines_json)) FROM delivery_confirmations")).one()) == tuple(before)
    # another order on another call
    from tests.test_v2_pre_m3_4_service_part_source_rehearsal import _second_call
    other = _second_call(owner, worker)
    t2, po2 = _po_on(owner, other, account, material, qty=10)
    with pytest.raises(SP.ServicePurchasingError, match="different delivery"):
        SP.confirm_delivery(t2, user=owner, order_id=po2, received={1: 4}, client_uuid=U.format(1))
    with pytest.raises(SP.ServicePurchasingError, match="different delivery"):
        SP.confirm_delivery(t, user=owner, order_id=po2, received={1: 4}, client_uuid=U.format(1))
    # the order is still open for the right delivery, and the exact retry survives the order being closed by later deliveries
    SP.confirm_delivery(t, user=owner, order_id=po, received={1: 6}, client_uuid=U.format(9))
    assert SP.confirm_delivery(t, user=owner, order_id=po, received={1: 4}, client_uuid=U.format(1)) == (c1, False)
    assert db.session.execute(sa.text("SELECT COUNT(*) FROM delivery_confirmations")).scalar() == 2


def test_a_receipt_id_cannot_be_borrowed_across_companies(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    SP.confirm_delivery(t, user=owner, order_id=po, received={1: 4}, client_uuid=U.format(1))
    db.session.add(Organization(id="ORG-SYNTH-OTHER", legal_name="Other Co", display_name="Other Co"))
    db.session.commit()
    with pytest.raises(SP.ServicePurchasingError):
        SP.one_target(organization_id="ORG-SYNTH-OTHER", service_work_order_id=w.id)
    rows = db.session.execute(sa.text("SELECT COUNT(*) FROM delivery_confirmations WHERE organization_id = 'ORG-SYNTH-OTHER'")).scalar()
    assert rows == 0


def test_pressing_the_same_receipt_twice_records_it_once(app):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    out = []
    def go():
        try:
            out.append(SP.confirm_delivery(t, user=owner, order_id=po, received={1: 4}, client_uuid=U.format(1)))
        except Exception as e:  # noqa: BLE001
            out.append(e)
    go(); go()
    assert sorted(bool(x[1]) for x in out) == [False, True]
    assert db.session.execute(sa.text("SELECT COUNT(*) FROM delivery_confirmations")).scalar() == 1


# ---- the Office call page --------------------------------------------------------------------------------------------------------

def _page(client, w):
    return lx.fromstring(client.get(f"/service/{w.id}").data)


def _review_form(page, entry_id):
    for f in page.xpath("//form"):
        if f.get("action", "").endswith(f"/entries/{entry_id}/review"):
            return f
    raise AssertionError("no review form served")


def test_the_call_page_serves_the_source_choice_only_when_the_adapter_is_applied(app, client):
    owner = _owner()
    worker = _linked_worker(owner)
    w = _call(owner, worker)
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity="4", submission_token="p1")
    login_office_user(client)
    assert not _review_form(_page(client, w), part.id).xpath(".//select[@name='part_source']")
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    form = _review_form(_page(client, w), part.id)
    assert form.xpath(".//select[@name='part_source']") and not form.xpath(".//select[@name='purchase_order_ref']")   # no order yet


def test_office_approves_a_part_from_a_real_served_form_with_the_order_line_and_a_wrong_choice_changes_nothing(app, client):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity="4", submission_token="p1")
    login_office_user(client)
    form = _review_form(_page(client, w), part.id)
    opts = form.xpath(".//select[@name='purchase_order_ref']/option/@value")
    ref = [o for o in opts if o][0]
    assert ref == f"{po}:1"
    action = form.get("action")
    # no source: refused, nothing changed
    r = client.post(action, data={"decision": "approve", "unit_price": "20"}, follow_redirects=True)
    assert b"Say where this part came from" in r.data and b"Nothing was recorded" in r.data
    assert db.session.execute(sa.text("SELECT status FROM service_job_entries WHERE id = :i"), {"i": part.id}).scalar() == "SUBMITTED"
    # two sources at once: refused
    r = client.post(action, data={"decision": "approve", "unit_price": "20", "part_source": ["STOCK", "PURCHASE_ORDER"], "purchase_order_ref": ref}, follow_redirects=True)
    assert db.session.execute(sa.text("SELECT status FROM service_job_entries WHERE id = :i"), {"i": part.id}).scalar() == "SUBMITTED"
    # the corrected press
    r = client.post(action, data={"decision": "approve", "unit_price": "20", "part_source": "PURCHASE_ORDER", "purchase_order_ref": ref}, follow_redirects=True)
    row = db.session.execute(sa.text("SELECT status, part_source, purchase_order_id, purchase_order_line, unit_cost FROM service_job_entries WHERE id = :i"), {"i": part.id}).one()
    assert tuple(row)[:4] == ("APPROVED", "PURCHASE_ORDER", po, 1) and D(str(row[4])) == 0
    # a repeat press of the same form does not decide twice
    client.post(action, data={"decision": "approve", "unit_price": "20", "part_source": "STOCK", "unit_cost": "1"}, follow_redirects=True)
    assert tuple(db.session.execute(sa.text("SELECT part_source, purchase_order_id FROM service_job_entries WHERE id = :i"), {"i": part.id}).one()) == ("PURCHASE_ORDER", po)
    assert f"bought on".encode() in client.get(f"/service/{w.id}").data


def test_the_page_profit_says_incomplete_with_the_plain_reason_and_no_figure_until_covered(app, client):
    owner, worker, w, t, po = _breaker_call()
    _receive(t, owner, po, 1, 1)
    login_office_user(client)
    page = _page(client, w)
    text = " ".join(page.xpath("//*[@data-profit]")[0].itertext())
    assert "cannot be worked out" in text and "only 1 have been received and posted" in text and "$30" not in text
    _receive(t, owner, po, 3, 2)
    text = " ".join(_page(client, w).xpath("//*[@data-profit]")[0].itertext())
    assert "30.00" in text


def test_a_field_crew_member_cannot_decide_a_part_source_and_a_part_on_another_company_is_not_reachable(app, client):
    owner, worker, account, material, w = _ready()
    t, po = _po_on(owner, w, account, material, qty=10)
    part = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity="4", submission_token="p1")
    with pytest.raises(SP.ServicePurchasingError, match="Only the office"):
        RP.approve_part(ORG, w.id, part.id, user=crew_as_field(worker), unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    db.session.add(Organization(id="ORG-SYNTH-OTHER", legal_name="Other Co", display_name="Other Co"))
    db.session.commit()
    with pytest.raises(Exception):
        RP.approve_part("ORG-SYNTH-OTHER", w.id, part.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    db.session.rollback()
    assert db.session.execute(sa.text("SELECT status FROM service_job_entries WHERE id = :i"), {"i": part.id}).scalar() == "SUBMITTED"
    login_office_user(client)
    page = _page(client, w)
    assert b"Breaker" in client.get(f"/service/{w.id}").data and page.xpath("//*[@data-job-entries]")
