"""Follow-up for unsigned change orders: reminders (off by default), extend expiry, waiting days, owner summary."""
from __future__ import annotations

from tests.service_forms import co_rev as _co_rev
from datetime import datetime, timedelta

import pytest

from app import db
from app.models.signing import EVENT_RESENT, SigningRequest
from app.project_controls.models import ChangeOrder
from app.project_controls.services import add_change_order_item
from app.services import co_signing_followup as f
from app.services import signing as s
from app.services.change_order_meta import list_change_order_history
from tests.test_change_order_review_workflow import _make_client_and_project, app, client  # noqa: F401


@pytest.fixture
def sent_co(app, client, tmp_path):
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["OUTGOING_DOCUMENT_CC"] = "joel@brayman.ca, ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    app.config["CHANGE_ORDER_REVIEWER_NAME"] = "Ben"
    _, project = _make_client_and_project()
    client.post("/project-controls/change-orders/new", data={
        "project_id": str(project.id), "title": "Add door", "description": "d", "reason": "r",
        "status": "Draft", "tax_percent": "13.00"}, follow_redirects=True)
    co = ChangeOrder.query.order_by(ChangeOrder.id.desc()).first()
    add_change_order_item(co, description="Door", quantity=1, unit="ls", unit_price=1250)
    client.post(f"/project-controls/change-orders/{co.id}/status", data={**_co_rev(co.id), "status": "Pending Approval"},
                follow_redirects=True)
    from app.services.change_order_review import build_review_token, change_order_review_fingerprint
    from pathlib import Path
    text = sorted(Path(tmp_path).glob("*.txt"))[-1].read_text(encoding="utf-8")
    path = "/co-review/" + text.split("/co-review/", 1)[1].split()[0]
    fp = change_order_review_fingerprint(co, on_file_signer_name="Bart Geleynse", on_file_signer_email="bart@example.com")
    r = app.test_client().post(f"{path}/send", data={"confirm_ready": "yes", "review_fingerprint": fp})
    assert r.status_code == 200
    req = SigningRequest.query.order_by(SigningRequest.id.desc()).first()
    assert req.status == "SENT"
    return co, req


def _age(req, days):
    req.created_at = datetime.utcnow() - timedelta(days=days)
    for e in req.events:
        e.created_at = e.created_at - timedelta(days=days)
    db.session.commit()


def test_reminders_are_off_by_default(app, sent_co):
    _, req = sent_co
    _age(req, 10)
    assert f.send_due_reminders()["off"] is True
    assert f.due_requests() == []
    assert not [e for e in req.events if e.event_type == EVENT_RESENT]


def test_reminder_sent_once_per_interval_and_audited(app, sent_co):
    co, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    assert f.due_requests() == []  # just sent
    _age(req, 3)
    summary = f.send_due_reminders()
    assert summary["sent"] == 1
    assert len([e for e in req.events if e.event_type == EVENT_RESENT]) == 1
    assert f.send_due_reminders()["sent"] == 0  # not again straight away
    assert any(h["action"] == f.ACTION_REMINDER for h in list_change_order_history(co))


def test_no_reminder_after_signed_or_voided_or_expired(app, sent_co):
    _, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 1
    _age(req, 5)
    req.expires_at = datetime.utcnow() - timedelta(hours=1)
    db.session.commit()
    assert f.due_requests() == []
    req.expires_at = datetime.utcnow() + timedelta(days=3)
    req.status = "VOIDED"
    db.session.commit()
    assert f.due_requests() == []


def test_extend_expiry_open_request_only(app, sent_co, monkeypatch):
    co, req = sent_co
    monkeypatch.setattr(s, "_require_active_membership", lambda *a, **k: None)
    req.expires_at = datetime.utcnow() + timedelta(days=2)  # about to lapse
    db.session.commit()
    before = req.expires_at
    f.extend_expiry(req.id, organization_id=req.organization_id, actor_user_id=1,
                    actor_identifier="joel@brayman.ca", days=14)
    db.session.refresh(req)
    assert req.expires_at == before + timedelta(days=14)
    with pytest.raises(f.ExtendError, match="deadline has changed"):
        f.extend_expiry(req.id, organization_id=req.organization_id, actor_user_id=1,
                        actor_identifier="office", days=14, expected_expiry=before.isoformat())
    assert req.expires_at == before + timedelta(days=14)
    assert any(h["action"] == f.ACTION_EXTENDED for h in list_change_order_history(co))
    with pytest.raises(f.ExtendError):
        f.extend_expiry(req.id, organization_id=req.organization_id, actor_user_id=1,
                        actor_identifier="x", days=0)
    req.status = "SIGNED"
    db.session.commit()
    with pytest.raises(f.ExtendError):
        f.extend_expiry(req.id, organization_id=req.organization_id, actor_user_id=1,
                        actor_identifier="x", days=7)


def test_expired_request_can_be_sent_again(app, sent_co):
    co, req = sent_co
    req.status = "EXPIRED"
    db.session.commit()
    overlay = s.overlay_for_change_order(co.id, req.organization_id)
    assert overlay.can_send is True


def test_waiting_days_on_overlay(app, sent_co):
    co, req = sent_co
    _age(req, 4)
    assert s.overlay_for_change_order(co.id, req.organization_id).waiting_days == 4


def test_owner_summary_counts_signing(app):
    from app.services.reminders import OWNER_KINDS
    assert "signing" in OWNER_KINDS


def test_reminder_email_goes_to_customer_cc_office_and_keeps_the_same_link(app, sent_co, tmp_path):
    from pathlib import Path

    from app.models.signing import SigningParticipant

    co, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    participant = next(p for p in req.participants if p.role in s.LINK_SIGNER_ROLES)
    old_key, old_hash = participant.lookup_key, participant.token_hash
    before = {p.name for p in Path(tmp_path).glob("*.txt")}
    _age(req, 3)
    assert f.send_due_reminders()["sent"] == 1
    new_files = [p for p in Path(tmp_path).glob("*.txt") if p.name not in before]
    assert new_files, "reminder email was not captured"
    text = new_files[-1].read_text(encoding="utf-8")
    assert "To: bart@example.com" in text
    assert "Cc:" in text and "joel@brayman.ca" in text and "ben@brayman.ca" in text
    db.session.refresh(participant)
    # 21 Dec 2026 (#73): a reminder keeps the customer's existing link alive instead of replacing it, so no
    # link the customer already holds is ever killed by a resend or reminder.
    assert participant.lookup_key == old_key and participant.token_hash == old_hash
    assert old_key in text  # the same link is in the reminder
    assert SigningParticipant.query.filter_by(lookup_key=old_key).count() == 1


def test_declined_request_gets_no_reminder(app, sent_co):
    _, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 1
    _age(req, 5)
    req.status = "DECLINED"
    db.session.commit()
    assert f.due_requests() == []


def test_change_order_default_expiry_is_fourteen_days_and_contracts_stay_seven():
    from datetime import datetime, timedelta
    from app.services.signing import CHANGE_ORDER_INVITATION_DAYS, DEFAULT_INVITATION_DAYS, default_expires_at

    assert CHANGE_ORDER_INVITATION_DAYS == 14 and DEFAULT_INVITATION_DAYS == 7
    now = datetime(2026, 12, 17, 12, 0)
    assert default_expires_at(now=now, days=CHANGE_ORDER_INVITATION_DAYS) == now + timedelta(days=14)
    assert default_expires_at(now=now) == now + timedelta(days=7)


def _block_email_with_allowlist(app):
    app.config["TRANSACTIONAL_UAT_ALLOWLIST"] = "someone-else@example.com"


def test_undelivered_reminder_is_recorded_as_failed_shows_the_reason_and_is_retried(app, sent_co):
    """18-19 Dec 2026: Bart never got the invitation and the 'reminder' still logged 'sent'."""
    from app.services.change_order_review import change_order_review_status_summary
    from app.services.signing_mail import office_delivery_label_for_request

    co, req = sent_co
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    _block_email_with_allowlist(app)
    _age(req, 3)
    summary = f.send_due_reminders()
    assert summary["sent"] == 0 and summary["failed"] == 1
    history = list_change_order_history(co)
    failed = [h for h in history if h["action"] == f.ACTION_REMINDER_FAILED]
    assert failed and "NOT delivered" in failed[0]["summary"] and "approved sending list" in failed[0]["summary"]
    assert not [h for h in history if h["action"] == f.ACTION_REMINDER]
    db.session.refresh(req)
    label = office_delivery_label_for_request(req)
    assert label.startswith("Email not sent") and "approved sending list" in label
    banner = change_order_review_status_summary(co, co.organization_id)
    assert banner["state"] == "send_failed" and "approved sending list" in banner["detail"]
    # not retried straight away, but retried after the retry delay (not the 2-day interval)
    assert f.send_due_reminders()["failed"] == 0
    for e in req.events:
        e.created_at = e.created_at - timedelta(hours=f.RETRY_UNDELIVERED_HOURS + 1)
    req.created_at = req.created_at - timedelta(hours=f.RETRY_UNDELIVERED_HOURS + 1)
    db.session.commit()
    assert f.send_due_reminders()["failed"] == 1
    # once the address can receive email, the next retry is a real reminder
    app.config["TRANSACTIONAL_UAT_ALLOWLIST"] = ""
    for e in req.events:
        e.created_at = e.created_at - timedelta(hours=f.RETRY_UNDELIVERED_HOURS + 1)
    db.session.commit()
    assert f.send_due_reminders()["sent"] == 1


def test_office_sees_the_mail_service_error_number_and_its_meaning(app):
    from types import SimpleNamespace

    from app.services.signing_mail import delivery_failure_reason

    assert "code 406" in delivery_failure_reason(SimpleNamespace(error_code="POSTMARK_406"))
    assert "blocked at the mail service" in delivery_failure_reason(SimpleNamespace(error_code="POSTMARK_406"))
    assert delivery_failure_reason(SimpleNamespace(error_code="POSTMARK_HTTP_500")) == "the mail service refused it, code 500"
    assert delivery_failure_reason(SimpleNamespace(error_code="POSTMARK_TRANSPORT")).startswith("the mail service could not")
    assert delivery_failure_reason(SimpleNamespace(error_code="FAKE_FAIL")) == ""
