"""V2-006 supplier delivery change: request, answer and withdraw on the real Office and Supplier forms.
A bad date or answer changes nothing; a repeated press is a no-op; a corrected retry works."""
from __future__ import annotations

from datetime import timedelta

from app import db
from app.models.supplier_portal import SupplierDeliveryChange, SupplierPurchaseOrder
from tests.test_supplier_hub import (  # noqa: F401  (fixtures and helpers)
    SIGN,
    _concrete_order,
    _fresh_login_per_request,
    app,
    client,
)


def _changes():
    db.session.expire_all()
    return SupplierDeliveryChange.query.order_by(SupplierDeliveryChange.id).all()


def test_delivery_change_request_answer_and_withdraw_retry_safely(app, client):
    project, tomlinson, darcy, _user, order = _concrete_order(app, client)
    agreed = order.scheduled_date
    day = (agreed + timedelta(days=1)).isoformat()
    req = f"/projects/{project.id}/orders/{order.id}/delivery-change"
    good = {**SIGN, "new_date": day, "new_window": "7:00–9:00", "reason": "Weather", "note": "Rain"}

    # Dates must be plain YYYY-MM-DD; reasons must be on the list. Nothing is recorded for any refusal.
    for bad in ["20261230", "2026-W53-1", "2026-13-40", "\u0662\u0660\u0662\u0666-12-30", "tomorrow", ""]:
        client.post(req, data={**good, "new_date": bad})
        assert _changes() == [], bad
    client.post(req, data={**good, "reason": "Because"})
    assert _changes() == []
    # Valid request, then the same form pressed twice: one waiting change, the order date untouched.
    client.post(req, data=good)
    client.post(req, data=good)
    (change,) = _changes()
    assert change.status == "PENDING" and change.new_date.isoformat() == day
    assert db.session.get(SupplierPurchaseOrder, order.id).scheduled_date == agreed
    # A different request while one waits is still refused.
    other = client.post(req, data={**good, "new_date": (agreed + timedelta(days=2)).isoformat()}, follow_redirects=True)
    assert b"already waiting for an answer" in other.data and len(_changes()) == 1

    answer = f"/supplier/{tomlinson.supplier_id}/delivery-changes/{change.id}/answer"
    # Bad answers change nothing: unknown action, decline without a reason, counter with a bad date.
    darcy.post(answer, data={**SIGN, "action": "frobnicate"})
    darcy.post(answer, data={**SIGN, "action": "decline"})
    darcy.post(answer, data={**SIGN, "action": "counter", "counter_date": "20261230", "counter_reason": "Weather"})
    darcy.post(answer, data={**SIGN, "action": "counter", "counter_date": day, "counter_reason": "Because"})
    assert [c.status for c in _changes()] == ["PENDING"]
    assert _changes()[0].answered_by_name is None
    # Corrected retry: accept once; the same press again is a quiet no-op.
    darcy.post(answer, data={**SIGN, "action": "accept"})
    darcy.post(answer, data={**SIGN, "action": "accept"})
    assert [c.status for c in _changes()] == ["ACCEPTED"]
    assert db.session.get(SupplierPurchaseOrder, order.id).scheduled_date.isoformat() == day
    # A different answer to an answered change is refused and nothing moves.
    late = darcy.post(answer, data={**SIGN, "action": "decline", "note": "no"}, follow_redirects=True)
    assert b"already been answered" in late.data
    assert [c.status for c in _changes()] == ["ACCEPTED"]

    # Withdraw: the supplier asks, the contractor cannot withdraw it, the asker can, twice is one withdrawal.
    nxt = (agreed + timedelta(days=3)).isoformat()
    darcy.post(f"/supplier/{tomlinson.supplier_id}/orders/{order.id}/delivery-change",
               data={**SIGN, "new_date": nxt, "new_window": "", "reason": "Supplier availability"})
    pending = [c for c in _changes() if c.status == "PENDING"]
    assert len(pending) == 1
    cid = pending[0].id
    client.post(f"/projects/{project.id}/delivery-changes/{cid}/withdraw")
    assert db.session.get(SupplierDeliveryChange, cid).status == "PENDING"
    darcy.post(f"/supplier/{tomlinson.supplier_id}/delivery-changes/{cid}/withdraw")
    darcy.post(f"/supplier/{tomlinson.supplier_id}/delivery-changes/{cid}/withdraw")
    assert db.session.get(SupplierDeliveryChange, cid).status == "WITHDRAWN"
    from app.models.supplier_portal import SupplierRequestEvent
    kinds = [e.event_type for e in SupplierRequestEvent.query.all()]
    assert sum(1 for k in kinds if k == "DELIVERY_CHANGE_WITHDRAWN") == 1
    # The withdrawn change cannot be answered; a fresh request now works.
    darcy.post(answer.replace(str(change.id), str(cid)), data={**SIGN, "action": "accept"})
    assert db.session.get(SupplierDeliveryChange, cid).status == "WITHDRAWN"
    client.post(req, data={**good, "new_date": nxt})
    assert [c.status for c in _changes()].count("PENDING") == 1
