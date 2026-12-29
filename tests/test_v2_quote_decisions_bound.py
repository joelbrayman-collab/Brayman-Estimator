"""Office Accept, Decline, Mark as sent and Change are bound to the quote the form SHOWED. Real served forms are used throughout:
a form shown at $100, the quote then changed to $275 (or reworded at the same price) from another page, and the OLD form submitted
must change nothing; a missing review state is refused; a fresh form works once; replays are harmless; a parallel change and
acceptance end in exactly one consistent answer. Synthetic; nothing is sent. Zero skips."""
from __future__ import annotations

import hashlib
import json
import threading

import pytest
from lxml import html as lxml_html

from tests.quote_form_support import served_basis
from tests.test_v2_field_week_from_seed import week, _login  # noqa: F401
from tests.test_v2_quote_recipient import _mk

FORMS = {"accept": ("/accept", {"accepted_by": "Pat Contact", "how": "Phone"}),
         "decline": ("/decline", {"reason": "Too dear"}),
         "sent": ("/sent", {})}


def _q(qid):
    from app import db
    from app.models.quick_quote import QuickQuote
    db.session.expire_all()
    return db.session.get(QuickQuote, qid)


def _change(office, qid, price="275", summary="Fix a panel", details=""):
    r = office.post(f"/service/quotes/{qid}/edit", follow_redirects=True, data={
        "basis": served_basis(office, qid, "edit"), "summary": summary, "details": details,
        "line_description": ["Panel"], "line_quantity": ["1"], "line_price": [price]})
    assert b"Quote changed" in r.data, r.data[-600:]


def _post(office, qid, kind, basis, **extra):
    path, data = FORMS[kind]
    body = dict(data, **extra)
    if basis is not None:
        body["basis"] = basis
    return office.post(f"/service/quotes/{qid}{path}", data=body, follow_redirects=True)


def _unanswered(qid, price="275"):
    q = _q(qid)
    from app.models.quick_quote import QuickQuoteLink
    assert q.status == "DRAFT" and q.accepted_by_name is None and q.decline_reason is None and not q.issued_json
    assert [float(l.unit_price) for l in q.lines] == [float(price)]
    assert QuickQuoteLink.query.filter_by(quote_id=qid).count() == 0


@pytest.mark.parametrize("kind", ["accept", "decline", "sent"])
def test_an_old_form_after_the_price_changed_changes_nothing(week, kind):
    q, c, k = _mk(week, name=f"Stale {kind} Co")
    office = week[3]
    old = served_basis(office, q.id, kind)                       # the form as served at $100
    _change(office, q.id, price="275")                           # edited to $275 "elsewhere"
    r = _post(office, q.id, kind, old)
    assert b"changed or answered after you opened this page" in r.data
    _unanswered(q.id)                                            # still the new draft at 275: no side effect at all
    again = _post(office, q.id, kind, old)                       # a retry of the same old form is refused the same way
    assert b"changed or answered after you opened this page" in again.data
    _unanswered(q.id)


@pytest.mark.parametrize("kind", ["accept", "decline", "sent"])
def test_unchanged_price_but_changed_scope_is_still_refused(week, kind):
    q, c, k = _mk(week, name=f"Scope {kind} Co")
    office = week[3]
    old = served_basis(office, q.id, kind)
    _change(office, q.id, price="100", summary="Fix a panel AND rewire the shed", details="Added scope")
    assert b"changed or answered after you opened this page" in _post(office, q.id, kind, old).data
    q2 = _q(q.id)
    assert q2.status == "DRAFT" and "rewire the shed" in q2.summary and not q2.issued_json


@pytest.mark.parametrize("kind", ["accept", "decline", "sent"])
def test_a_missing_or_blank_review_state_is_refused_without_side_effects(week, kind):
    q, c, k = _mk(week, name=f"Missing {kind} Co")
    office = week[3]
    for basis in (None, "", "not-a-real-state"):
        assert b"changed or answered after you opened this page" in _post(office, q.id, kind, basis).data
    _unanswered(q.id, price="100")


def test_a_fresh_form_after_the_change_works_once_and_a_replay_is_harmless(week):
    q, c, k = _mk(week, name="Fresh Phone Co")
    office = week[3]
    _change(office, q.id, price="275")
    fresh = served_basis(office, q.id, "accept")
    ok = _post(office, q.id, "accept", fresh)
    assert b"Acceptance recorded" in ok.data
    first = _q(q.id)
    assert first.status == "ACCEPTED" and first.accepted_by_name == "Pat Contact"
    snap = json.loads(first.issued_json)
    assert snap["subtotal"] == "275.00" and first.accepted_sha256 == first.issued_sha256   # what was accepted is the $275 quote
    stamp = first.accepted_at
    assert b"changed or answered after you opened this page" in _post(office, q.id, "accept", fresh).data
    assert _q(q.id).accepted_at == stamp                          # the replay changed nothing
    # the other two old forms cannot undo it either
    for kind in ("decline", "sent"):
        assert b"changed or answered" in _post(office, q.id, kind, fresh).data
    assert _q(q.id).status == "ACCEPTED"


def test_the_change_form_itself_is_bound(week):
    q, c, k = _mk(week, name="Edit Bound Co")
    office = week[3]
    old = served_basis(office, q.id, "edit")
    _change(office, q.id, price="275")                            # someone else changes it first
    r = office.post(f"/service/quotes/{q.id}/edit", follow_redirects=True, data={
        "basis": old, "summary": "Stale overwrite", "line_description": ["Panel"], "line_quantity": ["1"], "line_price": ["999"]})
    assert b"changed or answered after you opened this page" in r.data
    _unanswered(q.id)
    assert _q(q.id).summary == "Fix a panel"


def test_a_form_for_a_sent_quote_goes_stale_when_it_is_changed_and_sent_again(week):
    from tests.test_v2_field_week_from_seed import _press_send
    q, c, k = _mk(week, name="Sent Edit Co")
    office = week[3]
    _press_send(office, q.id)
    assert _q(q.id).status == "SENT"
    old = served_basis(office, q.id, "accept")
    _change(office, q.id, price="275")                            # a SENT quote goes back to draft, old link revoked
    assert b"changed or answered after you opened this page" in _post(office, q.id, "accept", old).data
    assert _q(q.id).status == "DRAFT"


def test_another_company_and_a_hand_made_basis_cannot_decide_a_quote(week):
    from app.services import quick_quotes as qq
    q, c, k = _mk(week, name="Foreign Co")
    from app.models.user import User
    user = User.query.filter_by(email=week[0].OFFICE[0]).one()
    with pytest.raises(Exception, match="Not found"):
        qq.record_acceptance("ORG-SYNTH-8", q.id, user=user, accepted_by="x", how="y", expect_basis="whatever")
    with pytest.raises(Exception, match="changed or answered"):
        qq.record_decline(q.organization_id, q.id, user=user, reason="x", expect_basis="whatever")
    assert _q(q.id).status == "DRAFT"


@pytest.mark.parametrize("trial", range(4))
def test_parallel_change_and_acceptance_end_in_one_consistent_answer(week, trial):
    seed, out, app, office, tech, public = week
    q, c, k = _mk(week, name=f"Parallel {trial} Co")
    accept_basis, edit_basis = served_basis(office, q.id, "accept"), served_basis(office, q.id, "edit")
    sessions = []
    for _ in range(2):
        s = app.test_client()
        _login(s, app, seed.OFFICE[0])
        sessions.append(s)
    jobs = [(f"/service/quotes/{q.id}/accept", {"accepted_by": "Pat Contact", "how": "Phone", "basis": accept_basis}),
            (f"/service/quotes/{q.id}/edit", {"basis": edit_basis, "summary": "Fix a panel", "details": "",
                                              "line_description": ["Panel"], "line_quantity": ["1"], "line_price": ["275"]})]
    barrier, done = threading.Barrier(2), [None, None]

    def go(i):
        barrier.wait(timeout=20)
        done[i] = sessions[i].post(*[jobs[i][0]], data=jobs[i][1]).status_code

    threads = [threading.Thread(target=go, args=(i,)) for i in range(2)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    final = _q(q.id)
    # the acceptance always redirects; the change redirects when it won and is shown a refusal (200) when the acceptance won
    assert done == [302, 302 if final.status == "DRAFT" else 200]
    assert final.status in ("DRAFT", "ACCEPTED")
    prices = [float(l.unit_price) for l in final.lines]
    if final.status == "ACCEPTED":                                # the acceptance won: the $100 quote, frozen and accepted, edit refused
        assert prices == [100.0] and json.loads(final.issued_json)["subtotal"] == "100.00" and final.accepted_sha256 == final.issued_sha256
    else:                                                         # the change won: a $275 draft, nothing accepted
        assert final.status == "DRAFT" and prices == [275.0] and final.accepted_by_name is None and not final.issued_json
