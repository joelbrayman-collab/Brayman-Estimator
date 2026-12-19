"""Waiting-for-Ben banner, 2-day reminders, hold switch and the red Needs Attention item (Joel, 18 Dec 2026)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app import create_app, db
from app.models.client import Client
from app.models.project import Project
from app.models.transactional_message import TEMPLATE_CO_REVIEW_NOTICE, TransactionalMessage
from app.models.user import User
from tests.auth_fixtures import ensure_office_user
from app.project_controls.services import add_change_order_item, create_change_order
from app.services.change_order_meta import get_review_hold, list_change_order_history, set_review_hold
from app.services.change_order_review import (
    review_reminder_days,
    review_waiting,
    send_change_order_review_notice_result,
    send_due_review_reminders,
    start_reminder_sweeper,
)

ORG = "ORG-001"


@pytest.fixture
def app(tmp_path):
    application = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "SECRET_KEY": "test-secret-key",
        "WTF_CSRF_ENABLED": False,
        "MAIL_CAPTURE_ROOT": str(tmp_path),
        "CHANGE_ORDER_REVIEWER_EMAIL": "ben@brayman.ca",
        "CHANGE_ORDER_REVIEWER_NAME": "Ben",
    })
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


def _user():
    from app.models.user import UserMembership
    from app.models.organization import Organization

    user = ensure_office_user()
    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=ORG).one()
    db.session.get(Organization, ORG).instance_owner_membership_id = membership.id
    db.session.commit()
    return user


def _emailed_co(title="Skylight"):
    customer = Client(name="Bart Geleynse", email="bart@example.com", organization_id=ORG)
    db.session.add(customer)
    db.session.flush()
    project = Project(name="Geleynse Kitchen Reno", client_id=customer.id, organization_id=ORG)
    db.session.add(project)
    db.session.commit()
    co = create_change_order(project=project, title=title, tax_percent=13)
    add_change_order_item(co, description="Skylight curb", quantity=1, unit="ls", unit_price=850)
    result = send_change_order_review_notice_result(co, sender_name="Joel", creator_email="joel@brayman.ca")
    assert result.sent
    return co


def _backdate(co, days):
    for msg in TransactionalMessage.query.filter_by(template_id=TEMPLATE_CO_REVIEW_NOTICE, related_id=str(co.id)):
        msg.created_at = msg.created_at - timedelta(days=days)
    db.session.commit()


def _review_mail_count(co):
    return TransactionalMessage.query.filter_by(template_id=TEMPLATE_CO_REVIEW_NOTICE, related_id=str(co.id)).count()


def test_banner_says_emailed_and_waiting_for_ben(app):
    co = _emailed_co()
    client = app.test_client()
    user = _user()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
        sess["_fresh"] = True
    html = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "Emailed to Ben for Review and Approval - waiting for Ben" in html
    assert "Sent to Ben for Review —" not in html
    assert "reminder every 2 days until done" in html


def test_no_reminder_before_two_days_then_one_every_two_days(app):
    co = _emailed_co()
    start = datetime.utcnow()
    assert send_due_review_reminders(now=start + timedelta(days=1, hours=23))["sent"] == 0
    assert _review_mail_count(co) == 1
    assert send_due_review_reminders(now=start + timedelta(days=2, minutes=1))["sent"] == 1
    assert _review_mail_count(co) == 2
    # the same sweep run again straight away does not email twice
    assert send_due_review_reminders()["sent"] == 0
    assert _review_mail_count(co) == 2
    # two more days pass: the next reminder goes to Ben again
    _backdate(co, 2)
    assert send_due_review_reminders()["sent"] == 1
    assert _review_mail_count(co) == 3
    last = TransactionalMessage.query.filter_by(template_id=TEMPLATE_CO_REVIEW_NOTICE, related_id=str(co.id)).order_by(
        TransactionalMessage.id.desc()).first()
    assert last.to_email == "ben@brayman.ca"
    actions = [h["action"] for h in list_change_order_history(co)]
    assert actions.count("review_reminder") == 2


def test_hold_stops_reminders_and_release_resumes_them(app):
    co = _emailed_co()
    set_review_hold(co, True, actor="Joel")
    assert get_review_hold(co)["by"] == "Joel"
    far = datetime.utcnow() + timedelta(days=10)
    summary = send_due_review_reminders(now=far)
    assert summary["sent"] == 0 and summary["held"] == 1
    assert review_waiting(co, ORG, now=far).hold is not None
    set_review_hold(co, False, actor="Joel")
    assert get_review_hold(co) is None
    assert send_due_review_reminders(now=far)["sent"] == 1


def test_reminders_stop_once_it_is_sent_to_the_customer_or_closed(app):
    co = _emailed_co()
    co.status = "Cancelled"
    db.session.commit()
    assert review_waiting(co, ORG) is None
    assert send_due_review_reminders(now=datetime.utcnow() + timedelta(days=9))["sent"] == 0


def test_reminders_can_be_switched_off(app):
    app.config["CO_REVIEW_REMINDER_DAYS"] = 0
    co = _emailed_co()
    assert review_reminder_days() == 0
    assert send_due_review_reminders(now=datetime.utcnow() + timedelta(days=9)) ["sent"] == 0
    assert _review_mail_count(co) == 1


def test_reminder_email_says_how_long_it_has_waited(app, tmp_path):
    co = _emailed_co()
    before = {p.name for p in tmp_path.rglob("*") if p.is_file()}
    send_due_review_reminders(now=datetime.utcnow() + timedelta(days=2, minutes=1))
    new_files = [p for p in tmp_path.rglob("*") if p.is_file() and p.name not in before]
    text = "\n".join(p.read_text(errors="ignore") for p in new_files)
    assert "Reminder" in text and "waiting 2 day(s)" in text
    assert "every 2 days until it is approved and sent" in text


def _attention_items(app, viewer):
    from app.services.needs_attention import assemble

    with app.test_request_context("/"):
        return [i for i in assemble(ORG, viewer, today=date.today())["items"] if i["provider"] == "co_review_waiting"]


def test_needs_attention_is_not_red_on_day_one_and_red_from_day_two(app):
    viewer = _user()
    co = _emailed_co()
    items = _attention_items(app, viewer)
    assert len(items) == 1 and items[0]["urgency"] != "overdue"
    assert "waiting for Ben's review and approval" in items[0]["what"]
    _backdate(co, 2)
    items = _attention_items(app, viewer)
    assert len(items) == 1 and items[0]["urgency"] == "overdue"
    assert items[0]["href"].endswith(f"/change-orders/{co.id}")


def test_needs_attention_drops_held_and_sent_change_orders(app):
    viewer = _user()
    co = _emailed_co()
    _backdate(co, 5)
    assert _attention_items(app, viewer)
    set_review_hold(co, True, actor="Joel")
    assert _attention_items(app, viewer) == []
    set_review_hold(co, False, actor="Joel")
    assert _attention_items(app, viewer)
    co.status = "Cancelled"
    db.session.commit()
    assert _attention_items(app, viewer) == []


def test_ben_sees_it_as_waiting_for_him(app):
    ben = ensure_office_user(email="ben@brayman.ca", display_name="Ben")
    _emailed_co()
    items = _attention_items(app, ben)
    assert items and "waiting for your review and approval" in items[0]["what"]


def test_hold_toggle_route_and_banner(app):
    co = _emailed_co()
    user = _user()
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
        sess["_fresh"] = True
    client.post(f"/project-controls/change-orders/{co.id}/review-hold", data={"held": "1"})
    html = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="on_hold"' in html
    assert "data-co-review-hold-toggle=\"release\"" in html
    client.post(f"/project-controls/change-orders/{co.id}/review-hold", data={"held": "0"})
    html = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-review-status="sent_to_ben"' in html
    assert "data-co-review-hold-toggle=\"hold\"" in html


def test_the_reminder_thread_never_starts_under_testing(app):
    app.config["CO_REMINDERS_AUTORUN"] = "1"
    assert start_reminder_sweeper(app) is False


def test_cli_sends_due_reminders(app):
    co = _emailed_co()
    _backdate(co, 3)
    result = app.test_cli_runner().invoke(args=["co-review", "send-reminders"])
    assert result.exit_code == 0, result.output
    assert "sent=1" in result.output


def test_office_can_approve_and_send_without_ben(app):
    """Joel, 19 Dec 2026: if Ben is in the field and asks the office to send it, Ben cannot be a blocker."""
    from app.services.change_order_review import is_change_order_sent

    user = _user()
    customer = Client(name="Allen Jacques", email="allen@example.com", organization_id=ORG)
    db.session.add(customer)
    db.session.flush()
    project = Project(name="Jacques Garage", client_id=customer.id, organization_id=ORG)
    db.session.add(project)
    db.session.commit()
    co = create_change_order(project=project, title="Window upgrade", tax_percent=13)
    add_change_order_item(co, description="Windows", quantity=1, unit="ls", unit_price=3515.35)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
        sess["_fresh"] = True
    page = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert 'data-co-office-send="true"' in page and "Approve and send to customer" in page
    assert 'value="allen@example.com"' in page
    # refused without the confirm tick
    r = client.post(f"/project-controls/change-orders/{co.id}/approve-and-send",
                    data={"signer_name": "Allen Jacques", "signer_email": "allen@example.com"}, follow_redirects=True)
    assert "Confirm this is ready to send" in r.get_data(as_text=True)
    assert not is_change_order_sent(co.id, ORG)
    r = client.post(f"/project-controls/change-orders/{co.id}/approve-and-send",
                    data={"signer_name": "Allen Jacques", "signer_email": "allen@example.com",
                          "confirm_ready": "yes", "expiry_days": "14"}, follow_redirects=True)
    html = r.get_data(as_text=True)
    assert "Approved and sent to Allen Jacques" in html
    db.session.refresh(co)
    assert co.status == "Approved" and is_change_order_sent(co.id, ORG)
    assert any(h["action"] == "approve_and_send" and "office page" in h["actor"] for h in list_change_order_history(co))
    # the panel is gone once it is sent, and no review email to Ben was needed
    assert 'data-co-office-send="true"' not in html
    assert _review_mail_count(co) == 0
