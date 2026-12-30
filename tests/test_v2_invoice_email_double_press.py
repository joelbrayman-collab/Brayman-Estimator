"""V2-006 gap 2: the invoice email goes out once for one submission, a deliberate resend from a fresh screen still goes, and a send
that failed can be retried. Route level, file database, two independent Office sessions, captured mail only."""
from __future__ import annotations

import re
import threading

import pytest

from app import create_app, db
from app.models.transactional_message import STATUS_FAILED, TransactionalMessage
from app.services import transactional_email as tx
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_book66 import _invoiced


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'invoice-send.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def _form(client, oid):
    """The invoice id and basis exactly as the served Send form carries them."""
    html = client.get(f"/service/{oid}").get_data(as_text=True)
    form = re.search(r"<form[^>]*data-invoice-send>(.*?)</form>", html, re.S).group(1)
    return {"invoice_id": re.search(r'name="invoice_id" value="([^"]*)"', form).group(1),
            "basis": re.search(r'name="basis" value="([^"]*)"', form).group(1)}


def _sent(iid):
    return TransactionalMessage.query.filter_by(related_type="SERVICE_INVOICE", related_id=str(iid)).all()


def test_the_same_submission_twice_sends_once_and_a_fresh_screen_can_resend(app, world):
    org, admin = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Twice")
    office = _client_for(app, admin)
    data = _form(office, oid)
    office.post(f"/service/{oid}/invoice/send", data=data, follow_redirects=True)
    office.post(f"/service/{oid}/invoice/send", data=data, follow_redirects=True)  # the same form again: back, retry, double click
    db.session.remove()
    assert len(_sent(iid)) == 1
    _fresh()
    again = _form(office, oid)
    assert again["basis"] != data["basis"]  # a fresh screen is a deliberate resend
    office.post(f"/service/{oid}/invoice/send", data=again, follow_redirects=True)
    db.session.remove()
    assert len(_sent(iid)) == 2


def test_two_sessions_pressing_the_same_form_at_once_send_once(app, world, monkeypatch):
    org, admin = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Both")
    first = _client_for(app, admin)
    partner = _add(first, "Second Office", "second.office@example.invalid", False)  # one browser each: two sessions, two people
    second = _client_for(app, partner)
    first = _client_for(app, admin)
    data = _form(first, oid)
    gate = threading.Barrier(2)
    real = tx.send_transactional_message

    def held(*a, **k):
        try:
            gate.wait(timeout=3)
        except threading.BrokenBarrierError:
            pass
        return real(*a, **k)

    monkeypatch.setattr(tx, "send_transactional_message", held)
    codes = [None, None]

    def press(i, client):
        with app.app_context():
            try:
                codes[i] = client.post(f"/service/{oid}/invoice/send", data=data).status_code
            finally:
                db.session.remove()

    threads = [threading.Thread(target=press, args=(0, first)), threading.Thread(target=press, args=(1, second))]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert all(not t.is_alive() for t in threads)
    db.session.remove()
    assert len(_sent(iid)) == 1, codes


def test_a_send_that_failed_can_be_tried_again_from_a_fresh_screen(app, world, monkeypatch):
    org, admin = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Failed")
    office = _client_for(app, admin)
    real = tx.send_transactional_message

    def failing(*a, **k):
        msg = real(*a, **k)
        msg.status = STATUS_FAILED
        db.session.commit()
        return msg

    monkeypatch.setattr(tx, "send_transactional_message", failing)
    response = office.post(f"/service/{oid}/invoice/send", data=_form(office, oid), follow_redirects=True)
    assert b"Check with the customer before sending again" in response.data
    assert b"Invoice delivery recorded" not in response.data
    assert b"Captured, not sent" not in response.data
    monkeypatch.setattr(tx, "send_transactional_message", real)
    _fresh()
    office.post(f"/service/{oid}/invoice/send", data=_form(office, oid), follow_redirects=True)
    db.session.remove()
    statuses = sorted(m.status for m in _sent(iid))
    assert len(statuses) == 2 and STATUS_FAILED in statuses
