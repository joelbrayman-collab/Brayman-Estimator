from datetime import datetime, timedelta

from tests.test_proposal_send_status import app, client, _send, _signed_off_proposal, PA, db
from app.services import transactional_email as mail
from tests.test_v2_field_week_from_seed import week  # noqa: F401


def test_custom_reminder_preserves_invitation_and_rejects_replay(app, client, monkeypatch):
    p = _signed_off_proposal(client)
    payloads = []
    def capture(payload):
        payloads.append(payload)
        return mail.TransportResult(status=mail.STATUS_LOCAL_CAPTURED, provider=mail.PROVIDER_LOCAL)
    monkeypatch.setattr(mail.LocalCaptureTransport, "send", lambda self, payload: capture(payload))
    page = _send(client, p)
    assert "data-proposal-reminder" in page
    assert len(payloads) == 1
    link = PA.current_link(p)
    before = (link.id, link.sent_at, link.expires_at, link.view_count)
    path = f"/proposals/{p.id}/reminder"
    form = dict(reminder_version=f"{link.id}-0", subject="Timing", message="Hi!\n<check> timing",
                client_email="wrong@example.invalid")
    for bad in [dict(subject="Test\nBcc: another"), dict(message=" "), dict(reminder_version="other")]:
        client.post(path, data={**form, **bad})
    assert len(payloads) == 1
    page = client.post(path, data=form, follow_redirects=True).get_data(as_text=True)
    assert "Reminder captured for testing" in page
    client.post(path, data=form)
    assert len(payloads) == 2
    original, sent = payloads
    assert sent.to_email == original.to_email and sent.cc_emails == original.cc_emails
    assert sent.subject == "Timing" and form["message"] in sent.text_body
    assert "&lt;check&gt;" in sent.html_body
    assert original.variables["invitation_url"] in sent.text_body
    assert original.variables["invitation_url"] in sent.html_body
    assert before == (link.id, link.sent_at, link.expires_at, link.view_count)
    state = PA.reminder_context(p)
    form["reminder_version"] = state["version"]
    link.expires_at = datetime.utcnow() - timedelta(days=1)
    db.session.commit()
    assert PA.reminder_context(p) is None
    client.post(path, data=form)
    assert len(payloads) == 2


def test_concurrent_custom_reminders_send_once_per_version(week):
    from flask_login import login_user
    from app.models.user import User
    from app.models.transactional_message import TransactionalMessage
    from tests.test_proposal_client_acceptance import _version
    from tests.test_v2_field_week_from_seed import _login
    from tests.test_v2_quote_customer_answer import _race

    seed, _, app, office, _, _ = week
    sent = []

    class Capture:
        def send(self, payload):
            sent.append(payload)
            return mail.TransportResult(status=mail.STATUS_LOCAL_CAPTURED, provider=mail.PROVIDER_LOCAL)

    app.config["TRANSACTIONAL_EMAIL_TRANSPORT"] = Capture()
    with app.test_request_context("/"):
        owner = User.query.filter_by(email=seed.OFFICE[0]).one()
        login_user(owner)
        _, version = _version("EST-REM-RACE")
        proposal = PA.sign_off_estimate(version, user=owner)
        PA.send_proposal_to_client(proposal, user=owner, client_name="Test", client_email="test@example.invalid")
        path = f"/proposals/{proposal.id}/reminder"
        state = PA.reminder_context(proposal)
        link_id = str(state["link"].id)
        data = dict(subject="Follow up", message="Confirm dates", reminder_version=state["version"])

    def submit():
        client = app.test_client()
        _login(client, app, seed.OFFICE[0])
        return client.post(path, data=data).status_code

    assert _race([submit, submit]) == [302, 302]
    assert len(sent) == 2  # The invitation and one reminder.
    rows = TransactionalMessage.query.filter_by(related_type="proposal_reminder", related_id=link_id)
    data["reminder_version"] = f"{link_id}-{rows.one().id}"
    assert office.post(path, data=data).status_code == 302
    assert len(sent) == 3 and rows.count() == 2
