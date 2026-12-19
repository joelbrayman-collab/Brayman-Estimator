"""The office is told, by email, when a customer signs or declines (Joel, 19 Dec 2026: Joel and Ben both)."""

from __future__ import annotations

from app.models.signing import SigningRequest
from app.services.signing_mail import signing_alert_recipients
from app.services.transactional_email import STATUS_FAILED, TransportResult
from tests.test_calisign_esignature_client import SIGNER, _html, _mail, _sent_co, _sign, app, client  # noqa: F401

ALERTS = "joel.alert@example.invalid, ben.alert@example.invalid"


def test_both_get_an_email_when_the_customer_signs_and_it_says_countersign(app, client):
    app.config["CO_SIGNING_ALERT_EMAILS"] = ALERTS
    _co, request, path = _sent_co(app, client)
    assert _mail(app, "SIGNING_ALERT") == []
    _sign(app.test_client(), path)
    for who in ("joel.alert@example.invalid", "ben.alert@example.invalid"):
        mails = _mail(app, "SIGNING_ALERT", who)
        assert len(mails) == 1, who
        text = mails[0]["text"]
        assert "signed" in text and "Countersign" in text and SIGNER[0] in text
        assert "/project-controls/change-orders/" in text, "a link straight to the record"


def test_alert_when_the_customer_declines(app, client):
    app.config["CO_SIGNING_ALERT_EMAILS"] = ALERTS
    _co, request, path = _sent_co(app, client)
    app.test_client().post(f"{path}/decline", follow_redirects=True)
    mails = _mail(app, "SIGNING_ALERT", "joel.alert@example.invalid")
    assert len(mails) == 1 and "DECLINED" in mails[0]["text"]


def test_a_failing_mail_service_never_undoes_the_signature(app, client):
    class Failing:
        def send(self, payload):
            return TransportResult(status=STATUS_FAILED, provider="fake", error_code="POSTMARK_412")

    app.config["CO_SIGNING_ALERT_EMAILS"] = ALERTS
    _co, request, path = _sent_co(app, client)
    app.config["TRANSACTIONAL_EMAIL_TRANSPORT"] = Failing()
    _sign(app.test_client(), path)
    from app import db
    assert db.session.get(SigningRequest, request.id).status == "SIGNED"


def test_recipients_join_the_alert_list_the_document_copy_list_and_the_reviewer_without_duplicates(app):
    app.config["CO_SIGNING_ALERT_EMAILS"] = "a@example.invalid; B@example.invalid"
    app.config["OUTGOING_DOCUMENT_CC"] = "b@example.invalid, c@example.invalid"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "d@example.invalid"
    assert signing_alert_recipients() == ["a@example.invalid", "b@example.invalid", "c@example.invalid", "d@example.invalid"]
