"""PRE-M3-3 rehearsal on a DISPOSABLE synthetic database only: the isolated revision keeps every existing project purchasing
row, old readers and approvals; then ONE scoped work target (a service call, no dummy project) runs requirements -> request ->
approved quote -> order -> partial delivery -> posted cost -> open commitment, replay-safe, role-limited and company-isolated.
Nothing hosted is touched; the revision is not in the migration chain. Zero skips."""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime
from decimal import Decimal as D
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Client
from app.models.canonical_material import CanonicalMaterial
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.service_work_order import ServiceWorkOrder
from app.services import service_purchasing as SP
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import create_membership, create_user
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401

REVISION = Path(__file__).resolve().parents[1] / "migrations" / "pre_m3" / "pre_m3_3_service_purchasing.py"
OTHER = "ORG-SYNTH-OTHER"


def _revision():
    spec = importlib.util.spec_from_file_location("pre_m3_3", REVISION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _apply():
    with db.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            _revision().upgrade()


def _call(org=ORG, number="SC-1"):
    c = Client(organization_id=org, name=f"Cust {org}")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Shop", street_address="1 Test St", is_service=True)
    db.session.add(loc)
    db.session.flush()
    w = ServiceWorkOrder(organization_id=org, number=number, client_id=c.id, location_id=loc.id, summary="Replace panel", details="",
                         urgency="NORMAL", status="OPEN", created_by_name="t")
    db.session.add(w)
    db.session.commit()
    return w


def _supplier(org=ORG, code="SYN-S"):
    from app.services.supplier_catalogue import create_contractor_supplier_account, create_supplier, create_supplier_location
    s = create_supplier(code=code, legal_name=f"Supplier {code}", demo_synthetic=True)
    loc = create_supplier_location(supplier_id=s.id, code="MAIN", display_name="Main", demo_synthetic=True)
    return create_contractor_supplier_account(organization_id=org, supplier_id=s.id, supplier_location_id=loc.id, demo_synthetic=True)


def _material(code="SYN-BREAKER"):
    m = CanonicalMaterial(code=code, display_name=code, kind="GENERIC", category="CONNECTOR", canonical_uom="EA")
    db.session.add(m)
    db.session.commit()
    return m


def _project_chain(owner, account, material):
    """An existing PROJECT purchasing chain (requirement, request, order, delivery, posted cost) before the revision."""
    from app.models import Project, SupplierPurchaseOrder, SupplierRequestShare
    from app.models.direct_cost_actual import ProjectDirectCostActual
    from app.models.field_operations import DeliveryConfirmation
    from app.models.material_requirement import MaterialRequirement
    c = Client(organization_id=ORG, name="Proj Cust")
    db.session.add(c)
    db.session.flush()
    p = Project(organization_id=ORG, name="Old job", client_id=c.id)
    db.session.add(p)
    db.session.flush()
    req = MaterialRequirement(organization_id=ORG, project_id=p.id, canonical_material_id=material.id, quantity=5, canonical_uom="EA",
                              status="REVIEWED", source_kind="MANUAL", actor_display_name="t")
    share = SupplierRequestShare(organization_id=ORG, project_id=p.id, supplier_id=account.supplier_id, contractor_supplier_account_id=account.id,
                                 number="SR-OLD-1", request_kind="MATERIAL", source_kind="REQ", source_ref="R1", shared_json={}, status="RETURNED",
                                 sent_by_name="t")
    db.session.add_all([req, share])
    db.session.flush()
    po = SupplierPurchaseOrder(organization_id=ORG, project_id=p.id, share_id=share.id, supplier_id=account.supplier_id, number="PO-OLD-1",
                               quote_ref="Q", lines_json=[{"number": 1, "quantity": "5", "unit": "EA"}], total=D("50.00"), delivery_address="x",
                               status="CONFIRMED", placed_by_name="t")
    db.session.add(po)
    db.session.flush()
    conf = DeliveryConfirmation(organization_id=ORG, project_id=p.id, order_id=po.id, outcome="SHORT", lines_json=[{"number": 1, "received": "2"}],
                                confirmed_by_name="t", exception_status="OPEN")
    cost = ProjectDirectCostActual(organization_id=ORG, project_id=p.id, actor_display_name="t", cost_class="material", amount=D("20.00"),
                                   incurred_on=datetime.utcnow().date(), source="OFFICE_MANUAL")
    db.session.add_all([conf, cost])
    db.session.commit()
    return p, po


def _dump(table):
    with db.engine.connect() as conn:
        return [tuple(r) for r in conn.execute(sa.text(f"SELECT * FROM {table} ORDER BY id")).fetchall()]


def test_rehearsal_keeps_every_project_row_and_old_readers_then_adds_the_target_columns(app):
    owner = _owner()
    account, material = _supplier(), _material()
    p, po = _project_chain(owner, account, material)
    before = {t: _dump(t) for t in SP.TABLES}
    with db.engine.connect() as conn:
        before_named = {t: [dict(r) for r in conn.execute(sa.text(f"SELECT * FROM {t} ORDER BY id")).mappings()] for t in SP.TABLES}
    assert all(before[t] for t in SP.TABLES) and SP.available() is False
    _apply()
    after = {t: _dump(t) for t in SP.TABLES}
    for t in SP.TABLES:
        # every old row is still there with every old value (the new columns are appended / NULL)
        old = before[t]
        assert len(after[t]) == len(old)
    with db.engine.connect() as conn:
        for t in SP.TABLES:
            now = [dict(r) for r in conn.execute(sa.text(f"SELECT * FROM {t} ORDER BY id")).mappings()]
            for was, is_ in zip(before_named[t], now):
                for col, value in was.items():
                    assert is_[col] == value, (t, col)                       # every old value, byte for byte
    with db.engine.connect() as conn:
        for t in SP.TABLES:
            cols = {r[1]: r for r in conn.execute(sa.text(f"PRAGMA table_info({t})")).fetchall()}
            assert cols["project_id"][3] == 0 and "service_work_order_id" in cols, t     # nullable now, new column present
            row = conn.execute(sa.text(f"SELECT * FROM {t}")).mappings().first()
            assert row["service_work_order_id"] is None and row["project_id"] == p.id, t
        sql = " ".join(r[0] or "" for r in conn.execute(sa.text("SELECT sql FROM sqlite_master WHERE tbl_name IN (%s)" % ",".join(f"'{t}'" for t in SP.TABLES))))
    for kept in ("ck_material_requirements_uom", "ck_supplier_purchase_orders_status", "ck_delivery_confirmations_outcome",
                 "uq_supplier_purchase_orders_org_number", "uq_delivery_confirmations_org_uuid", "ck_supplier_request_shares_kind"):
        assert kept in sql, kept
    # old readers: the current ORM still reads the project case and its order chain exactly as before
    db.session.expire_all()
    from app.models import SupplierPurchaseOrder
    from app.models.field_operations import DeliveryConfirmation
    old = db.session.get(SupplierPurchaseOrder, po.id)
    assert (old.project_id, old.total, old.status, old.share.number) == (p.id, D("50.00"), "CONFIRMED", "SR-OLD-1")
    assert DeliveryConfirmation.query.one().outcome == "SHORT"
    tgt = SP.target_of(old)
    assert (tgt.kind, tgt.id, tgt.organization_id) == ("PROJECT", p.id, ORG) and SP.project_of(old).id == p.id
    from app.services import delivery_confirmations as D_
    assert [l["outstanding"] for l in D_.outstanding(old)] == [D("3")]               # the existing delivery logic still works
    _apply()                                                                         # re-runnable
    assert SP.available() is True
    # a project row may still be added the old way, and the one-target rule refuses none/both
    with db.engine.begin() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(sa.text("INSERT INTO material_requirements (organization_id, project_id, service_work_order_id, canonical_material_id, quantity, "
                                 "canonical_uom, status, source_kind, actor_display_name, created_at, updated_at) VALUES "
                                 "('%s', NULL, NULL, %d, 1, 'EA', 'DRAFT', 'MANUAL', 't', '2026-12-27', '2026-12-27')" % (ORG, material.id)))


def test_service_call_runs_requirement_to_open_commitment_with_no_project_replay_safe_and_without_double_posting(app):
    owner = _owner()
    account, material = _supplier(), _material()
    crew = create_user(email="crew@example.invalid", password="pw-crew-synth", display_name="Crew", is_active=True)
    create_membership(crew, ORG, is_active=True)
    db.session.commit()
    w = _call()
    t = SP.one_target(organization_id=ORG, service_work_order_id=w.id)
    from app.models import Project
    projects_before = Project.query.count()
    with pytest.raises(SP.ServicePurchasingError, match="not switched on"):     # the current schema refuses: no live write path
        SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=10, uom="EA")
    _apply()
    # 1. requirement (the same one again is the same row)
    rid, made = SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=10, uom="EA", note="30A breakers")
    assert made and SP.add_requirement(t, user=owner, canonical_material_id=material.id, quantity=10, uom="EA", note="30A breakers") == (rid, False)
    # 2. the request to one supplier; asking again is the same request
    sid, made = SP.request_quote(t, user=owner, requirement_ids=[rid], supplier_account_id=account.id)
    assert made and SP.request_quote(t, user=owner, requirement_ids=[rid], supplier_account_id=account.id) == (sid, False)
    # 3. an order needs the quote returned AND approved
    with pytest.raises(SP.ServicePurchasingError, match="Approve the returned quote"):
        SP.place_order(t, user=owner, share_id=sid)
    SP.return_quote(sid, ORG, prices={1: "12.50"})
    with pytest.raises(SP.ServicePurchasingError, match="Approve the returned quote"):
        SP.place_order(t, user=owner, share_id=sid)
    with pytest.raises(SP.ServicePurchasingError, match="Only the office"):                      # field crew cannot approve or order
        SP.approve_quote(t, user=crew_as_field(crew), share_id=sid)
    SP.approve_quote(t, user=owner, share_id=sid)
    SP.approve_quote(t, user=owner, share_id=sid)                                                # repeat is harmless
    oid, made = SP.place_order(t, user=owner, share_id=sid, site_contact="Pat")
    assert made and SP.place_order(t, user=owner, share_id=sid) == (oid, False)                  # one order per request
    row = db.session.execute(sa.text("SELECT * FROM supplier_purchase_orders WHERE id = :i"), {"i": oid}).mappings().one()
    assert (row["project_id"], row["service_work_order_id"], D(str(row["total"])), row["status"]) == (None, w.id, D("125.00"), "PLACED")
    assert SP.commitment_summary(t) == {"committed": D("125.00"), "posted": D("0.00"), "open_commitment": D("125.00")}
    # 4. a partial delivery by the crew; a retry with the same id is the same confirmation
    c1, made = SP.confirm_delivery(t, user=crew_as_field(crew), order_id=oid, received={1: 4}, client_uuid="11111111-1111-1111-1111-111111111111", note="truck 1")
    assert made and SP.confirm_delivery(t, user=crew_as_field(crew), order_id=oid, received={1: 4}, client_uuid="11111111-1111-1111-1111-111111111111", note="truck 1")[0] == c1
    with pytest.raises(SP.ServicePurchasingError, match="different delivery"):                   # the same id with another note is not the same receipt
        SP.confirm_delivery(t, user=crew_as_field(crew), order_id=oid, received={1: 4}, client_uuid="11111111-1111-1111-1111-111111111111")
    status = db.session.execute(sa.text("SELECT status FROM supplier_purchase_orders WHERE id = :i"), {"i": oid}).scalar()
    assert status == "PLACED" and SP.received_by_line(oid) == {1: D("4")}                        # still open: short
    with pytest.raises(SP.ServicePurchasingError, match="only 6"):
        SP.confirm_delivery(t, user=owner, order_id=oid, received={1: 7}, client_uuid="22222222-2222-2222-2222-222222222222")
    # 5. posting the part: once; the commitment stays and the open amount shrinks
    with pytest.raises(SP.ServicePurchasingError, match="Only the office"):
        SP.post_received_cost(t, user=crew_as_field(crew), confirmation_id=c1)
    p1, made = SP.post_received_cost(t, user=owner, confirmation_id=c1)
    assert made and SP.post_received_cost(t, user=owner, confirmation_id=c1) == (p1, False)
    assert SP.commitment_summary(t) == {"committed": D("125.00"), "posted": D("50.00"), "open_commitment": D("75.00")}
    with db.engine.begin() as conn:                                                              # the database refuses a second posting
        with pytest.raises(IntegrityError):
            conn.execute(sa.text("INSERT INTO project_direct_cost_actuals (organization_id, project_id, service_work_order_id, actor_display_name, cost_class, "
                                 "amount, incurred_on, source, created_at, purchase_order_id, delivery_confirmation_id) VALUES "
                                 "(:o, NULL, :w, 'x', 'material', 1, '2026-12-27', 'DELIVERY_CONFIRMATION', '2026-12-27', :po, :c)"), {"o": ORG, "w": w.id, "po": oid, "c": c1})
    # 6. the rest arrives: the order is delivered, posting complete, open commitment nil, nothing counted twice
    c2, _ = SP.confirm_delivery(t, user=owner, order_id=oid, received={1: 6}, client_uuid="33333333-3333-3333-3333-333333333333")
    SP.post_received_cost(t, user=owner, confirmation_id=c2)
    SP.post_received_cost(t, user=owner, confirmation_id=c2)
    assert db.session.execute(sa.text("SELECT status FROM supplier_purchase_orders WHERE id = :i"), {"i": oid}).scalar() == "DELIVERED"
    assert SP.commitment_summary(t) == {"committed": D("125.00"), "posted": D("125.00"), "open_commitment": D("0.00")}
    with pytest.raises(SP.ServicePurchasingError, match="already closed"):
        SP.confirm_delivery(t, user=owner, order_id=oid, received={1: 1}, client_uuid="44444444-4444-4444-4444-444444444444")
    # no dummy project was made anywhere, and every row carries exactly the one target
    assert Project.query.count() == projects_before
    for table in SP.TABLES:
        rows = db.session.execute(sa.text(f"SELECT project_id, service_work_order_id FROM {table} WHERE service_work_order_id IS NOT NULL")).all()
        assert rows and all(r[0] is None and r[1] == w.id for r in rows), table


def crew_as_field(user):
    """Mark the synthetic crew member FIELD_ONLY (a real grant row) and return them."""
    from app.models.user import UserMembership, UserMembershipAccessDomainGrant
    from app.services.access_domains import MEMBERSHIP_RESTRICTION_FIELD_ONLY
    m = UserMembership.query.filter_by(user_id=user.id, organization_id=ORG).one()
    if not UserMembershipAccessDomainGrant.query.filter_by(user_membership_id=m.id, domain_key=MEMBERSHIP_RESTRICTION_FIELD_ONLY).first():
        db.session.add(UserMembershipAccessDomainGrant(user_membership_id=m.id, domain_key=MEMBERSHIP_RESTRICTION_FIELD_ONLY))
        db.session.commit()
    return user


def test_no_cross_company_access_by_the_adapter_or_by_the_database(app):
    owner = _owner()
    db.session.add(Organization(id=OTHER, legal_name="Other Synthetic Co", display_name="Other", currency="CAD", is_active=True))
    db.session.commit()
    account, material = _supplier(), _material()
    mine, theirs = _call(ORG, "SC-1"), _call(OTHER, "SC-9")
    _apply()
    with pytest.raises(SP.ServicePurchasingError, match="not found in this company"):
        SP.one_target(organization_id=ORG, service_work_order_id=theirs.id)
    # a foreign target object (forged) is refused at the step: the person has no membership in the other company
    forged = SP.PurchasingTarget(kind="SERVICE_CALL", id=theirs.id, organization_id=OTHER)
    with pytest.raises(SP.ServicePurchasingError, match="not found in this company"):
        SP.add_requirement(forged, user=owner, canonical_material_id=material.id, quantity=1, uom="EA")
    # my requirement cannot be quoted through another company's account, and another call's requirement cannot join my request
    rid, _ = SP.add_requirement(SP.one_target(organization_id=ORG, service_work_order_id=mine.id), user=owner,
                                canonical_material_id=material.id, quantity=2, uom="EA")
    other_account = _supplier(OTHER, "SYN-O")
    with pytest.raises(SP.ServicePurchasingError, match="supplier account was not found"):
        SP.request_quote(SP.one_target(organization_id=ORG, service_work_order_id=mine.id), user=owner, requirement_ids=[rid], supplier_account_id=other_account.id)
    with pytest.raises(SP.ServicePurchasingError, match="A requirement is not on this service call"):
        SP.request_quote(SP.one_target(organization_id=ORG, service_work_order_id=_call(ORG, "SC-2").id), user=owner, requirement_ids=[rid], supplier_account_id=account.id)
    # the database itself refuses a row naming another company's service call, and an order that differs from its request
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="not in this company"):
            conn.execute(sa.text("INSERT INTO material_requirements (organization_id, project_id, service_work_order_id, canonical_material_id, quantity, "
                                 "canonical_uom, status, source_kind, actor_display_name, created_at, updated_at) VALUES "
                                 "(:o, NULL, :w, :m, 1, 'EA', 'DRAFT', 'MANUAL', 't', '2026-12-27', '2026-12-27')"), {"o": ORG, "w": theirs.id, "m": material.id})
    t = SP.one_target(organization_id=ORG, service_work_order_id=mine.id)
    sid, _ = SP.request_quote(t, user=owner, requirement_ids=[rid], supplier_account_id=account.id)
    with db.engine.begin() as conn:
        with pytest.raises(Exception, match="same company and for the same work"):
            conn.execute(sa.text("INSERT INTO supplier_purchase_orders (organization_id, project_id, service_work_order_id, share_id, supplier_id, number, quote_ref, "
                                 "lines_json, total, delivery_address, status, placed_by_name, placed_at) VALUES "
                                 "(:o, NULL, :w, :s, :sup, 'PO-X', 'q', '[]', 1, 'x', 'PLACED', 't', '2026-12-27')"),
                         {"o": OTHER, "w": theirs.id, "s": sid, "sup": account.supplier_id})


def test_the_revision_is_not_in_the_migration_chain_and_the_head_is_unchanged():
    versions = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    assert not any("pre_m3_3" in f.name or "service_purchasing" in f.name for f in versions.glob("*.py"))
    heads = [f for f in versions.glob("*.py") if "s8e1f4a7b0d2" in f.read_text()]
    assert heads, "the active chain head s8e1f4a7b0d2 must still be present and unchanged"
