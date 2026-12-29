"""PRE-M3-4 rehearsal on a DISPOSABLE synthetic database only. A material bought on a purchase order for a service call AND
entered by the technician as a Part is counted in the call's profit once: the posted receipt carries the cost, the technician's
Part carries the price. No separate ledger, no active-chain migration, nothing hosted. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import importlib.util
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import DatabaseError

from app import db
from app.models import Client
from app.models.organization import Organization
from app.models.project import Project
from app.models.service_job import ServiceJobEntry
from app.services import service_job as sj
from app.services import service_purchasing as SP
from app.services import service_receipt_profit as RP
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import create_membership, create_user
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
from tests.test_v2_pre_m3_3_service_purchasing_rehearsal import _material, _supplier, crew_as_field
from tests.test_v2_service_job_end_to_end import _call, _linked_worker

ROOT = Path(__file__).resolve().parents[1] / "migrations"
DAY = date(2026, 11, 2)
OTHER = "ORG-SYNTH-OTHER"


def _run(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "pre_m3" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with db.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()


def _po_on(owner, w, account, material, qty=10, price="12.50"):
    """A placed purchase order on the service call, via the PRE-M3-3 adapter (the revision must already be applied)."""
    t = SP.one_target(organization_id=ORG, service_work_order_id=w.id)
    rid, _ = SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=qty, uom="EA", note="30A breakers")
    sid, _ = SP.request_quote(t, user=owner, requirement_ids=[rid], supplier_account_id=account.id)
    SP.return_quote(sid, ORG, prices={1: price})
    SP.approve_quote(t, user=owner, share_id=sid)
    oid, _ = SP.place_order(t, user=owner, share_id=sid)
    return t, oid


def _second_call(owner, worker):
    """A second call for the same technician on another day (the first helper books 2 Nov 14:00)."""
    from datetime import datetime
    from app.models.company_admin import ClientLocation
    c = Client(organization_id=ORG, name="Second Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic 2", is_service=True)
    db.session.add(loc)
    db.session.commit()
    order = sw.create(ORG, user=owner, client_id=c.id, location_id=loc.id, summary="No cooling", assign_to=worker.id, start=datetime(2026, 11, 5, 14, 0))
    sw.technician_advance(ORG, order.id, user=worker, to_status="IN_PROGRESS")
    sw.set_pricing(ORG, order.id, user=owner, mode="TIME_MATERIALS")
    return order


def _snapshot(table):
    return sorted(tuple(r) for r in db.session.execute(sa.text(f"SELECT * FROM {table} ORDER BY id")).all())


def test_a_part_bought_on_a_po_and_entered_by_the_technician_is_counted_once_in_profit(app):
    owner = _owner()
    worker = _linked_worker(owner)
    account, material = _supplier(), _material()
    w = _call(owner, worker)
    # existing entries before the revision
    t1 = sj.add_time(ORG, w.id, user=worker, hours="2", work_date=DAY, submission_token="t1")
    breakers = sj.add_part(ORG, w.id, user=worker, description="Breaker 30A", quantity="4", submission_token="p1")
    nuts = sj.add_part(ORG, w.id, user=worker, description="Wire nuts", quantity="2", submission_token="p2")
    before = _snapshot("service_job_entries")
    with pytest.raises(SP.ServicePurchasingError, match="not switched on"):
        RP.approve_part(ORG, w.id, breakers.id, user=owner, unit_price="20", source="STOCK")
    assert RP.profit.__name__ == "profit" and sj.profit(ORG, w.id)["state"] == "NO_INVOICE"
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    _run("pre_m3_4_service_part_source")                                       # re-runnable
    assert RP.available() is True
    after = _snapshot("service_job_entries")
    assert [r[:len(before[0])] for r in after] == before or all(a[:len(b)] == b for a, b in zip(after, before))   # every old row kept
    assert all(r[-2:] == (None, None) for r in after)                          # and no part has a source yet
    projects = Project.query.count()
    t, po = _po_on(owner, w, account, material)

    # the old review path can no longer silently approve a part on a call that has a purchase order
    sw_before = db.session.execute(sa.text("SELECT status FROM service_job_entries WHERE id = :i"), {"i": breakers.id}).scalar()
    with pytest.raises(DatabaseError, match="Say where this part came from"):
        sj.review_entry(ORG, w.id, breakers.id, user=owner, approve=True, unit_cost="12.50", unit_price="20")
    db.session.rollback()
    assert db.session.execute(sa.text("SELECT status FROM service_job_entries WHERE id = :i"), {"i": breakers.id}).scalar() == sw_before == "SUBMITTED"

    # the office approves with the source: breakers were bought on the PO, wire nuts came from stock
    with pytest.raises(SP.ServicePurchasingError, match="Only the office"):
        RP.approve_part(ORG, w.id, breakers.id, user=crew_as_field(worker), unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    with pytest.raises(SP.ServicePurchasingError, match="Say where"):
        RP.approve_part(ORG, w.id, breakers.id, user=owner, unit_price="20", source="")
    with pytest.raises(SP.ServicePurchasingError, match="no purchase order"):
        RP.approve_part(ORG, w.id, nuts.id, user=owner, unit_price="5", source="STOCK", purchase_order_id=po)
    RP.approve_part(ORG, w.id, breakers.id, user=owner, unit_price="20", source="PURCHASE_ORDER", purchase_order_id=po)
    RP.approve_part(ORG, w.id, nuts.id, user=owner, unit_cost="3", unit_price="5", source="STOCK")
    sj.review_entry(ORG, w.id, t1.id, user=owner, approve=True)
    got = {e.id: e for e in sj.entries(ORG, w.id)}
    assert (got[breakers.id].status, got[breakers.id].unit_cost, got[breakers.id].unit_price) == ("APPROVED", D("0.00"), D("20.00"))
    assert (got[nuts.id].unit_cost, got[nuts.id].unit_price) == (D("3.00"), D("5.00"))
    # decided once
    with pytest.raises(DatabaseError, match="already decided"):
        db.session.execute(sa.text("UPDATE service_job_entries SET part_source = 'STOCK', purchase_order_id = NULL WHERE id = :i"), {"i": breakers.id})
    db.session.rollback()

    sw.technician_advance(ORG, w.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, w.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(w.id))
    inv = sj.create_invoice(ORG, w.id, user=owner, bill_rate="95", tax_percent="13")
    assert inv.subtotal == D("280.00")                                          # 2 h x 95 + 4 x 20 + 2 x 5

    # the order has arrived (4 of 10) but its cost is not posted yet: profit says so instead of showing cost-free breakers
    c1, _ = SP.confirm_delivery(t, user=crew_as_field(worker), order_id=po, received={1: 4}, client_uuid="aaaaaaaa-0000-0000-0000-000000000001")
    p = RP.profit(ORG, w.id)
    assert p["state"] == "INCOMPLETE" and p["gaps"][0]["reason"] == "RECEIPT_NOT_POSTED" and p["gaps"][0]["purchase_orders"] == [po]
    # posting the receipt: the 4 breakers cost 50.00 once (not 50.00 from the receipt AND 50.00 from the technician's entry)
    SP.post_received_cost(t, user=owner, confirmation_id=c1)
    SP.post_received_cost(t, user=owner, confirmation_id=c1)                    # replay posts nothing more
    p = RP.profit(ORG, w.id)
    assert (p["state"], p["labour_cost"], p["receipts_cost"], p["parts_cost"], p["total_cost"], p["profit"]) == \
           ("OK", D("62.50"), D("50.00"), D("56.00"), D("118.50"), D("161.50"))   # 50.00 received + 6.00 stock, once
    naive = D("62.50") + D("50.00") + D("50.00") + D("6.00")                      # what counting both records would have claimed
    assert p["total_cost"] != naive and naive - p["total_cost"] == D("50.00")
    # the rest arrives later: cost follows what was received, still once per delivery
    c2, _ = SP.confirm_delivery(t, user=owner, order_id=po, received={1: 6}, client_uuid="aaaaaaaa-0000-0000-0000-000000000002")
    SP.post_received_cost(t, user=owner, confirmation_id=c2)
    p = RP.profit(ORG, w.id)
    assert (p["receipts_cost"], p["parts_cost"], p["total_cost"], p["profit"]) == (D("125.00"), D("131.00"), D("193.50"), D("86.50"))
    assert SP.commitment_summary(t) == {"committed": D("125.00"), "posted": D("125.00"), "open_commitment": D("0.00")}
    # the existing profit function is unchanged and still reads the call by itself
    assert sj.profit(ORG, w.id)["parts_cost"] == D("131.00") == p["parts_cost"]     # one profit: the call's own is receipt-aware too (and RP.profit is it)
    assert Project.query.count() == projects                                    # no dummy project, no second ledger table
    assert not {r[0] for r in db.session.execute(sa.text("SELECT name FROM sqlite_master WHERE type = 'table'"))} & {"service_receipts", "service_job_costs"}


def test_a_call_without_a_purchase_order_is_costed_exactly_as_before_and_wrong_orders_are_refused(app):
    owner = _owner()
    worker = _linked_worker(owner)
    account, material = _supplier(), _material()
    plain = _call(owner, worker)
    part = sj.add_part(ORG, plain.id, user=worker, description="Fuse", quantity="3")
    other = _second_call(owner, worker)
    mine = sj.add_part(ORG, other.id, user=worker, description="Breaker", quantity="1")
    _run("pre_m3_3_service_purchasing")
    _run("pre_m3_4_service_part_source")
    sj.review_entry(ORG, plain.id, part.id, user=owner, approve=True, unit_cost="4", unit_price="9")   # no PO on this call: old path works
    assert sj.entry_or_error(ORG, plain.id, part.id).unit_cost == D("4.00")
    t, po = _po_on(owner, other, account, material)
    with pytest.raises(SP.ServicePurchasingError, match="on this service call"):                     # another call's PO
        RP.approve_part(ORG, plain.id, part.id, user=owner, unit_price="9", source="PURCHASE_ORDER", purchase_order_id=po)
    with pytest.raises(SP.ServicePurchasingError, match="on this service call"):
        RP.approve_part(ORG, other.id, mine.id, user=owner, unit_price="9", source="PURCHASE_ORDER", purchase_order_id=999999)
    # the database refuses the same mistakes written directly
    with pytest.raises(DatabaseError, match="not on this service call"):
        db.session.execute(sa.text("UPDATE service_job_entries SET part_source = 'PURCHASE_ORDER', purchase_order_id = :p WHERE id = :i"), {"p": po, "i": part.id})
    db.session.rollback()
    with pytest.raises(DatabaseError):                                                               # source and PO travel together
        db.session.execute(sa.text("UPDATE service_job_entries SET part_source = 'PURCHASE_ORDER' WHERE id = :i"), {"i": mine.id})
    db.session.rollback()
    with pytest.raises(DatabaseError):                                                               # only a part has a source
        db.session.execute(sa.text("UPDATE service_job_entries SET part_source = 'STOCK' WHERE id = :i"), {"i": sj.add_time(ORG, other.id, user=worker, hours="1").id})
    db.session.rollback()
    # another company cannot link or read this call's purchase order
    db.session.add(Organization(id=OTHER, legal_name="Other Synthetic Co", display_name="Other", currency="CAD", is_active=True))
    db.session.commit()
    stranger = create_user(email="stranger@example.invalid", password="pw-strange-synth", display_name="Stranger", is_active=True)
    create_membership(stranger, OTHER, is_active=True)
    db.session.commit()
    with pytest.raises(Exception):
        RP.approve_part(ORG, other.id, mine.id, user=stranger, unit_price="9", source="PURCHASE_ORDER", purchase_order_id=po)
    assert RP.profit(ORG, plain.id)["state"] == "NO_INVOICE"
    assert db.session.execute(sa.text("SELECT part_source FROM service_job_entries WHERE id = :i"), {"i": mine.id}).scalar() is None


def test_the_part_source_revision_is_not_in_the_migration_chain():
    versions = ROOT / "versions"
    assert not any("part_source" in p.name or "pre_m3" in p.name for p in versions.iterdir())
    assert (ROOT / "pre_m3" / "pre_m3_4_service_part_source.py").exists()
    assert any("s8e1f4a7b0d2" in p.read_text() for p in versions.glob("*.py"))
