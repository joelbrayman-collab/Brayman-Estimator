"""V2 SCN-D/E/F: a person leaves or moves crews, and the company changes its hours policy across a pay week.

History stays whole (approved time, costs, past crew days, past ledger rows); nothing new is scheduled, counted or named for a
person who has left; a stale page cannot move a crew date or put an older hours policy back; no day is ever counted in two pay
weeks; a fresh, authorised reassignment works. Synthetic data only. Zero skips."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from lxml import html as lx

from app import db
from app.models.organization_crew import OrganizationCrewMember
from app.models.payroll_time import BankedHoursLedgerEntry, BankedHoursPolicy
from app.models.time_entry import LabourTimeEntry
from app.models.user import UserMembership
from app.services import banked_hours as banked
from app.services import organization_crew as crews
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.people_access import deactivate_person, reactivate_person
from app.services.time_entry import approve_time, approved_labour_hours, submit_time
from tests.auth_fixtures import create_user
from tests.test_banked_hours_brayman_policy import BRAYMAN_POLICY, WEEK_40, WEEK_45, WEEK_50, _week  # noqa: F401
from tests.test_field_time_labour_2026_10_22 import BEN, KEVIN, _client, _setup
from tests.test_work_time_fg035 import app  # noqa: F401

TODAY = local_today()


@pytest.fixture
def world(app):
    ben, kevin, project, activity = _setup()
    return ben, kevin, project, activity


def _approved(project, activity, worker, reviewer, day, hours):
    entry = submit_time(project_id=project.id, project_work_activity_id=activity.id, hours=hours, work_date=day,
                        worker_user_id=worker.id)
    approve_time(time_entry_id=entry.id, reviewer_user_id=reviewer.id)
    return entry


# ------------------------------------------------------------------ SCN-F: every day in exactly one pay week


def _policy(ben, effective, start_day, today, **over):
    form = dict(BRAYMAN_POLICY, week_start_day=str(start_day), effective_from=effective.isoformat(), **over)
    return banked.save_policy(ORG, ben, form, today=today)


@pytest.mark.parametrize("new_start,effective_offset", [(6, 2), (1, 2), (5, 2), (0, 2), (0, 0), (3, 4), (2, 6)])
def test_every_day_is_in_exactly_one_week_whatever_changes(world, new_start, effective_offset):
    ben = world[0]
    _policy(ben, WEEK_40, 0, WEEK_40)
    _policy(ben, WEEK_45 + timedelta(days=effective_offset), new_start, WEEK_45, change_note="week start changes",
            normal_week_hours="35", extra_after_hours="35")
    previous = None
    for offset in range(0, 70):
        day = WEEK_40 + timedelta(days=offset)
        policy, start, end = banked.week_bounds(ORG, day)
        assert start <= day <= end and (end - start).days <= 6, (day, start, end)
        if previous is not None:
            if start == previous[0]:
                assert end == previous[1]              # the same week
            else:
                assert start == previous[1] + timedelta(days=1)    # the next week begins the day after the last ended
        previous = (start, end)


def test_changing_the_week_start_day_does_not_bank_the_same_sunday_twice(world):
    ben, kevin, project, activity = world
    _policy(ben, WEEK_40, 0, WEEK_40)
    sunday = WEEK_45 + timedelta(days=6)
    _week(project, activity, kevin, ben, WEEK_45, "8")                 # 40 hours Monday to Friday
    _approved(project, activity, kevin, ben, sunday, "12")             # and 12 on the Sunday: 52 in a Monday week
    _week(project, activity, kevin, ben, WEEK_50, "8")                 # the following Monday to Friday: 40
    assert banked.balance(ORG, kevin.id) == Decimal("12.00")
    before = [(r.id, r.hours) for r in BankedHoursLedgerEntry.query.order_by(BankedHoursLedgerEntry.id)]
    _policy(ben, WEEK_45 + timedelta(days=2), 6, WEEK_45, change_note="week starts Sunday")
    # The Sunday now opens the week that holds the next Monday to Friday (52 hours, 12 banked); the old week stops on the Saturday
    # (40 hours, none). The 12 hours are banked once, not in both weeks.
    assert banked.balance(ORG, kevin.id) == Decimal("12.00")
    after = [(r.id, r.hours) for r in BankedHoursLedgerEntry.query.order_by(BankedHoursLedgerEntry.id)]
    assert after[:len(before)] == before                               # earlier ledger rows untouched; only differences added
    weeks = {r.week_start: sum(x.hours for x in BankedHoursLedgerEntry.query.filter_by(week_start=r.week_start, user_id=kevin.id))
             for r in BankedHoursLedgerEntry.query.filter_by(user_id=kevin.id)}
    assert weeks[WEEK_45] == Decimal("0.00") and weeks[sunday] == Decimal("12.00")
    policy, start, end = banked.week_bounds(ORG, WEEK_45 + timedelta(days=3))
    assert (start, end) == (WEEK_45, sunday - timedelta(days=1)) and policy.version == 1


def test_a_correction_after_the_change_stays_inside_its_own_week(world):
    from app.services.time_entry import correct_approved_time

    ben, kevin, project, activity = world
    _policy(ben, WEEK_40, 0, WEEK_40)
    _week(project, activity, kevin, ben, WEEK_50, "10")                # 50: 10 banked
    _policy(ben, WEEK_45 + timedelta(days=2), 6, WEEK_45, change_note="Sunday start")
    assert banked.balance(ORG, kevin.id) == Decimal("10.00")           # the same 50 hours, banked once under the new week
    entries = LabourTimeEntry.query.filter_by(worker_user_id=kevin.id).order_by(LabourTimeEntry.work_date).all()
    friday = entries[-1]
    correct_approved_time(time_entry_id=friday.id, hours="5", reason="Left early", reviewer_user_id=ben.id)
    assert banked.balance(ORG, kevin.id) == Decimal("5.00")            # 45 worked, 5 banked, once
    rows = BankedHoursLedgerEntry.query.filter_by(user_id=kevin.id).order_by(BankedHoursLedgerEntry.id).all()
    assert sum(r.hours for r in rows) == Decimal("5.00") and len(rows) >= 2


# ------------------------------------------------------------------ SCN-F: a stale policy page cannot put an older one back


def test_a_stale_hours_policy_tab_is_refused_and_the_newer_policy_stands(app, world):
    ben = world[0]
    c = _client(app, BEN)
    page = lx.fromstring(c.get("/settings/hours-policy").data)
    assert page.xpath("//input[@name='seen_version']/@value") == ["0"]
    form = {"normal_week_hours": "40", "extra_after_hours": "40", "extra_hours_treatment": "BANK", "bank_rate": "1",
            "counts_company_time": "yes", "week_start_day": "0", "effective_from": TODAY.isoformat(), "seen_version": "0"}
    assert c.post("/settings/hours-policy", data=form).status_code == 302
    second = dict(form, normal_week_hours="35", extra_after_hours="35", seen_version="1", change_note="new rules")
    assert c.post("/settings/hours-policy", data=second).status_code == 302
    # the tab opened before either save posts again with the version it was served from
    r = c.post("/settings/hours-policy", data=dict(form, normal_week_hours="44", extra_after_hours="44"))
    assert r.status_code == 200 and b"changed since you opened this page" in r.data
    assert c.post("/settings/hours-policy", data={k: v for k, v in second.items() if k != "seen_version"}).status_code == 200
    db.session.expire_all()
    rows = BankedHoursPolicy.query.order_by(BankedHoursPolicy.version).all()
    assert [(r.version, r.normal_week_hours) for r in rows] == [(1, Decimal("40.00")), (2, Decimal("35.00"))]
    # a fresh page works
    third = dict(second, normal_week_hours="38", extra_after_hours="38", seen_version="2", change_note="fresh")
    assert c.post("/settings/hours-policy", data=third).status_code == 302
    assert banked.latest_policy(ORG).version == 3


# ------------------------------------------------------------------ SCN-D/E: crews, people leaving, stale pages


def _crew_member(name, user, start, end=None):
    crew = crews.create_crew(name=name, organization_id=ORG)
    return crew, crews.add_crew_member(crew.id, user_id=user.id, effective_from=start, effective_to=end, organization_id=ORG)


def test_a_stale_or_wrong_crew_page_cannot_move_a_crew_date_and_a_fresh_reassignment_works(app, world):
    ben, kevin, _p, _a = world
    c = _client(app, BEN)
    crew_a, member_a = _crew_member("Crew A", kevin, TODAY - timedelta(days=10))
    crew_b = crews.create_crew(name="Crew B", organization_id=ORG)
    # an old page names another crew in its address: not found, nothing changes
    r = c.post(f"/settings/crews/{crew_b.id}/members/{member_a.id}/close", data={"effective_to": TODAY.isoformat(), "seen_end": ""})
    assert r.status_code == 302
    db.session.expire_all()
    assert db.session.get(OrganizationCrewMember, member_a.id).effective_to is None
    # a page that did not send what it showed is refused
    c.post(f"/settings/crews/{crew_a.id}/members/{member_a.id}/close", data={"effective_to": TODAY.isoformat()})
    db.session.expire_all()
    assert db.session.get(OrganizationCrewMember, member_a.id).effective_to is None
    # the fresh page closes Crew A today and Crew B starts tomorrow: one reassignment, nothing doubled
    c.post(f"/settings/crews/{crew_a.id}/members/{member_a.id}/close", data={"effective_to": TODAY.isoformat(), "seen_end": ""})
    c.post(f"/settings/crews/{crew_b.id}/members", data={"user_id": kevin.id, "effective_from": (TODAY + timedelta(days=1)).isoformat()})
    db.session.expire_all()
    assert db.session.get(OrganizationCrewMember, member_a.id).effective_to == TODAY
    tomorrow = TODAY + timedelta(days=1)
    assert [u.id for u in crews.users_on_crew_during_window(crew_a.id, TODAY, TODAY, organization_id=ORG)] == [kevin.id]
    assert crews.users_on_crew_during_window(crew_a.id, tomorrow, tomorrow, organization_id=ORG) == []
    assert [u.id for u in crews.users_on_crew_during_window(crew_b.id, tomorrow, tomorrow, organization_id=ORG)] == [kevin.id]
    # a second tab that still shows Crew A as open cannot move the closed date
    c.post(f"/settings/crews/{crew_a.id}/members/{member_a.id}/close", data={"effective_to": (TODAY - timedelta(days=5)).isoformat(), "seen_end": ""})
    db.session.expire_all()
    assert db.session.get(OrganizationCrewMember, member_a.id).effective_to == TODAY


def test_a_field_person_and_another_company_person_cannot_change_crews(app, world):
    ben, kevin, _p, _a = world
    crew, member = _crew_member("Crew C", kevin, TODAY - timedelta(days=3))
    outsider = create_user(email="outsider.crew@example.invalid", password="x-Synthetic-1!", display_name="Outsider", is_active=True)
    db.session.commit()
    with pytest.raises(crews.CrewError):
        crews.add_crew_member(crew.id, user_id=outsider.id, effective_from=TODAY, organization_id=ORG)
    k = _client(app, KEVIN)
    k.post(f"/settings/crews/{crew.id}/members/{member.id}/close", data={"effective_to": TODAY.isoformat(), "seen_end": ""})
    k.post(f"/settings/crews/{crew.id}/members", data={"user_id": outsider.id, "effective_from": TODAY.isoformat()})
    db.session.expire_all()
    assert db.session.get(OrganizationCrewMember, member.id).effective_to is None
    assert OrganizationCrewMember.query.filter_by(crew_id=crew.id).count() == 1


def test_a_person_who_has_left_keeps_their_history_and_drops_off_future_crew_days(app, world):
    ben, kevin, project, activity = world
    crew, _m = _crew_member("Crew D", kevin, TODAY - timedelta(days=20))
    yesterday = TODAY - timedelta(days=1)
    _approved(project, activity, kevin, ben, yesterday, "7.5")
    hours_before = approved_labour_hours(project_id=project.id, organization_id=ORG)
    assert hours_before == Decimal("7.50")
    membership = UserMembership.query.filter_by(user_id=kevin.id, organization_id=ORG).one()
    deactivate_person(organization_id=ORG, membership_id=membership.id, actor=ben)
    db.session.expire_all()
    # history: past crew days still name him; approved time and its cost are exactly as they were
    assert [u.id for u in crews.users_on_crew_during_window(crew.id, yesterday, yesterday, organization_id=ORG)] == [kevin.id]
    assert approved_labour_hours(project_id=project.id, organization_id=ORG) == hours_before
    assert LabourTimeEntry.query.filter_by(worker_user_id=kevin.id).count() == 1
    # the future: not on the roster, so not scheduled, warned or named
    soon = TODAY + timedelta(days=2)
    assert crews.users_on_crew_during_window(crew.id, soon, soon + timedelta(days=3), organization_id=ORG) == []
    assert crews.users_on_crew_during_window(crew.id, TODAY, TODAY, organization_id=ORG) == []
    # his open phone cannot record anything new
    k = _client(app, KEVIN)
    r = k.post(f"/field/projects/{project.id}/time", data={"project_work_activity_id": activity.id, "hours": "2",
                                                          "work_date": TODAY.isoformat(), "worker_note": ""})
    assert r.status_code in (302, 401, 403)
    assert LabourTimeEntry.query.filter_by(worker_user_id=kevin.id).count() == 1
    # the office can still correct what he already worked
    from app.services.time_entry import correct_approved_time
    original = LabourTimeEntry.query.filter_by(worker_user_id=kevin.id).one()
    correct_approved_time(time_entry_id=original.id, hours="7", reason="Break not taken off", reviewer_user_id=ben.id)
    assert approved_labour_hours(project_id=project.id, organization_id=ORG) == Decimal("7.00")
    # coming back restores the roster with no change to any record
    reactivate_person(organization_id=ORG, membership_id=membership.id, actor=ben)
    db.session.expire_all()
    assert [u.id for u in crews.users_on_crew_during_window(crew.id, soon, soon, organization_id=ORG)] == [kevin.id]


@pytest.mark.parametrize("new_start,effective_offset", [(6, 2), (1, 2), (5, 0), (3, 4)])
def test_the_bank_always_equals_the_hours_of_each_week_worked_out_afresh(world, new_start, effective_offset):
    ben, kevin, project, activity = world
    _policy(ben, WEEK_40, 0, WEEK_40)
    day = WEEK_40
    while day < TODAY - timedelta(days=1):                     # a long day every day, so every week banks something
        _approved(project, activity, kevin, ben, day, "9")
        day += timedelta(days=1)
    _policy(ben, WEEK_45 + timedelta(days=effective_offset), new_start, WEEK_45, change_note="changes", normal_week_hours="36",
            extra_after_hours="36")
    expected = Decimal("0")
    weeks = {}
    day = WEEK_40
    while day < TODAY - timedelta(days=1):
        policy, start, end = banked.week_bounds(ORG, day)
        weeks[start] = (policy, Decimal(str(weeks.get(start, (None, 0))[1])) + Decimal("9"))
        day += timedelta(days=1)
    for _start, (policy, worked) in weeks.items():
        expected += max(Decimal("0"), worked - policy.extra_after_hours) * policy.bank_rate
    assert banked.balance(ORG, kevin.id) == expected.quantize(Decimal("0.01"))


def test_a_person_who_has_left_is_not_a_scheduled_worker_or_a_clash_for_work_still_to_come(app, world):
    from app.models.schedule import WorkScheduleItem
    from app.services import daily_summaries
    from app.services.schedule import assign_user, create_schedule_item, list_schedule_conflicts
    from app.services.work_structure import add_project_element

    ben, kevin, project, activity = world
    other_element = add_project_element(project_id=project.id, display_name="Second synthetic trade", organization_id=ORG)
    second = create_schedule_item(project_id=project.id, project_work_element_id=other_element.id,
                                  scheduled_start=TODAY, scheduled_end=TODAY + timedelta(days=1), organization_id=ORG)
    assign_user(second.id, worker_user_id=kevin.id, organization_id=ORG)
    db.session.commit()
    item = WorkScheduleItem.query.filter_by(project_id=project.id).order_by(WorkScheduleItem.id).first()
    assert kevin.id in daily_summaries.item_workers(item, TODAY)
    assert any(c for c in list_schedule_conflicts(ORG)), "two jobs on the same days is a clash while he is with the company"
    membership = UserMembership.query.filter_by(user_id=kevin.id, organization_id=ORG).one()
    deactivate_person(organization_id=ORG, membership_id=membership.id, actor=ben)
    db.session.expire_all()
    assert kevin.id not in daily_summaries.item_workers(item, TODAY)
    assert list_schedule_conflicts(ORG) == []
    # the work already done keeps his name: a day before today still lists him
    assert kevin.id in daily_summaries.item_workers(item, TODAY - timedelta(days=1))
    reactivate_person(organization_id=ORG, membership_id=membership.id, actor=ben)
    db.session.expire_all()
    assert kevin.id in daily_summaries.item_workers(item, TODAY) and list_schedule_conflicts(ORG)
