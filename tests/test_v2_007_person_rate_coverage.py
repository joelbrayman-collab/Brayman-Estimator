"""V2-007 / Scenario F: job margin needs a COMPLETE, IN-FORCE employee rate on every approved hour. Synthetic only."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal as D

from app.models.labour_engine import DirectLabourCostRateStandard
from app.services.employee_rates import link_person_to_user
from app.services.monitor import job_cost_with_approved_time
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_fg042_m1_employee_link_dated_rate import (  # noqa: F401
    LCP, _approved_time, _owner, _person, _profile, _worker_user, app,
)


def _company_standard(rate="60.0000"):
    from app import db

    db.session.add(DirectLabourCostRateStandard(organization_id=ORG, version_number=1, rate_per_man_hour=D(rate),
                   evidence_class="ORG-APPROVED", approval_status="APPROVED", effective_from=datetime(2020, 1, 1)))
    db.session.commit()


def _job():
    from tests.fg042_support import seeded_project

    project, activity, _ = seeded_project()
    return project, activity


def _timed(project):
    return job_cost_with_approved_time(ORG, project.id, {}, D("1000.00"))


def test_linked_employee_without_a_company_standard_prices_six_hours_at_31_25(app):
    owner, (project, activity), worker = _owner(), _job(), _worker_user()
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 1, 1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    _approved_time(worker, owner, project, activity, 6, date(2026, 11, 2))
    timed = _timed(project)
    assert timed["state"] == "OK" and timed["labour_cost"] == D("187.50") and timed["total"] == D("187.50")


def test_unlinked_time_is_incomplete_even_when_the_company_has_a_standard(app):
    owner, (project, activity), worker = _owner(), _job(), _worker_user()
    _company_standard()
    _approved_time(worker, owner, project, activity, 6, date(2026, 11, 2))
    timed = _timed(project)
    assert timed["state"] == "INCOMPLETE" and "total" not in timed and "gm" not in timed
    assert timed["gaps"][0]["reason"] == "NOT_LINKED" and timed["gaps"][0]["hours"] == D("6.00")


def test_work_before_the_first_profile_is_incomplete_not_priced_at_the_first_profile(app):
    owner, (project, activity), worker = _owner(), _job(), _worker_user()
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 11, 1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    _approved_time(worker, owner, project, activity, 6, date(2026, 10, 20))
    timed = _timed(project)
    assert timed["state"] == "INCOMPLETE" and timed["gaps"][0]["reason"] == "PREDATES_PROFILE"


def test_a_profile_built_on_another_years_rates_is_incomplete(app):
    owner, (project, activity), worker = _owner(), _job(), _worker_user()
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2025, 1, 1))  # saved on the 2026 statutory rates
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    _approved_time(worker, owner, project, activity, 6, date(2025, 6, 2))
    timed = _timed(project)
    assert timed["state"] == "INCOMPLETE" and timed["gaps"][0]["reason"] == "WRONG_STATUTORY_YEAR"


def test_dated_profiles_price_each_day_at_its_own_rate_and_one_gap_blocks_the_margin(app):
    owner, (project, activity), worker, other = _owner(), _job(), _worker_user(), _worker_user("b@example.com")
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 1, 1))
    _profile(person, owner, 30, year=2026, effective_from=date(2026, 11, 15))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    _approved_time(worker, owner, project, activity, 6, date(2026, 11, 2))
    _approved_time(worker, owner, project, activity, 4, date(2026, 11, 20))
    timed = _timed(project)
    old, new = LCP.calculate(LCP.parse_inputs({"hourly_wage": "26"}, year=2026, company_wsib=D("3.55")))["loaded_rate"], \
        LCP.calculate(LCP.parse_inputs({"hourly_wage": "30"}, year=2026, company_wsib=D("3.55")))["loaded_rate"]
    assert timed["state"] == "OK" and timed["labour_cost"] == 6 * old + 4 * new
    _approved_time(other, owner, project, activity, 1, date(2026, 11, 20))  # someone not linked to an employee
    assert _timed(project)["state"] == "INCOMPLETE"


def test_field_only_stays_on_the_membership_when_the_person_is_linked(app):
    from app.models.user import UserMembership
    from app.services.access_domains import membership_is_field_only as is_field_only, set_field_only

    owner, worker = _owner(), _worker_user()
    membership = UserMembership.query.filter_by(user_id=worker.id, organization_id=ORG).one()
    set_field_only(membership, True, owner)
    person = _person(owner)
    _profile(person, owner, 26, year=2026, effective_from=date(2026, 1, 1))
    link_person_to_user(ORG, person.id, worker.id, actor=owner)
    assert is_field_only(membership) is True


def test_the_office_page_says_what_is_missing(app):
    from app import db  # noqa: F401
    from app.services.project_performance import assemble_project_labour_cost

    owner, (project, activity), worker = _owner(), _job(), _worker_user()
    _approved_time(worker, owner, project, activity, 6, date(2026, 11, 2))
    gaps = assemble_project_labour_cost(ORG, project.id)["coverage_gaps"]
    assert [(g["reason"], g["hours"]) for g in gaps] == [("NOT_LINKED", D("6.00"))]
    from app.services.employee_rates import GAP_WORDS
    assert "not linked to an employee" in GAP_WORDS["NOT_LINKED"]
