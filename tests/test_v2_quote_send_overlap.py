"""Overlapping Send presses on the quote page, on a FILE SQLite database with separate signed-in sessions (threads released by a
Barrier immediately before posting the identical URL and data). One claim is made before anything is captured, so exactly one link
and one message result; a replayed link-only form never replaces the first link; a form shown before the price changed refuses;
deliberate fresh resends and retries after a failure still work. Captured only. Zero skips."""
from __future__ import annotations

import threading

import pytest
from lxml import html as lxml_html

from tests.test_v2_field_week_from_seed import week, _login, _press_send  # noqa: F401
from tests.test_v2_quote_recipient import _captured, _mk, _old_form, _page


def _sessions(week, n=2):
    seed, out, app, *_ = week
    clients = [app.test_client() for _ in range(n)]
    for c in clients:
        _login(c, app, seed.OFFICE[0])
    return clients


def _race(clients, action, data):
    """Every session posts the identical url and data at the same instant. Returns the response status codes and bodies."""
    barrier, results = threading.Barrier(len(clients)), [None] * len(clients)

    def go(i, c):
        barrier.wait(timeout=20)
        r = c.post(action, data=dict(data), follow_redirects=False)
        results[i] = (r.status_code, r.headers.get("Location"))

    threads = [threading.Thread(target=go, args=(i, c)) for i, c in enumerate(clients)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert all(r is not None for r in results), "a session did not finish"
    return results


def _live_links(qid):
    from app import db
    from app.models.quick_quote import QuickQuoteLink
    db.session.expire_all()
    return QuickQuoteLink.query.filter_by(quote_id=qid, revoked_at=None).count(), QuickQuoteLink.query.filter_by(quote_id=qid).count()


@pytest.mark.parametrize("trial", range(5))
def test_parallel_identical_send_of_a_draft_captures_one_message_and_makes_one_link(week, trial):
    q, c, k = _mk(week, name=f"Race Draft {trial}")
    office = week[3]
    action, data = _old_form(office, q.id)
    results = _race(_sessions(week), action, data)
    assert [r[0] for r in results] == [302, 302]                                  # both are polite redirects
    assert _captured("pat.contact@synthetic.test") == 1
    assert _live_links(q.id) == (1, 1)                                            # exactly one link was ever made


@pytest.mark.parametrize("trial", range(3))
def test_parallel_identical_resend_of_an_already_sent_quote_adds_exactly_one(week, trial):
    q, c, k = _mk(week, name=f"Race Sent {trial}")
    office = week[3]
    assert b"Captured, not sent" in _press_send(office, q.id).data
    assert _captured("pat.contact@synthetic.test") == 1
    action, data = _old_form(office, q.id)                                        # the fresh page: "Send the quote again"
    _race(_sessions(week), action, data)
    assert _captured("pat.contact@synthetic.test") == 2                           # one deliberate resend, not two
    assert _live_links(q.id) == (1, 2)


def test_parallel_link_only_replay_makes_one_link_and_the_first_still_opens(week):
    q, c, k = _mk(week, contact_email=None, name="Race Link")
    office = week[3]
    action, data = _old_form(office, q.id)
    _race(_sessions(week), action, data)
    assert _live_links(q.id) == (1, 1)
    # the one link works: its credential is in the flash of the winner; read it from a deliberate replay-free path
    from app.models.quick_quote import QuickQuoteLink
    assert QuickQuoteLink.query.filter_by(quote_id=q.id).one().revoked_at is None


def test_replayed_link_only_form_does_not_replace_the_first_link(week):
    import re
    q, c, k = _mk(week, contact_email=None, name="Replay Link")
    office, public = week[3], week[5]
    action, data = _old_form(office, q.id)
    first = office.post(action, data=data, follow_redirects=True)
    cred = re.search(rb"/service-quote/([^\s<\"']+)", first.data).group(1).decode()
    again = office.post(action, data=data, follow_redirects=True)                 # browser resubmit / old tab
    assert b"already sent from that page" in again.data and b"/service-quote/" not in again.data
    assert _live_links(q.id) == (1, 1)
    assert public.get(f"/service-quote/{cred}").status_code == 200                # the first link still opens
    # a deliberate fresh link-only press does replace it, on purpose
    assert b"/service-quote/" in _press_send(office, q.id).data
    assert _live_links(q.id) == (1, 2)


def test_a_send_form_shown_before_the_price_was_edited_refuses(week):
    from app import db
    from app.models.quick_quote import QuickQuote
    from app.services import quick_quotes as qq
    from app.models.user import User
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    q, c, k = _mk(week, name="Price Edit Co")
    seed, office = week[0], week[3]
    action, data = _old_form(office, q.id)
    qq.edit(ORG, q.id, user=User.query.filter_by(email=seed.OFFICE[0]).one(), lines=[{"description": "Panel", "quantity": "1", "unit_price": "275"}])
    r = office.post(action, data=data, follow_redirects=True)
    assert b"changed after you opened it" in r.data and _captured("pat.contact@synthetic.test") == 0
    assert _live_links(q.id) == (0, 0)
    assert b"Captured, not sent" in _press_send(office, q.id).data                  # the reviewed 275 quote goes out
    db.session.expire_all()
    import json
    assert json.loads(QuickQuote.query.get(q.id).issued_json)["lines"][0]["unit_price"] == "275.00"
    assert _captured("pat.contact@synthetic.test") == 1


def test_a_send_form_shown_before_a_sent_quote_was_edited_refuses_and_the_old_link_stays_dead(week):
    from app import db
    from app.services import quick_quotes as qq
    from app.models.user import User
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    q, c, k = _mk(week, name="Edit Sent Co")
    seed, office = week[0], week[3]
    _press_send(office, q.id)
    action, data = _old_form(office, q.id)
    qq.edit(ORG, q.id, user=User.query.filter_by(email=seed.OFFICE[0]).one(), lines=[{"description": "Panel", "quantity": "1", "unit_price": "275"}])
    r = office.post(action, data=data, follow_redirects=True)
    assert b"changed after you opened it" in r.data and _captured("pat.contact@synthetic.test") == 1
    assert _live_links(q.id) == (0, 1)                                              # the edit already revoked the old link


def test_a_failed_delivery_can_be_retried_from_a_fresh_page_and_a_stale_form_still_refuses(week, monkeypatch):
    from app.services import transactional_email as tx
    q, c, k = _mk(week, name="Retry Co")
    office = week[3]
    action, data = _old_form(office, q.id)
    real = tx.send_transactional_message
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("mail pipeline down (synthetic)")
        return real(*a, **k)

    monkeypatch.setattr(tx, "send_transactional_message", flaky)
    with pytest.raises(RuntimeError):
        office.post(action, data=data)
    assert _captured("pat.contact@synthetic.test") == 0
    stale = office.post(action, data=data, follow_redirects=True)                   # the same old form: its link already exists
    assert b"already sent from that page" in stale.data and _captured("pat.contact@synthetic.test") == 0
    assert b"Captured, not sent" in _press_send(office, q.id).data                  # a fresh page retries and delivers
    assert _captured("pat.contact@synthetic.test") == 1
