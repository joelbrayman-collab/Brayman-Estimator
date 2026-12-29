"""V2-006 purchasing recovery: the supplier answers an order at the same moment the office cancels it (or reports a problem as the
office cancels, or the supplier marks it delivered as the office cancels). Exactly one wins, the order is never brought back from
cancelled, and the loser is told in words. Synthetic, file database, threads held between their check and their save."""
from __future__ import annotations

import threading

import pytest

from app import create_app, db
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestEvent
from app.models.user import User
from app.services import supplier_hub as H
from tests.test_deck_takeoff_workflow import _setup, client  # noqa: F401
from tests.test_supplier_hub import DARCY, _fresh_login_per_request, _give_sign_in  # noqa: F401
from tests.test_v2_purchase_order_address_after_site_change import _place


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'po-race.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def _both(app, order_id, office_id, supplier_id, supplier_action, monkeypatch, first):
    """Load both copies, then force each side to win the lock in separate runs."""
    from app.services import company_claim
    loaded = threading.Barrier(2)
    claimed = threading.Event()
    real_claim = company_claim.claim_company

    def signal_claim(org):
        real_claim(org)
        claimed.set()

    monkeypatch.setattr(company_claim, "claim_company", signal_claim)
    out = [None, None]

    def run(i, who, fn):
        with app.app_context():
            try:
                order = db.session.get(SupplierPurchaseOrder, order_id)
                user = db.session.get(User, who)
                loaded.wait(timeout=20)
                if i != first:
                    assert claimed.wait(20)
                out[i] = fn(order, user)
            except H.SupplierHubError as exc:
                db.session.rollback()
                out[i] = exc
            finally:
                db.session.remove()

    threads = [threading.Thread(target=run, args=(0, office_id, lambda o, u: H.cancel_order(o, user=u, reason="Changed our mind"))),
               threading.Thread(target=run, args=(1, supplier_id, supplier_action))]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert all(not t.is_alive() for t in threads)
    return out


@pytest.mark.parametrize("first", [0, 1], ids=["office-first", "supplier-first"])
@pytest.mark.parametrize("name,action", [
    ("confirm", lambda o, u: H.confirm_order(o, user=u, expected_delivery=None)),
    ("problem", lambda o, u: H.report_order_problem(o, user=u, note="Out of stock")),
    ("delivered", lambda o, u: H.mark_order_delivered(o, side="SUPPLIER", user=u)),
])
def test_a_supplier_answer_and_an_office_cancel_at_once_never_bring_a_cancelled_order_back(app, client, monkeypatch, name, action, first):
    project, _other, account = _setup()
    share_id, _supplier = _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    office = User.query.filter(User.email != DARCY[1]).first()
    supplier = User.query.filter_by(email=DARCY[1]).one()
    if name == "delivered":                       # only a confirmed order can be delivered: the supplier confirms it first
        H.confirm_order(order, user=User.query.filter_by(email=DARCY[1]).one())
    oid, oi, si = order.id, office.id, supplier.id
    db.session.remove()
    out = _both(app, oid, oi, si, action, monkeypatch, first)
    db.session.expire_all()
    final = db.session.get(SupplierPurchaseOrder, oid).status
    kinds = [e.event_type for e in SupplierRequestEvent.query.filter_by(share_id=share_id).order_by(SupplierRequestEvent.id)]
    cancelled, answered = "ORDER_CANCELLED" in kinds, (("ORDER_DELIVERED" in kinds if name == "delivered" else "ORDER_CONFIRMED" in kinds or "ORDER_PROBLEM" in kinds))
    # exactly one of the two happened, the order's status says which, and the loser was refused in words
    assert cancelled == (first == 0), (out, final, kinds)
    assert cancelled != answered, (out, final, kinds)
    assert final == ("CANCELLED" if cancelled else {"confirm": "CONFIRMED", "problem": "PROBLEM", "delivered": "DELIVERED"}[name]), (out, final, kinds)
    assert sum(isinstance(r, H.SupplierHubError) for r in out) == 1, (out, final, kinds)
