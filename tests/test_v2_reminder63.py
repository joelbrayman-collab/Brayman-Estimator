"""V2-006 reminder63: the customer-facing reminder that exists today is the signing panel's Resend Invitation (and the automatic
change-order follow-up). A double press, or a press just after the automatic reminder, must email the customer once.
Synthetic; mail is captured, nothing is sent."""
from __future__ import annotations

import glob
import os
from datetime import datetime, timedelta

from app import db
from app.models.signing import EVENT_RESENT
from app.services import co_signing_followup as COF
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_co_signing_followup import _age, sent_co  # noqa: F401


def _customer_mails(app):
    root = app.config["MAIL_CAPTURE_ROOT"]
    return [f for f in glob.glob(os.path.join(root, "*.txt")) if "To: bart@example.com" in open(f, encoding="utf-8").read()]


def _resent(req):
    db.session.expire_all()
    return [e for e in req.events if e.event_type == EVENT_RESENT]


def _backdate(req, seconds):
    for e in _resent(req):
        e.created_at = e.created_at - timedelta(seconds=seconds)
    db.session.commit()


def test_a_double_press_of_resend_invitation_emails_the_customer_once_and_a_later_press_sends_again(app, client, sent_co):
    co, req = sent_co
    base = len(_customer_mails(app))
    first = client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    second = client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    assert b"nothing more was sent" in second.data and b"nothing more was sent" not in first.data
    assert len(_customer_mails(app)) == base + 1 and len(_resent(req)) == 1
    _backdate(req, 31)  # a real second request later is a real resend
    client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    assert len(_customer_mails(app)) == base + 2 and len(_resent(req)) == 2


def test_the_automatic_reminder_and_a_manual_resend_never_email_the_customer_twice_in_a_row(app, client, sent_co):
    co, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    base = len(_customer_mails(app))
    _age(req, 3)
    assert COF.send_due_reminders()["sent"] == 1
    client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)  # pressed just after the automatic one
    assert len(_customer_mails(app)) == base + 1 and len(_resent(req)) == 1
    # the other way round: a manual resend, then the sweeper straight after, is still one
    _backdate(req, 31)
    client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    assert len(_customer_mails(app)) == base + 2
    assert COF.send_due_reminders()["sent"] == 0 and len(_customer_mails(app)) == base + 2


def test_getting_a_link_by_hand_sends_no_email_and_does_not_block_a_real_resend(app, client, sent_co):
    co, req = sent_co
    base = len(_customer_mails(app))
    client.post(f"/signing-requests/{req.id}/link", follow_redirects=True)
    assert len(_customer_mails(app)) == base
    client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    assert len(_customer_mails(app)) == base + 1


def test_a_voided_request_cannot_be_reminded_by_hand_or_automatically(app, client, sent_co):
    co, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    client.post(f"/signing-requests/{req.id}/void", data={"void_reason": "Synthetic cancel"}, follow_redirects=True)
    db.session.expire_all()
    assert req.status == "VOIDED"
    base = len(_customer_mails(app))
    client.post(f"/signing-requests/{req.id}/resend", follow_redirects=True)
    _age(req, 5)
    assert COF.send_due_reminders()["sent"] == 0
    assert len(_customer_mails(app)) == base and len(_resent(req)) == 0
