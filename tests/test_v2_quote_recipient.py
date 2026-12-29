"""The quote's recipient: ONE resolver names who a quote goes to; the page shows that exact destination before the action and Send
acts on the same answer. A selected contact with no email is never silently replaced by the customer; inactive, changed and
foreign recipients are refused; an old form replayed sends nothing twice while a fresh, deliberate resend works. Captured only:
nothing leaves this machine. Zero skips."""
from __future__ import annotations

import pytest
from lxml import html as lxml_html

from tests.test_v2_field_week_from_seed import week, _Fresh, _ok, _press_send, _login, PHONE  # noqa: F401


def _mk(week, *, contact_email="pat.contact@synthetic.test", client_email="cust.recipient@synthetic.test", contact=True, name="Recipient Co"):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models import Client
    from app.models.company_admin import ClientContact, ClientLocation
    from app.models.user import User
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    c = Client(organization_id=ORG, name=name, email=client_email)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Shop", is_service=True)
    k = ClientContact(organization_id=ORG, client_id=c.id, name="Pat Contact", email=contact_email, is_primary=True) if contact else None
    db.session.add_all([x for x in (loc, k) if x is not None])
    db.session.commit()
    q = qq.create(ORG, user=User.query.filter_by(email=seed.OFFICE[0]).one(), client_id=c.id, location_id=loc.id,
                  contact_id=k.id if k else None, summary="Fix a panel", lines=[{"description": "Panel", "quantity": "1", "unit_price": "100"}],
                  submission_token=f"rc-{name}")
    return q, c, k


def _page(office, qid):
    return lxml_html.fromstring(office.get(f"/service/quotes/{qid}").data)


def _captured(to):
    from app.models.transactional_message import TransactionalMessage
    return TransactionalMessage.query.filter_by(to_email=to).count()


def _old_form(office, qid):
    form = _page(office, qid).xpath("//*[@data-quote-send]//form")[0]
    return form.get("action"), {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@name]")}


def test_page_shows_the_exact_destination_and_send_goes_there(week):
    q, c, k = _mk(week)
    office = week[3]
    page = _page(office, q.id)
    assert page.xpath("//*[@data-recipient-email]")[0].text == "pat.contact@synthetic.test"
    assert "Pat Contact" in page.xpath("//*[@data-recipient]")[0].text_content()
    assert b"Captured, not sent" in _press_send(office, q.id).data
    assert (_captured("pat.contact@synthetic.test"), _captured("cust.recipient@synthetic.test")) == (1, 0)


def test_customer_email_is_used_only_when_the_quote_has_no_contact_and_the_page_says_so(week):
    q, c, k = _mk(week, contact=False, name="No Contact Co")
    office = week[3]
    text = _page(office, q.id).xpath("//*[@data-recipient]")[0].text_content()
    assert "cust.recipient@synthetic.test" in text and "no contact" in text
    _press_send(office, q.id)
    assert _captured("cust.recipient@synthetic.test") == 1


def test_a_selected_contact_with_no_email_is_never_replaced_by_the_customer(week):
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    q, c, k = _mk(week, contact_email=None)
    office = week[3]
    page = _page(office, q.id)
    assert not page.xpath("//*[@data-recipient-email]") and "Pat Contact has no email address" in page.xpath("//*[@data-recipient-none]")[0].text_content()
    assert not page.xpath("//*[@data-quote-send]//form//button[contains(text(),'Send the quote')]")
    assert qq.resolve_recipient(ORG, q)["email"] is None
    # a hand-made POST naming the customer's address is refused too
    r = office.post(f"/service/quotes/{q.id}/send", data={"recipient": "cust.recipient@synthetic.test", "basis": "stale"}, follow_redirects=True)
    assert b"has no email address" in r.data and _captured("cust.recipient@synthetic.test") == 0


def test_link_only_is_explicit_and_sends_no_email(week):
    from app.models.transactional_message import TransactionalMessage
    q, c, k = _mk(week, contact_email=None)
    office = week[3]
    before = TransactionalMessage.query.count()
    r = _press_send(office, q.id)
    assert b"nothing emailed" in r.data.lower() and b"/service-quote/" in r.data
    assert TransactionalMessage.query.count() == before
    # link-only is refused when there IS a recipient
    q2, _, _ = _mk(week, name="Has Email Co")
    r = office.post(f"/service/quotes/{q2.id}/send", data={"mode": "link", "recipient": "", "basis": "stale"}, follow_redirects=True)
    assert b"has a recipient" in r.data and TransactionalMessage.query.count() == before


def test_a_recipient_that_changed_after_the_page_was_opened_is_refused(week):
    from app import db
    q, c, k = _mk(week)
    office = week[3]
    action, data = _old_form(office, q.id)
    k.email = "someone.else@synthetic.test"
    db.session.commit()
    r = office.post(action, data=data, follow_redirects=True)
    assert b"recipient changed" in r.data and (_captured("pat.contact@synthetic.test"), _captured("someone.else@synthetic.test")) == (0, 0)
    assert b"Captured, not sent" in _press_send(office, q.id).data and _captured("someone.else@synthetic.test") == 1


def test_a_deactivated_contact_gets_nothing(week):
    from app import db
    q, c, k = _mk(week)
    office = week[3]
    action, data = _old_form(office, q.id)
    k.is_active = False
    db.session.commit()
    r = office.post(action, data=data, follow_redirects=True)
    assert b"no longer an active contact" in r.data and _captured("pat.contact@synthetic.test") == 0
    assert "no longer an active contact" in _page(office, q.id).xpath("//*[@data-recipient-none]")[0].text_content()


def test_a_foreign_contact_is_refused(week):
    from app import db
    from app.models import Client
    from app.models.company_admin import ClientContact
    from app.models.organization import Organization
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    q, c, k = _mk(week)
    office = week[3]
    other = Client(organization_id=ORG, name="Another customer")
    db.session.add(other)
    db.session.flush()
    k.client_id = other.id                                   # the contact now belongs to a different customer
    db.session.commit()
    page = _page(office, q.id)
    assert "does not belong to this customer" in page.xpath("//*[@data-recipient-none]")[0].text_content()
    r = office.post(f"/service/quotes/{q.id}/send", data={"recipient": "pat.contact@synthetic.test", "basis": "stale"}, follow_redirects=True)
    assert b"does not belong to this customer" in r.data and _captured("pat.contact@synthetic.test") == 0
    k.client_id, k.organization_id = c.id, "ORG-FOREIGN"     # or another company's record entirely
    db.session.commit()
    r = office.post(f"/service/quotes/{q.id}/send", data={"recipient": "pat.contact@synthetic.test", "basis": "stale"}, follow_redirects=True)
    assert b"does not belong to this customer" in r.data and _captured("pat.contact@synthetic.test") == 0


def test_an_identical_post_replayed_captures_once_and_a_fresh_resend_still_works(week):
    q, c, k = _mk(week)
    office = week[3]
    action, data = _old_form(office, q.id)
    assert b"Captured, not sent" in office.post(action, data=data, follow_redirects=True).data
    again = office.post(action, data=data, follow_redirects=True)                 # double press / browser resubmit / old tab
    assert b"already sent from that page" in again.data and _captured("pat.contact@synthetic.test") == 1
    page = _page(office, q.id)
    assert "again" in page.xpath("//*[@data-quote-send]//button")[0].text_content()
    assert b"Captured, not sent" in _press_send(office, q.id).data                # a deliberate resend from the fresh page
    assert _captured("pat.contact@synthetic.test") == 2


def test_a_post_without_the_shown_destination_is_refused(week):
    q, c, k = _mk(week)
    r = week[3].post(f"/service/quotes/{q.id}/send", follow_redirects=True)
    assert b"Nothing was sent" in r.data and _captured("pat.contact@synthetic.test") == 0
