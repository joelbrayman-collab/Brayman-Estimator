"""Office can hand a signing link to the customer itself when email cannot deliver (Joel, 19 Dec 2026).

"Get link to copy or text" shows the signing link and sends no email; the page then shows the link with a Copy button and a
Text button (an sms: link with the note already written). When the last email did not reach the customer the page says
so in red and puts that button in front. Synthetic data only; mail is captured locally."""

from __future__ import annotations

import re
from datetime import datetime
from html import unescape
from urllib.parse import unquote

from app import db
from app.models.signing import SigningEvent, SigningRequest
from app.services.transactional_email import STATUS_FAILED, TransportResult
from tests.auth_fixtures import login_office_user
from tests.test_calisign_esignature_client import (  # noqa: F401  (fixtures)
    SIGNER, _events, _html, _mail, _send_co, _sent_co, app, client,
)
from tests.test_native_signing_sign_a_fg033 import _approved_change_order, _project


def _box(page: str) -> str:
    match = re.search(r'data-signing-invitation="true" value="([^"]+)"', page)
    assert match, "the signing link box is on the page"
    return unescape(match.group(1))


def test_get_link_sends_no_email_and_shows_the_same_link(app, client):
    change_order, request, old_path = _sent_co(app, client)
    before = len(_mail(app, "SIGNING_RESEND", SIGNER[1]))
    page = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert len(_mail(app, "SIGNING_RESEND", SIGNER[1])) == before, "nothing was emailed"
    assert "No email was sent" in page
    url = _box(page)
    new_path = "/" + url.split("/", 3)[-1]
    assert new_path == old_path, "the link already sent keeps working (PR #73)"
    assert "to stop it, void the request" in page, "the office is told how to stop a link"
    signer = app.test_client()
    assert signer.get(new_path).status_code == 200
    assert SigningRequest.query.filter_by(source_record_id=change_order.id).count() == 1
    assert "RESENT" in _events(request.id)
    who = [e.actor_identifier for e in SigningEvent.query.filter_by(signing_request_id=request.id, event_type="RESENT")]
    assert any("no email" in (w or "") for w in who)


def test_link_box_has_a_copy_button_and_a_text_button_with_the_note_written(app, client):
    change_order, request, _old = _sent_co(app, client)
    change_order.project.client.phone = "613 555 0142"
    db.session.commit()
    page = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    url = _box(page)
    assert f'data-calisign-copy="{url}"' in unescape(page) or f'data-calisign-copy="{url}"' in page
    match = re.search(r'data-calisign-sms="(sms:[^"]*)"', page)
    assert match, "a Text button is on the page"
    href = unquote(unescape(match.group(1)))
    assert "?&body=" in href
    assert url in href and "needs your approval" in href
    from tests.auth_fixtures import DEFAULT_OFFICE_DISPLAY_NAME
    first = DEFAULT_OFFICE_DISPLAY_NAME.split(" ")[0]
    assert f"this is {first} from " in href, "the text says who is sending it (whoever is logged in), and the company"
    assert f"There is a Change Order {change_order.number}" in href
    assert f": {change_order.title}." in href, "the description of the change order is in the text"
    assert "Send this only to" in page


def test_without_a_fresh_link_the_page_offers_to_make_one(app, client):
    change_order, request, _old = _sent_co(app, client)
    later = app.test_client()  # a later visit: the link shown right after sending is not kept
    login_office_user(later)
    page = _html(later.get(f"/project-controls/change-orders/{change_order.id}"))
    assert "Get link to copy or text" in page and "data-calisign-get-link" in page
    assert "data-signing-invitation" not in page, "the old link is never stored or shown"
    assert "Resend Invitation" in page


def test_failed_email_shows_a_red_prompt_with_the_button_in_front(app, client):
    class FailingTransport:
        def send(self, payload):
            return TransportResult(status=STATUS_FAILED, provider="fake", error_code="POSTMARK_412")

    app.config["TRANSACTIONAL_EMAIL_TRANSPORT"] = FailingTransport()
    project = _project(name="Mail fails project (synthetic)")
    change_order = _approved_change_order(project, title="Mail fails CO")
    _send_co(client, change_order)
    request = SigningRequest.query.filter_by(source_record_id=change_order.id, document_family="CHANGE_ORDER").one()
    client = app.test_client()
    login_office_user(client)
    page = _html(client.get(f"/project-controls/change-orders/{change_order.id}"))
    assert "data-calisign-email-failed" in page
    assert "The email did not reach the customer" in page
    assert page.count("data-calisign-get-link") == 1, "one button, in front, not repeated"
    got = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert _box(got) and "data-calisign-text" in got
    assert "data-calisign-email-failed" not in got


def test_delivered_email_does_not_show_the_red_prompt(app, client):
    change_order, _request, _old = _sent_co(app, client)
    page = _html(client.get(f"/project-controls/change-orders/{change_order.id}"))
    assert "data-calisign-email-failed" not in page


def test_an_expired_request_is_renewed_and_a_voided_one_gives_no_link(app, client):
    change_order, request, path = _sent_co(app, client)
    request.expires_at = request.expires_at.replace(year=2020)
    db.session.commit()
    client = app.test_client()
    login_office_user(client)
    page = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert "data-signing-invitation" in page, "PR #73: asking again renews an expired, unsigned request"
    db.session.expire_all()
    assert db.session.get(SigningRequest, request.id).expires_at > datetime.utcnow()

    client.post(f"/signing-requests/{request.id}/void", data={"void_reason": "synthetic"}, follow_redirects=True)
    fresh = app.test_client()
    login_office_user(fresh)
    page = _html(fresh.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert "data-signing-invitation" not in page
    assert app.test_client().get(path).status_code in (404, 410), "voiding is how a link is stopped"


def test_text_button_is_built_from_the_customers_record_for_whoever_is_logged_in(app, client):
    """Not tied to any one user: the recipient and the note come from the request and the project's customer."""
    change_order, request, _old = _sent_co(app, client)
    project = change_order.project
    project.client.phone = "613 555 0142"
    db.session.commit()
    other = app.test_client()
    login_office_user(other)
    page = _html(other.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    href = unquote(unescape(re.search(r'data-calisign-sms="(sms:[^"]*)"', page).group(1)))
    assert href.startswith("sms:6135550142?&body=")
    assert 'data-calisign-group-numbers="true"' in page, "the group box is there for the office to add the boss or Ben"
    assert "Hi Robin," in href
    project.client.phone = ""
    db.session.commit()
    page = _html(other.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert 'data-calisign-needs-phone="true"' in page and 'data-calisign-sms=""' in page, "no phone: the Text button cannot open a chat with only the group"
    assert "Add Robin Synthetic Owner's mobile number" in page
    assert 'data-calisign-customer-phone="true"' in page, "the office can type the customer's number right there"


def test_company_default_group_numbers_join_the_customer_in_one_text(app, client):
    change_order, request, _old = _sent_co(app, client)
    change_order.project.client.phone = "613-555-0142"
    db.session.commit()
    app.config["CO_TEXT_GROUP_NUMBERS"] = "+1 (613) 555-0100; 613 555 0142, not a number, 12"
    other = app.test_client()
    login_office_user(other)
    page = _html(other.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    href = unquote(unescape(re.search(r'data-calisign-sms="(sms:[^"]*)"', page).group(1)))
    recipients = href[len("sms:"):href.index("?")]
    assert recipients == "6135550142,+16135550100", "customer first, the boss next, duplicates and junk dropped"


def test_a_group_with_only_ben_never_becomes_a_ben_only_chat(app, client):
    change_order, request, _old = _sent_co(app, client)
    change_order.project.client.phone = ""
    db.session.commit()
    app.config["CO_TEXT_GROUP_NUMBERS"] = "613 555 0100"
    other = app.test_client()
    login_office_user(other)
    page = _html(other.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert 'data-calisign-sms=""' in page and 'href="#"' in page
    assert [p["number"] for p in _default_people(page)] == ["6135550100"], "the group still joins once the customer's number is there"


def test_text_stays_off_until_the_group_is_confirmed(app, client):
    change_order, request, _old = _sent_co(app, client)
    change_order.project.client.phone = "613 555 0142"
    db.session.commit()
    page = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    assert "Group chat members" in page and 'data-calisign-confirm-group="true"' in page
    tag = re.search(r'<a [^>]*data-calisign-text="true"[^>]*>', page).group(0)
    assert 'aria-disabled="true"' in tag and 'data-calisign-needs-confirm="true"' in tag and 'href="#"' in tag
    assert "Robin Synthetic Owner (customer)" not in page, "the list is drawn by the page script from the numbers shown"
    assert 'data-calisign-my-name="' in page, "your own name is shown in the list as the sender"


COMPANY_GROUP = "Joel Brayman=(613) 867-6928, Ben Brayman=613 668 5921"


def _default_people(page: str) -> list:
    import json

    raw = re.search(r"data-calisign-default-people='([^']*)'", page).group(1)
    return json.loads(unescape(raw))


def test_company_group_leaves_out_whoever_is_sending(app):
    from app.services.calisign import sms_default_people, sms_recipients

    app.config["CO_TEXT_GROUP_NUMBERS"] = COMPANY_GROUP
    with app.test_request_context():
        assert [p["name"] for p in sms_default_people("Ben Brayman")] == ["Joel Brayman"]
        assert [p["name"] for p in sms_default_people("Joel Brayman")] == ["Ben Brayman"]
        assert [p["name"] for p in sms_default_people("Joel")] == ["Ben Brayman"], "a one-word name is the entry's first name"
        assert [p["name"] for p in sms_default_people("Ben Smith")] == ["Joel Brayman", "Ben Brayman"], "a different Ben is not skipped"
        assert [p["name"] for p in sms_default_people("Office Test User")] == ["Joel Brayman", "Ben Brayman"]
        assert sms_recipients("613 555 0142", sender_name="Ben Brayman") == "6135550142,6138676928"
        assert sms_recipients("613 555 0142", sender_name="Joel Brayman") == "6135550142,6136685921"


def test_the_page_carries_the_company_group_for_the_logged_in_sender(app, client):
    change_order, request, _old = _sent_co(app, client)
    change_order.project.client.phone = "613 555 0142"
    db.session.commit()
    app.config["CO_TEXT_GROUP_NUMBERS"] = COMPANY_GROUP
    page = _html(client.post(f"/signing-requests/{request.id}/link", follow_redirects=True))
    people = _default_people(page)
    assert [p["name"] for p in people] == ["Joel Brayman", "Ben Brayman"], "the test user is neither, so both are in"
    href = unquote(unescape(re.search(r'data-calisign-sms="(sms:[^"]*)"', page).group(1)))
    assert href.startswith("sms:6135550142,6138676928,6136685921?&body=")
