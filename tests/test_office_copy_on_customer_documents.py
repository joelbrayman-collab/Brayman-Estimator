"""Ben and Joel are copied on every change order, contract and proposal email that goes to a customer (14 Dec 2026).
Synthetic addresses only; a fake SMTP server stands in and nothing leaves this machine."""

from __future__ import annotations

import pytest

from app import create_app, db
from app.models.transactional_message import (
    TEMPLATE_PASSWORD_RESET,
    TEMPLATE_PROPOSAL_INVITATION,
    TEMPLATE_SIGNING_COMPLETE,
    TEMPLATE_SIGNING_INVITATION,
    TEMPLATE_SIGNING_RESEND,
    TEMPLATE_SIGNING_SUPPLIER_INVITATION,
)
from app.services.transactional_email import (
    TransportPayload,
    office_copy_addresses,
    postmark_request_payload,
    send_transactional_message,
)

pytestmark = pytest.mark.no_office_auth
CC = "ben.synthetic@example.test, joel.synthetic@example.test"
VARS = {"organization_name": "Brayman Construction", "client_name": "Pat", "document_label": "CO-1",
        "expires_display": "January 1, 2027", "invitation_url": "https://x.example.test/s#a.b"}


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def send_message(self, message):
        FakeSMTP.sent.append(message)
        return {}


def make_app(**extra):
    FakeSMTP.sent = []
    cfg = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SECRET_KEY": "t",
           "WTF_CSRF_ENABLED": False, "TRANSACTIONAL_EMAIL_PROVIDER": "smtp", "SMTP_FACTORY": FakeSMTP,
           "TRANSACTIONAL_FROM_EMAIL": "noreply@office.example.test", "OUTGOING_DOCUMENT_CC": CC}
    cfg.update(extra)
    return create_app(cfg)


@pytest.fixture
def app():
    application = make_app()
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.mark.parametrize("template", [TEMPLATE_SIGNING_INVITATION, TEMPLATE_SIGNING_RESEND,
                                      TEMPLATE_SIGNING_COMPLETE, TEMPLATE_PROPOSAL_INVITATION])
def test_customer_documents_copy_ben_and_joel(app, template):
    send_transactional_message(template, "customer@example.test", variables=VARS)
    msg = FakeSMTP.sent[-1]
    assert msg["To"] == "customer@example.test"
    assert msg["Cc"] == "ben.synthetic@example.test, joel.synthetic@example.test"


def test_other_mail_is_never_copied(app):
    assert office_copy_addresses(TEMPLATE_PASSWORD_RESET, "x@example.test") == ()
    assert office_copy_addresses(TEMPLATE_SIGNING_SUPPLIER_INVITATION, "x@example.test") == ()


def test_the_recipient_is_not_copied_on_their_own_message(app):
    got = office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "ben.synthetic@example.test")
    assert got == ("joel.synthetic@example.test",)


def test_no_setting_means_no_copy():
    application = make_app(OUTGOING_DOCUMENT_CC="")
    with application.app_context():
        db.create_all()
        send_transactional_message(TEMPLATE_SIGNING_INVITATION, "customer@example.test", variables=VARS)
        assert FakeSMTP.sent[-1]["Cc"] is None


def test_a_practice_site_copies_only_allowlisted_addresses():
    application = make_app(TRANSACTIONAL_UAT_ALLOWLIST="customer@example.test, ben.synthetic@example.test")
    with application.app_context():
        assert office_copy_addresses(TEMPLATE_SIGNING_INVITATION, "customer@example.test") == ("ben.synthetic@example.test",)


def test_postmark_body_carries_cc(app):
    payload = TransportPayload(template_id=TEMPLATE_SIGNING_INVITATION, to_email="c@example.test",
                               from_email="n@example.test", from_name="X", reply_to="", subject="s", text_body="t",
                               variables={}, cc_emails=("ben.synthetic@example.test", "joel.synthetic@example.test"))
    assert postmark_request_payload(payload)["Cc"] == "ben.synthetic@example.test, joel.synthetic@example.test"
