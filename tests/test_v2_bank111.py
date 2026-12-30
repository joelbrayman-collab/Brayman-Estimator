"""V2 SCN-F: time review and banked hours under stale pages, replays and races.

A reviewer approves or returns only the hours they looked at; the worker resubmits only the return they were shown; a banked-hours
press is applied once however many times the old page is sent again, while a fresh page can repeat it on purpose; the policy page
tells what is in use now from what is only scheduled; everyone with banked hours is listed. Synthetic data only. Zero skips."""
from __future__ import annotations

import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from lxml import html as lx

from app import db
from app.models.payroll_time import BankedHoursLedgerEntry
from app.models.time_entry import LabourTimeEntry
from app.models.user import UserMembership
from app.services import banked_hours as banked
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.time_entry import submit_time
from tests.auth_fixtures import create_membership, create_user
from tests.service_forms import ledger_rev, time_rev
from tests.test_banked_hours_brayman_policy import BRAYMAN_POLICY
from flask import g
from tests.test_field_time_labour_2026_10_22 import BEN, KEVIN, _client as _login, _setup
from tests.test_work_time_fg035 import app  # noqa: F401

TODAY = local_today()


class _Who:
    """Two people at once in one test app: forget the cached sign-in before every request."""

    def __init__(self, client):
        self.client = client

    def get(self, *a, **k):
        g.pop("_login_user", None)
        return self.client.get(*a, **k)

    def post(self, *a, **k):
        g.pop("_login_user", None)
        return self.client.post(*a, **k)


def _client(app, who):
    return _Who(_login(app, who))


@pytest.fixture
def world(app):
    return _setup()


def _entry(project, activity, kevin, hours="3"):
    return submit_time(project_id=project.id, project_work_activity_id=activity.id, hours=hours, work_date=TODAY,
                       worker_user_id=kevin.id)


def _row(entry_id):
    db.session.expire_all()
    row = db.session.get(LabourTimeEntry, entry_id)
    return row.status, row.hours


def _field_post(k, project, activity, entry_id, hours, seen):
    return k.post(f"/field/projects/{project.id}/time", data={
        "returned_id": str(entry_id), "project_work_activity_id": str(activity.id), "hours": hours,
        "work_date": TODAY.isoformat(), "worker_note": "fixed", "seen_revision": seen})


# ------------------------------------------------------------------ Bank233 / 235 / 237


def test_an_old_office_tab_cannot_approve_or_return_hours_it_never_showed(app, world):
    ben, kevin, project, activity = world
    entry = _entry(project, activity, kevin, "3")
    old = time_rev(entry.id)                                              # two tabs open on the 3 hour entry
    b, k = _client(app, BEN), _client(app, KEVIN)
    b.post(f"/time/{entry.id}/return", data={"reason": "Lunch is not paid", **old})
    assert _row(entry.id) == ("RETURNED", Decimal("3.00"))
    assert _field_post(k, project, activity, entry.id, "2", time_rev(entry.id)["seen_revision"]).status_code == 302
    assert _row(entry.id) == ("SUBMITTED", Decimal("2.00"))
    r = b.post(f"/time/{entry.id}/approve", data=old, follow_redirects=True)           # the old tab still says 3 hours
    assert b"changed since you opened it" in r.data and _row(entry.id) == ("SUBMITTED", Decimal("2.00"))
    r = b.post(f"/time/{entry.id}/return", data={"reason": "again", **old}, follow_redirects=True)
    assert b"changed since you opened it" in r.data and _row(entry.id) == ("SUBMITTED", Decimal("2.00"))
    r = b.post(f"/time/{entry.id}/approve", follow_redirects=True)                    # a press that carries no version at all
    assert b"changed since you opened it" in r.data and _row(entry.id)[0] == "SUBMITTED"
    r = b.post("/time/approve-selected", data={"time_entry_id": [str(entry.id)], f"seen_{entry.id}": old["seen_revision"]})
    assert _row(entry.id)[0] == "SUBMITTED"                                           # the list page is bound the same way
    fresh = b.post(f"/time/{entry.id}/approve", data=time_rev(entry.id), follow_redirects=True)
    assert b"Time approved." in fresh.data and _row(entry.id) == ("APPROVED", Decimal("2.00"))


def test_a_phone_form_from_the_first_return_cannot_overwrite_newer_hours(app, world):
    ben, kevin, project, activity = world
    entry = _entry(project, activity, kevin, "3")
    b, k = _client(app, BEN), _client(app, KEVIN)
    b.post(f"/time/{entry.id}/return", data={"reason": "first", **time_rev(entry.id)})
    first_form = time_rev(entry.id)["seen_revision"]                      # the phone opened the first return
    assert _field_post(k, project, activity, entry.id, "2", first_form).status_code == 302
    b.post(f"/time/{entry.id}/return", data={"reason": "second", **time_rev(entry.id)})
    assert _row(entry.id) == ("RETURNED", Decimal("2.00"))
    stale = _field_post(k, project, activity, entry.id, "4", first_form)   # the first form is sent again
    assert stale.status_code == 200 and b"returned again or changed since you opened it" in stale.data
    assert _row(entry.id) == ("RETURNED", Decimal("2.00"))
    # the second return, opened afresh, is the one that can be answered
    assert _field_post(k, project, activity, entry.id, "2.5", time_rev(entry.id)["seen_revision"]).status_code == 302
    assert _row(entry.id) == ("SUBMITTED", Decimal("2.50"))
    assert LabourTimeEntry.query.filter_by(worker_user_id=kevin.id).count() == 1     # never a second entry


def test_an_approved_time_correction_from_an_old_page_is_refused(app, world):
    from app.services.time_entry import approve_time, correct_approved_time, TimeEntryError

    ben, kevin, project, activity = world
    entry = _entry(project, activity, kevin, "8")
    approve_time(time_entry_id=entry.id, reviewer_user_id=ben.id)
    old = time_rev(entry.id)["seen_revision"]
    correct_approved_time(time_entry_id=entry.id, hours="7", reason="first fix", reviewer_user_id=ben.id, seen_revision=old)
    with pytest.raises(TimeEntryError):
        correct_approved_time(time_entry_id=entry.id, hours="6", reason="second fix", reviewer_user_id=ben.id, seen_revision=old)
    assert LabourTimeEntry.query.filter_by(supersedes_id=entry.id).count() == 1


# ------------------------------------------------------------------ Bank225 / 226 / 230 / 232


def _policy(ben):
    banked.save_policy(ORG, ben, dict(BRAYMAN_POLICY, effective_from=(TODAY - timedelta(days=TODAY.weekday())).isoformat()),
                       today=TODAY)


def test_a_replayed_banked_press_is_applied_once_and_a_fresh_repeat_is_allowed(app, world):
    ben, kevin, _p, _a = world
    b = _client(app, BEN)
    url = f"/time/banked-hours/{kevin.id}"
    page = lx.fromstring(b.get(url).data)
    assert page.xpath("//form[@data-banked-adjust]//input[@name='seen_ledger']/@value") == ["0"]
    plus4 = {"hours": "4", "reason": "Carried in", **ledger_rev(kevin.id)}
    b.post(f"{url}/adjust", data=plus4)
    off = {"hours": "1.25", "on_date": TODAY.isoformat(), "reason": "Friday off", **ledger_rev(kevin.id)}
    b.post(f"{url}/time-off", data=off)
    b.post(f"{url}/adjust", data={"hours": "-0.25", "reason": "Rounding", **ledger_rev(kevin.id)})
    assert banked.balance(ORG, kevin.id) == Decimal("2.50")
    # the original time-off press and the original +4 press are sent again by a stale page
    r = b.post(f"{url}/time-off", data=off, follow_redirects=True)
    assert b"changed since you opened this page" in r.data
    r = b.post(f"{url}/adjust", data=plus4, follow_redirects=True)
    assert b"changed since you opened this page" in r.data
    assert banked.balance(ORG, kevin.id) == Decimal("2.50")
    assert BankedHoursLedgerEntry.query.filter_by(user_id=kevin.id).count() == 3
    # on purpose, from a fresh page, the same 1.25 can be taken again
    b.post(f"{url}/time-off", data=dict(off, **ledger_rev(kevin.id)))
    assert banked.balance(ORG, kevin.id) == Decimal("1.25")
    # the worker cannot change their own bank, and a press with no version is refused
    k = _client(app, KEVIN)
    k.post(f"{url}/adjust", data={"hours": "50", "reason": "mine", **ledger_rev(kevin.id)})
    b.post(f"{url}/adjust", data={"hours": "9", "reason": "no version"})
    assert banked.balance(ORG, kevin.id) == Decimal("1.25")


@pytest.fixture
def fileapp(tmp_path):
    from app import create_app
    from app.services.organizations import ensure_default_organization
    from app.services.work_structure import ensure_baseline_work_catalog

    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'bank.db'}",
                              "SECRET_KEY": "test-secret-bank111", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_baseline_work_catalog()
        yield application
        db.session.remove()
        db.engine.dispose()


def test_two_identical_time_off_presses_together_take_the_hours_once(fileapp):
    ben, kevin, _p, _a = _setup()
    banked.adjust(ORG, kevin.id, hours="4", reason="Carried in", actor=ben)
    seen = banked.ledger_version(ORG, kevin.id)
    gate = threading.Barrier(2)
    outcomes = []
    ben_id, kevin_id = ben.id, kevin.id

    def press():
        with fileapp.app_context():
            from app.models.user import User

            actor = db.session.get(User, ben_id)
            gate.wait()
            try:
                banked.record_time_off(ORG, kevin_id, hours="1.25", on_date=TODAY, reason="Friday off", actor=actor, seen_ledger=seen)
                outcomes.append("ok")
            except banked.BankedHoursError:
                outcomes.append("refused")
    ts = [threading.Thread(target=press) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    db.session.expire_all()
    assert sorted(outcomes) == ["ok", "refused"] and banked.balance(ORG, kevin_id) == Decimal("2.75")


def test_everyone_with_banked_hours_is_listed_before_their_first_time_entry(app, world):
    ben, kevin, _p, _a = world
    new = create_user(email="newhire.bank@example.invalid", password="x-Synthetic-1!", display_name="New Hire", is_active=True)
    create_membership(new, ORG, is_active=True)
    db.session.commit()
    banked.adjust(ORG, new.id, hours="4", reason="Carried in from the old system", actor=ben)
    b = _client(app, BEN)
    page = b.get("/time/banked-hours").get_data(as_text=True)
    assert "New Hire" in page and "4.00" in page
    assert [r["balance"] for r in banked.organization_balances(ORG) if r["worker"].id == new.id] == [Decimal("4.00")]
    # another company's ledger rows never appear here
    from app.models.organization import Organization
    other = Organization(id="ORG-OTHER-BANK", legal_name="Other Bank Co (synthetic)", display_name="Other Bank Co")
    db.session.add(other)
    db.session.flush()
    stranger = create_user(email="stranger.bank@example.invalid", password="x-Synthetic-1!", display_name="Stranger Bank", is_active=True)
    create_membership(stranger, other.id, is_active=True)
    db.session.add(BankedHoursLedgerEntry(organization_id=other.id, user_id=stranger.id, worker_display_name="Stranger Bank",
                                          kind="ADJUSTMENT", hours=Decimal("9.00"), reason="theirs", actor_name="x"))
    db.session.commit()
    assert "Stranger Bank" not in b.get("/time/banked-hours").get_data(as_text=True)


# ------------------------------------------------------------------ Bank227 / 228


def test_the_policy_page_separates_what_is_in_use_from_what_is_scheduled(app, world):
    ben, _k, _p, _a = world
    monday = TODAY - timedelta(days=TODAY.weekday())
    form = dict(BRAYMAN_POLICY, normal_week_hours="44", extra_after_hours="44", effective_from=monday.isoformat())
    banked.save_policy(ORG, ben, form, today=TODAY)
    soon = TODAY + timedelta(days=14)
    banked.save_policy(ORG, ben, dict(form, normal_week_hours="48", extra_after_hours="48", effective_from=soon.isoformat()),
                       today=TODAY, seen_version="1")
    b = _client(app, BEN)
    doc = lx.fromstring(b.get("/settings/hours-policy").data)
    now_text = " ".join(doc.xpath("//*[@data-hours-policy-current]")[0].text_content().split())
    assert "44" in now_text and "48" not in now_text and "Version 1" in now_text
    later = " ".join(doc.xpath("//*[@data-hours-policy-scheduled]")[0].text_content().split())
    assert "48" in later and "Scheduled, not in use yet" in later and soon.strftime("%b %d, %Y") in later
    status = {r.get("data-policy-version"): r.xpath("string(td[@data-label='Status'])").strip()
              for r in doc.xpath("//tr[@data-policy-version]")}
    assert status == {"1": "In use now", "2": "Scheduled"}
    index = " ".join(lx.fromstring(b.get("/time/banked-hours").data).text_content().split())
    assert "44" in index


def test_correction_identity_must_match_the_worker_and_the_form(app, world):
    ben, kevin, project, activity = world
    entry = _entry(project, activity, kevin)
    b, k = _client(app, BEN), _client(app, KEVIN)
    b.post(f"/time/{entry.id}/return", data={"reason": "Check date", **time_rev(entry.id)})
    assert _row(entry.id)[0] == "RETURNED"
    url = f"/field/projects/{project.id}/time"
    payload = {"hours": "4", "work_date": TODAY.isoformat(),
               "project_work_activity_id": str(activity.id), **time_rev(entry.id)}
    count = LabourTimeEntry.query.count()
    for user, path, fields in (
        (b, url, dict(payload, returned_id=str(entry.id))),
        (k, url, payload),
        (k, f"{url}?returned_id={entry.id}", dict(payload, returned_id=str(entry.id + 1))),
    ):
        response = user.post(path, data=fields)
        assert response.status_code == 303 and response.location.endswith("/field/time")
        assert LabourTimeEntry.query.count() == count
        assert _row(entry.id) == ("RETURNED", Decimal("3.00"))
    correct = dict(payload, returned_id=str(entry.id))
    assert k.post(f"{url}?returned_id={entry.id}", data=correct).status_code == 302
    assert _row(entry.id) == ("SUBMITTED", Decimal("4.00"))
    assert k.post(url, data=correct).status_code == 303
    assert LabourTimeEntry.query.count() == count


def test_invalid_bank_entries_preserve_only_the_rejected_form_without_replaying_it(app, world):
    _, worker, _, _ = world
    client = _client(app, BEN)
    url = f"/time/banked-hours/{worker.id}"
    initial = ledger_rev(worker.id)
    for action in ("time-off", "adjust"):
        for hours in ("NaN", "0.001", "1.234"):
            response = client.post(f"{url}/{action}", data={
                "hours": hours, "on_date": TODAY.isoformat(), "reason": "Synthetic correction", **initial})
            assert response.status_code == 400
            page = lx.fromstring(response.data)
            assert page.xpath("//input[@name='reason' and @value='Synthetic correction']/../..//input[@name='hours']/@value") == [hours]
            assert ledger_rev(worker.id) == initial
    data = {"hours": "2", "reason": "Balance brought forward", **initial}
    assert client.post(url + "/adjust", data=data).status_code == 302
    stale = client.post(url + "/adjust", data=data, follow_redirects=True)
    assert b"changed since you opened" in stale.data
    assert not lx.fromstring(stale.data).xpath("//input[@name='reason' and @value='Balance brought forward']")
    assert banked.balance(ORG, worker.id) == Decimal("2")
