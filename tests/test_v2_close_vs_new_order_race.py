"""V2-006: closing a project and placing a new order at the same moment. The order is placed only if the project was still active when
it was claimed: it can never be placed after the close. File database, independent sessions, the order held at its gate check.
Note: on SQLite the order's own company claim already serialises the two writers, so this pins the invariant (no order placed after the
close) but cannot tell the project guard from that serialisation; the stale-form test in test_v2_closed_project_new_order.py is the one
that fails without the guard. PostgreSQL row-level contention was not run."""
from __future__ import annotations

import threading

import pytest

from app import create_app, db
from app.models.project import Project, ProjectOperatingStateEvent
from app.models.supplier_portal import SupplierPurchaseOrder
from app.models.user import User
from app.services import procurement_gate
from app.services.project_operating_lifecycle import ProjectLifecycleError, close_project
from tests.test_core_close_close_reopen_fg035 import _make_owner
from tests.test_deck_takeoff_workflow import _setup, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401
from tests.test_v2_closed_project_new_order import _order_form, _ready_to_order


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'close-order-race.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def test_close_and_new_order_at_once_never_leave_an_order_placed_after_the_close(app, client, monkeypatch):
    project, _other, account = _setup()
    pid = project.id
    share_id, _supplier = _ready_to_order(app, client, project, account)
    user, _membership = _make_owner()
    user_id = user.id
    db.session.remove()
    gate = threading.Barrier(2)
    real = procurement_gate.require_order_allowed

    def held(*a, **k):
        try:
            gate.wait(timeout=3)
        except threading.BrokenBarrierError:
            pass
        return real(*a, **k)

    monkeypatch.setattr(procurement_gate, "require_order_allowed", held)
    out = {}

    def place():
        with app.app_context():
            try:
                out["place"] = client.post(f"/projects/{pid}/supplier-requests/{share_id}/order", data=_order_form(pid, share_id)).status_code
            finally:
                db.session.remove()

    def close():
        with app.app_context():
            try:
                gate.wait(timeout=3)
            except threading.BrokenBarrierError:
                pass
            try:
                close_project(db.session.get(Project, pid), db.session.get(User, user_id))
                out["close"] = "closed"
            except ProjectLifecycleError as exc:
                db.session.rollback()
                out["close"] = str(exc)
            finally:
                db.session.remove()

    threads = [threading.Thread(target=place), threading.Thread(target=close)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert all(not t.is_alive() for t in threads)
    db.session.expire_all()
    closed_event = ProjectOperatingStateEvent.query.filter_by(project_id=pid, event="CLOSE").one()
    orders = SupplierPurchaseOrder.query.all()
    assert db.session.get(Project, pid).operating_state == "CLOSED", out
    assert len(orders) <= 1
    for order in orders:                                                                        # an order exists only if it came first
        assert order.placed_at <= closed_event.created_at, (order.placed_at, closed_event.created_at, out)
