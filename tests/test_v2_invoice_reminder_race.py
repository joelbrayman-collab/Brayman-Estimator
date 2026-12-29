"""V2-006 gap 1: two Office presses of Send reminder for the same owing invoice at the same moment send exactly one reminder and
record exactly one event. Synthetic, file database, independent sessions, both requests held between the one-a-week check and
the send. Captured mail only."""
from __future__ import annotations

import threading

import pytest

from app import create_app, db
from app.models.service_job import ServiceJobInvoice
from app.models.service_work_order import ServiceWorkOrderEvent
from app.models.transactional_message import TransactionalMessage
from app.models.user import User
from app.services import service_receivables as sr
from app.services import transactional_email as tx
from app.services.service_work_orders import ServiceError
from tests.test_v2_005_second_company_roles import world  # noqa: F401
from tests.test_v2_book66 import _invoiced


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "TRANSACTIONAL_EMAIL_PROVIDER": "local",
                              "MAIL_CAPTURE_ROOT": str(tmp_path / "mail"), "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'remind-race.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def _reminders(iid):
    return TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE, related_id=str(iid)).all()


def _press_twice_at_once(app, org, iid, user_id, monkeypatch):
    gate = threading.Barrier(2)
    real = tx.send_transactional_message

    def held(*a, **k):
        try:
            gate.wait(timeout=3)
        except threading.BrokenBarrierError:
            pass
        return real(*a, **k)

    monkeypatch.setattr(tx, "send_transactional_message", held)
    out = [None, None]

    def run(i):
        with app.app_context():
            try:
                out[i] = sr.remind(org, iid, user=db.session.get(User, user_id))
            except ServiceError as exc:
                db.session.rollback()
                out[i] = exc
            except Exception as exc:  # a lost race on the file database is still a failure to report, not to hide
                db.session.rollback()
                out[i] = exc
            finally:
                db.session.remove()

    threads = [threading.Thread(target=run, args=(i,)) for i in (0, 1)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert all(not t.is_alive() for t in threads)
    return out


def test_two_reminder_presses_at_once_send_one_message_and_record_one_event(app, world, monkeypatch):
    org, admin = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Race")
    admin_id = admin.id
    db.session.remove()
    out = _press_twice_at_once(app, org, iid, admin_id, monkeypatch)
    db.session.remove()
    assert len(_reminders(iid)) == 1, out
    events = [e for e in ServiceWorkOrderEvent.query.filter_by(work_order_id=oid).all() if e.action.startswith("payment reminder")]
    sent = [r for r in out if isinstance(r, TransactionalMessage)]
    refused = [r for r in out if isinstance(r, ServiceError)]
    assert len(sent) == 1 and len(refused) == 1 and "already captured locally" in str(refused[0]), out
    assert len(events) == 1, [e.action for e in events]
