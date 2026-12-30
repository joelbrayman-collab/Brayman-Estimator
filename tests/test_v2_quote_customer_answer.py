"""The customer's answer on the public quote page, and Office phone acceptance. The page posts exactly one explicit Accept or
Decline; an absent, blank, unknown or repeated answer is refused and changes nothing (it can never become a decline). The link and
status are re-read under the same durable claim the Office actions use, so a parallel Office edit or a parallel answer is seen
before anything is recorded. An Office phone acceptance of a draft freezes and accepts in one transaction. Synthetic, local, a FILE
SQLite database for the races, nothing sent. Zero skips."""
from __future__ import annotations

import threading

import pytest
from lxml import html as lxml_html
from werkzeug.datastructures import MultiDict

from tests.test_v2_field_week_from_seed import week  # noqa: F401
from tests.test_v2_quote_recipient import _mk

ORG = "ORG-SYNTH-7"


def _org():
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    return DEFAULT_ORGANIZATION_ID


def _office_user(seed):
    from app.models.user import User
    return User.query.filter_by(email=seed.OFFICE[0]).one()


def _sent(week, name):
    """A quote that was really sent, and the credential the customer was given."""
    seed = week[0]
    from app.services import quick_quotes as qq
    q, c, k = _mk(week, name=name)
    link = qq.send_to_customer(_org(), q.id, user=_office_user(seed), base_url="http://x")["link"]
    return q, link.rsplit("/", 1)[1]


def _fresh(qid):
    from app import db
    from app.models.quick_quote import QuickQuote
    db.session.expire_all()
    return db.session.get(QuickQuote, qid)


def _served_form(app, cred):
    """The answer form exactly as the customer's phone received it."""
    page = lxml_html.fromstring(app.test_client().get(f"/service-quote/{cred}").data)
    form = page.xpath("//form[@data-answer-form]")[0]
    return form.get("action"), form


def _press(app, cred, button, *, name="Dr. Birch", agree=True, reason=""):
    """Press one of the served buttons the way a browser does: text fields, the ticked box, and only the clicked button."""
    action, form = _served_form(app, cred)
    buttons = {b.get("value"): b.get("name") for b in form.xpath(".//button[@type='submit']")}
    assert set(buttons) == {"accept", "decline"}, buttons
    data = {"customer_name": name, "reason": reason, buttons[button]: button}
    if agree:
        data["agree"] = "yes"
    return app.test_client().post(action, data=data)


def _untouched(qid):
    q = _fresh(qid)
    assert (q.status, q.accepted_by_name, q.accepted_at, q.decline_reason) == ("SENT", None, None, None)


def test_the_served_form_accepts_and_declines_once_with_the_terms_that_were_shown(week):
    app = week[2]
    q, cred = _sent(week, "Form Accept")
    issued = _fresh(q.id).issued_sha256
    assert b"Thank you" in _press(app, cred, "accept").data or _fresh(q.id).status == "ACCEPTED"
    done = _fresh(q.id)
    assert (done.status, done.accepted_by_name, done.accepted_method, done.accepted_sha256) == ("ACCEPTED", "Dr. Birch", "LINK", issued)
    at = done.accepted_at
    again = app.test_client().post(f"/service-quote/{cred}/answer",         # a retry or a second tab still holding the old form
                                   data={"customer_name": "Dr. Birch", "answer": "decline", "reason": "changed my mind"})
    assert again.status_code == 400 and b"already been answered" in again.data
    assert _fresh(q.id).status == "ACCEPTED" and _fresh(q.id).accepted_at == at and _fresh(q.id).decline_reason is None
    q2, cred2 = _sent(week, "Form Decline")
    _press(app, cred2, "decline", reason="Too dear")
    d = _fresh(q2.id)
    assert (d.status, d.decline_reason, d.accepted_by_name) == ("DECLINED", "Too dear", None)


BAD_BODIES = {
    "no answer at all": [("customer_name", "Dr. Birch"), ("agree", "yes")],
    "blank answer": [("customer_name", "Dr. Birch"), ("answer", "")],
    "unknown answer": [("customer_name", "Dr. Birch"), ("answer", "maybe")],
    "wrong case": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("answer", "ACCEPT")],
    "padded answer": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("answer", " accept ")],
    "answer for the other word": [("customer_name", "Dr. Birch"), ("answer", "declined")],
    "accept then decline": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("answer", "accept"), ("answer", "decline")],
    "decline then accept": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("answer", "decline"), ("answer", "accept")],
    "accept twice": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("answer", "accept"), ("answer", "accept")],
    "decline twice": [("customer_name", "Dr. Birch"), ("answer", "decline"), ("answer", "decline")],
    "two names": [("customer_name", "Dr. Birch"), ("customer_name", "Someone Else"), ("agree", "yes"), ("answer", "accept")],
    "two ticks": [("customer_name", "Dr. Birch"), ("agree", "yes"), ("agree", "yes"), ("answer", "accept")],
    "two reasons": [("customer_name", "Dr. Birch"), ("answer", "decline"), ("reason", "a"), ("reason", "b")],
}


@pytest.mark.parametrize("label", sorted(BAD_BODIES))
def test_an_absent_blank_unknown_or_repeated_answer_changes_nothing(week, label):
    app = week[2]
    q, cred = _sent(week, f"Bad {label}")
    r = app.test_client().post(f"/service-quote/{cred}/answer", data=MultiDict(BAD_BODIES[label]))
    assert r.status_code == 400, label
    assert b"Nothing was recorded" in r.data or b"Tick the box" in r.data
    _untouched(q.id)
    _press(app, cred, "accept")                                                          # the link still works, once, on purpose
    assert _fresh(q.id).status == "ACCEPTED"


def test_a_name_with_no_answer_is_the_exact_reported_case_and_never_declines(week):
    app = week[2]
    q, cred = _sent(week, "Reported Case")
    r = app.test_client().post(f"/service-quote/{cred}/answer", data={"customer_name": "Dr. Birch"})
    assert r.status_code == 400
    _untouched(q.id)


def test_the_page_never_offers_a_way_to_answer_without_choosing(week):
    app = week[2]
    q, cred = _sent(week, "Buttons")
    action, form = _served_form(app, cred)
    assert [b.get("value") for b in form.xpath(".//button[@type='submit']")] == ["accept", "decline"]
    assert not form.xpath(".//input[@name='answer']")                                    # no hidden default that could win


def _race(calls):
    barrier, results = threading.Barrier(len(calls)), [None] * len(calls)

    def go(i, fn):
        barrier.wait(timeout=20)
        try:
            results[i] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded, asserted below
            results[i] = exc

    ts = [threading.Thread(target=go, args=(i, f)) for i, f in enumerate(calls)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert all(r is not None for r in results), "a session did not finish"
    return results


@pytest.mark.parametrize("trial", range(5))
def test_parallel_conflicting_answers_record_exactly_one_and_the_loser_is_refused(week, trial):
    app = week[2]
    q, cred = _sent(week, f"Race Answer {trial}")

    def post(answer):
        def run():
            data = {"customer_name": "Dr. Birch", "agree": "yes", "answer": answer}
            r = app.test_client().post(f"/service-quote/{cred}/answer", data=data)
            return r.status_code, b"already been answered" in r.data
        return run

    results = _race([post("accept"), post("decline"), post("accept"), post("decline")])
    wins = [r for r in results if r[0] == 200]
    assert len(wins) == 1 and all(r == (400, True) for r in results if r[0] != 200), results
    done = _fresh(q.id)
    assert done.status in ("ACCEPTED", "DECLINED")
    if done.status == "ACCEPTED":
        assert done.accepted_sha256 == done.issued_sha256 and done.decline_reason is None
    else:
        assert done.accepted_by_name is None and done.accepted_sha256 is None


def test_a_public_answer_after_an_office_edit_is_refused_and_the_new_draft_is_untouched(week):
    app, seed = week[2], week[0]
    from app.services import quick_quotes as qq
    q, cred = _sent(week, "Edit First")
    qq.edit(_org(), q.id, user=_office_user(seed), lines=[{"description": "Panel", "quantity": "1", "unit_price": "275"}])
    r = app.test_client().post(f"/service-quote/{cred}/answer", data={"customer_name": "Dr. Birch", "agree": "yes", "answer": "accept"})
    assert r.status_code == 410                                                           # the old link no longer exists as an answer
    d = _fresh(q.id)
    assert (d.status, d.accepted_by_name, d.issued_sha256, d.decline_reason) == ("DRAFT", None, None, None)


@pytest.mark.parametrize("answer", ["accept", "decline"])
@pytest.mark.parametrize("trial", range(4))
def test_a_public_answer_racing_an_office_edit_never_binds_the_new_terms(week, answer, trial):
    app, seed = week[2], week[0]
    from app.services import quick_quotes as qq
    q, cred = _sent(week, f"Race Edit {answer} {trial}")
    first_hash = _fresh(q.id).issued_sha256
    uid = _office_user(seed).id

    def public():
        data = {"customer_name": "Dr. Birch", "agree": "yes", "answer": answer}
        return app.test_client().post(f"/service-quote/{cred}/answer", data=data).status_code

    def office():
        from app.models.user import User
        with app.app_context():
            user = User.query.get(uid)
            try:
                qq.edit(_org(), q.id, user=user, lines=[{"description": "Panel", "quantity": "1", "unit_price": "275"}])
                return "edited"
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__

    pub, off = _race([public, office])
    d = _fresh(q.id)
    if d.status == "DRAFT":                                                               # the edit won: nothing of the answer survives
        assert off == "edited" and pub == 410
        assert (d.accepted_by_name, d.accepted_sha256, d.decline_reason, d.issued_sha256) == (None, None, None, None)
    else:                                                                                 # the answer won: it covers the terms shown
        assert pub == 200 and off == "ServiceError"
        assert d.status == ("ACCEPTED" if answer == "accept" else "DECLINED")
        assert d.issued_sha256 == first_hash
        assert str(d.lines[0].unit_price) == "100.00" or str(d.lines[0].unit_price) == "100"
        if answer == "accept":
            assert d.accepted_sha256 == first_hash


def test_office_phone_acceptance_of_a_draft_freezes_and_accepts_in_one_commit(week):
    seed = week[0]
    from sqlalchemy import event
    from app import db
    from app.services import quick_quotes as qq
    q, c, k = _mk(week, name="One Transaction")
    assert _fresh(q.id).status == "DRAFT"
    commits = []

    def seen(session):
        commits.append(1)

    event.listen(db.session, "after_commit", seen)
    try:
        qq.record_acceptance(_org(), q.id, user=_office_user(seed), accepted_by="Dr. Birch", how="Phone")
    finally:
        event.remove(db.session, "after_commit", seen)
    assert len(commits) == 1                                                              # no half-way commit for anyone to see
    d = _fresh(q.id)
    assert (d.status, d.accepted_method, d.accepted_sha256) == ("ACCEPTED", "OFFICE", d.issued_sha256) and d.issued_sha256


@pytest.mark.parametrize("who,how", [("", "Phone"), ("Dr. Birch", ""), (" ", " ")])
def test_a_refused_phone_acceptance_of_a_draft_leaves_it_an_unfrozen_draft(week, who, how):
    seed = week[0]
    from app.services import quick_quotes as qq
    from app.services.service_work_orders import ServiceError
    q, c, k = _mk(week, name=f"Refused {len(who)}{len(how)}")
    with pytest.raises(ServiceError):
        qq.record_acceptance(_org(), q.id, user=_office_user(seed), accepted_by=who, how=how)
    d = _fresh(q.id)
    assert (d.status, d.issued_json, d.issued_sha256, d.issued_at, d.accepted_by_name) == ("DRAFT", None, None, None, None)


@pytest.mark.parametrize("trial", range(4))
def test_office_phone_acceptance_racing_a_public_decline_leaves_one_coherent_answer(week, trial):
    app, seed = week[2], week[0]
    from app.services import quick_quotes as qq
    q, cred = _sent(week, f"Phone Vs Link {trial}")
    uid = _office_user(seed).id

    def public():
        data = {"customer_name": "Dr. Birch", "answer": "decline", "reason": "no"}
        return app.test_client().post(f"/service-quote/{cred}/answer", data=data).status_code

    def phone():
        from app.models.user import User
        with app.app_context():
            try:
                qq.record_acceptance(_org(), q.id, user=User.query.get(uid), accepted_by="Dr. Birch", how="Phone")
                return "accepted"
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__

    pub, off = _race([public, phone])
    d = _fresh(q.id)
    assert (pub, off) in ((200, "ServiceError"), (400, "accepted"))
    assert d.status == ("DECLINED" if pub == 200 else "ACCEPTED")
    if d.status == "ACCEPTED":
        assert d.accepted_method == "OFFICE" and d.decline_reason is None
    else:
        assert d.accepted_by_name is None and d.accepted_sha256 is None


def test_refused_answer_preserves_reason_and_focus_without_recording_it(week):
    app = week[2]
    q, cred = _sent(week, "Correction")
    reason = 'Timing & "scope" <details>'
    response = _press(app, cred, "decline", name="  ", agree=False, reason=reason)
    assert response.status_code == 400
    page = lxml_html.fromstring(response.data)
    assert page.xpath("//*[@data-error and @role='alert' and @autofocus]")
    assert page.xpath("//input[@name='reason']/@value") == [reason]
    _untouched(q.id)
    denied = app.test_client().get("/service-quote/invalid/quotation.pdf")
    assert denied.status_code == 410 and denied.cache_control.no_store
    assert b"CalibraytAI" in denied.data and b"reply to your contractor" in denied.data
