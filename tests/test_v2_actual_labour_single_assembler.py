"""V2 P3 / FG-042 (automated, synthetic): actual labour in the package report and closeout is the monitor's number: approved hours
at each worker's loaded rate on the work date, from the dated cost profile. Estimate costs stay the frozen comparison. A missing
person, profile or profile-in-force makes the figure incomplete with the gap hours, never zero and never a margin. Earlier
closeout records are never rewritten. Extra-work time pressed twice is one entry and one new work item."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal as M

import pytest

from app import db
from app.models import LabourTimeEntry, Project, ProjectWorkActivity, ProjectWorkElement
from app.models.closeout import ProjectCloseoutRecord
from app.models.person import OrganizationPerson
from app.models.user import User
from app.services import labour_cost_profile as LCP
from app.services import package_controls as PC
from app.services.monitor import assemble_monitor_v1
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import _post, co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import _send_time, big  # noqa: F401
from tests.test_v2_scenario_c_rates_and_closeouts import _person

pytestmark = pytest.mark.no_office_auth


def _entry(big, user, hours, day, element="Framing", status="APPROVED"):
    el = big["elements"][element]
    act = ProjectWorkActivity.query.filter_by(project_work_element_id=el.id).first()
    e = LabourTimeEntry(organization_id=big["org"], worker_user_id=user.id, worker_display_name=user.display_name, work_date=day,
                        hours=M(hours), project_id=big["project"].id, project_work_element_id=el.id, project_work_activity_id=act.id,
                        project_name="x", element_display_name=element, activity_display_name=act.display_name,
                        scope_origin="ORIGINAL", status=status)
    db.session.add(e)
    db.session.commit()
    return e


def _users():
    return (User.query.filter_by(email="rae@example.invalid").one(), User.query.filter_by(email="finn@example.invalid").one(),
            User.query.filter_by(email="ola@example.invalid").one())


def test_package_report_and_monitor_price_the_same_hours_at_each_persons_rate_on_the_work_date(app, big):
    org = big["org"]
    rae, finn, ola = _users()
    r_finn, r_ola = _person(org, rae, finn, "26", year=2026), _person(org, rae, ola, "41.37", year=2026)
    # Finn's pay changes on 24 Dec: earlier work keeps the earlier rate (nothing is rewritten), later work uses the new one
    person = OrganizationPerson.query.filter_by(email_address=f"p{finn.id}@example.invalid").one()
    LCP.save_profile(person, LCP.parse_inputs({"hourly_wage": "30"}, year=2026, company_wsib=M("3.55")), actor_user=rae, wsib_override=False,
                     reason="raise", effective_from=date(2026, 12, 24))
    new_rate = LCP.loaded_rate_on(person.id, date(2026, 12, 26)) if hasattr(LCP, "loaded_rate_on") else None
    from app.services.employee_rates import loaded_rate_on
    new_rate = loaded_rate_on(person.id, date(2026, 12, 26)).loaded_rate
    old_rate = loaded_rate_on(person.id, date(2026, 12, 20)).loaded_rate
    assert old_rate == r_finn and new_rate > old_rate
    _entry(big, finn, 5, date(2026, 12, 20))
    _entry(big, finn, 4, date(2026, 12, 26))
    _entry(big, ola, 3, date(2026, 12, 21), element="Finishing")
    project = db.session.get(Project, big["project"].id)
    rep = PC.package_cost_report(project)
    rows = {r["package"].display_name: r for r in rep["rows"]}
    assert rep["state"] == "OK" and rep["gap_hours"] == M("0.00")
    assert rows["Framing"]["actual_labour"] == (M(5) * old_rate + M(4) * new_rate).quantize(M("0.01"))
    assert rows["Finishing"]["actual_labour"] == (M(3) * r_ola).quantize(M("0.01"))
    mon = assemble_monitor_v1(project, org)["with_approved_time"]
    assert mon["state"] == "OK" and mon["labour_hours"] == rep["totals"]["actual_hours"] == M("12.00")
    assert rep["totals"]["actual_labour"] == mon["labour_cost"]  # one number, whichever page shows it
    # the estimate stays the frozen comparison: unchanged by any actual
    assert rows["Framing"]["estimate_direct"] == M("8000.00") and rows["Framing"]["estimate_hours"] == M("40.00")
    for r in rep["rows"]:
        assert r["margin"] == r["revenue"] - r["forecast"]


def test_a_missing_person_profile_or_profile_in_force_is_incomplete_with_the_gap_hours_and_no_margin(app, big):
    org = big["org"]
    rae, finn, ola = _users()
    _person(org, rae, finn, "26", year=2026)
    _entry(big, finn, 5, date(2025, 12, 20))   # before the profile was in force
    _entry(big, ola, 3, date(2026, 12, 21))    # worker with no linked person at all
    _entry(big, finn, 2, date(2026, 12, 22))   # fully covered
    project = db.session.get(Project, big["project"].id)
    rep = PC.package_cost_report(project)
    row = next(r for r in rep["rows"] if r["package"].display_name == "Framing")
    assert rep["state"] == "INCOMPLETE" and rep["gap_hours"] == M("8.00") == row["gap_hours"]
    assert {g["reason"]: g["hours"] for g in rep["gaps"]} == {"NOT_LINKED": M("3.00"), "PREDATES_PROFILE": M("5.00")}
    assert row["actual_labour"] is None and row["forecast"] is None and row["margin"] is None
    assert rep["totals"]["actual_labour"] is None and rep["totals"]["forecast"] is None and rep["totals"]["margin"] is None
    assert row["actual_hours"] == M("10.00")  # the hours themselves are still shown
    mon = assemble_monitor_v1(project, org)["with_approved_time"]
    assert mon["state"] == "INCOMPLETE" and mon["gap_hours"] == rep["gap_hours"] and "gm" not in mon and "total" not in mon
    _fresh(); html = big["admin"].get(f"/projects/{project.id}/package-controls").get_data(as_text=True)
    assert "data-cost-incomplete" in html and "Incomplete" in html


def test_closeout_records_the_incomplete_state_and_later_records_are_new_never_rewrites(app, big):
    org, a = big["org"], big["admin"]
    rae, finn, ola = _users()
    pid = big["project"].id
    _entry(big, finn, 6, date(2026, 12, 22))  # finn has no profile yet
    assert _post(a, f"/projects/{pid}/package-controls", note="Early").status_code == 302
    db.session.expire_all()
    first = ProjectCloseoutRecord.query.filter_by(project_id=pid).one()
    first_json = first.report_json
    payload = json.loads(first_json)
    assert payload["cost_state"] == "INCOMPLETE" and payload["gap_hours"] == "6.00" and payload["totals"]["margin"] is None
    assert all(p["margin"] is None and p["forecast"] is None for p in payload["packages"] if p["name"] == "Framing")
    assert _post(a, f"/projects/{pid}/package-controls", note="Early").status_code == 302  # replay: nothing new
    _person(org, rae, finn, "26", year=2026)  # the mapping is fixed afterwards
    db.session.expire_all()
    assert db.session.get(ProjectCloseoutRecord, first.id).report_json == first_json  # history is not rewritten
    assert _post(a, f"/projects/{pid}/package-controls", note="Complete").status_code == 302
    db.session.expire_all()
    records = ProjectCloseoutRecord.query.filter_by(project_id=pid).order_by(ProjectCloseoutRecord.id).all()
    assert len(records) == 2 and records[0].report_json == first_json
    later = json.loads(records[1].report_json)
    assert later["cost_state"] == "OK" and later["totals"]["margin"] is not None and later["gap_hours"] == "0.00"
    assert {p["name"]: p["projects"] for p in PC.calibration_proposals(org)}["Framing"] == 1


def test_extra_work_time_pressed_twice_is_one_entry_and_one_new_work_item_while_distinct_entries_are_kept(app, big):
    pid = big["project"].id
    finn = _users()[1]
    items_before = ProjectWorkElement.query.filter_by(project_id=pid).count()
    extra = dict(project_work_activity_id=0, hours="2", work_date=str(date.today()), extra_work_description="Replace rotten sill")
    for _ in range(2):
        _fresh(); big["field"].post(f"/field/projects/{pid}/time", data=extra)
    db.session.expire_all()
    assert LabourTimeEntry.query.filter_by(project_id=pid, worker_user_id=finn.id).count() == 1
    assert ProjectWorkElement.query.filter_by(project_id=pid).count() == items_before + 1  # one new work item, not two
    # different wording, hours or day is a different, legitimate entry
    for d in (dict(extra, extra_work_description="Patch drywall"), dict(extra, hours="3")):
        _fresh(); big["field"].post(f"/field/projects/{pid}/time", data=d)
    db.session.expire_all()
    assert LabourTimeEntry.query.filter_by(project_id=pid, worker_user_id=finn.id).count() == 3
    assert ProjectWorkElement.query.filter_by(project_id=pid).count() == items_before + 3


# ---------------------------------------------------------------------------------- V2-006: hours on work with no package
def _unassign(big, element="Framing", stage="none"):
    el = big["elements"][element]
    el.guided_stage_id = None if stage == "none" else stage
    db.session.commit()


@pytest.mark.parametrize("stage", ["none", 999999])
def test_approved_hours_on_unassigned_or_stale_work_count_once_in_hours_cost_and_closeout(app, big, stage):
    org = big["org"]
    rae, finn, ola = _users()
    r = _person(org, rae, finn, "26", year=2026)
    _unassign(big, "Framing", stage)
    _entry(big, finn, 5, date(2026, 12, 22))
    project = db.session.get(Project, big["project"].id)
    rep = PC.package_cost_report(project)
    mon = assemble_monitor_v1(project, org)["with_approved_time"]
    assert mon["labour_hours"] == M("5.00") and mon["labour_cost"] == (M(5) * r).quantize(M("0.01"))
    assert rep["totals"]["actual_hours"] == M("5.00")                       # was 0
    assert rep["totals"]["actual_labour"] == mon["labour_cost"] == M("156.25")  # was 0 for a stale stage id
    assert next(x for x in rep["rows"] if x["package"].display_name == "Framing")["actual_hours"] == M("0.00")
    assert rep["unlinked"]["actual_hours"] == M("5.00") and rep["unlinked"]["actual_labour"] == M("156.25")
    assert rep["unlinked"]["inactive_hours"] == (M("5.00") if stage != "none" else M("0.00"))
    # exactly once: the same hours are not also in a package row, and the forecast carries them once
    assert sum((x["actual_hours"] for x in rep["rows"]), M(0)) + rep["unlinked"]["actual_hours"] == rep["totals"]["actual_hours"]
    assert rep["totals"]["forecast"] == (sum((x["forecast"] for x in rep["rows"]), M(0)) + M("156.25"))
    _fresh(); html = big["admin"].get(f"/projects/{project.id}/package-controls").get_data(as_text=True)
    assert "data-unallocated" in html and "5.00 h" in html and "156.25" in html
    # the closeout keeps the same totals and says where the hours sat
    assert _post(big["admin"], f"/projects/{project.id}/package-controls", note="x").status_code == 302
    db.session.expire_all()
    payload = json.loads(ProjectCloseoutRecord.query.filter_by(project_id=project.id).one().report_json)
    assert payload["totals"]["actual_hours"] == "5.00" and payload["totals"]["actual_labour"] == "156.25"
    assert payload["unallocated"]["actual_hours"] == "5.00" and payload["unallocated"]["actual_labour"] == "156.25"


def test_unallocated_hours_with_a_gap_make_the_whole_report_incomplete_not_zero(app, big):
    org = big["org"]
    rae, finn, ola = _users()
    _unassign(big, "Framing", 999999)
    _entry(big, ola, 4, date(2026, 12, 22))  # no linked person
    project = db.session.get(Project, big["project"].id)
    rep = PC.package_cost_report(project)
    assert rep["state"] == "INCOMPLETE" and rep["gap_hours"] == M("4.00") and rep["totals"]["actual_hours"] == M("4.00")
    assert rep["totals"]["actual_labour"] is None and rep["totals"]["margin"] is None and rep["totals"]["actual_margin"] is None
    assert rep["unlinked"]["actual_labour"] is None and rep["unlinked"]["gap_hours"] == M("4.00")


def test_billed_change_order_work_with_no_package_is_revenue_once_and_forecast_differs_from_margin_to_date(app, big):
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status

    org = big["org"]
    rae, finn, ola = _users()
    _person(org, rae, finn, "26", year=2026)
    project = db.session.get(Project, big["project"].id)
    base = PC.package_cost_report(project)
    chg = create_change_order(project=project, title="Extra footing", markup_percent=10, tax_percent=13, organization_id=org)
    add_change_order_item(chg, description="Footing", quantity=1, unit="ls", unit_price="1000.00", organization_id=org)
    update_change_order_status(chg, "Approved", organization_id=org)
    _entry(big, finn, 6, date(2026, 12, 22))
    rep = PC.package_cost_report(db.session.get(Project, big["project"].id))
    billed = M(chg.total) - M(chg.tax)
    assert rep["unlinked"]["change"] == billed == M("1100.00")
    assert rep["totals"]["change"] == base["totals"]["change"] + billed
    assert rep["totals"]["revenue"] == sum((x["revenue"] for x in rep["rows"]), M(0)) + billed  # counted once
    t = rep["totals"]
    # forecast margin looks to completion (the estimate's labour still to be spent); margin to date counts only what is spent
    assert t["forecast_margin"] == t["margin"] == t["revenue"] - t["forecast"]
    # margin to date is on cost actually posted (nothing yet) + approved labour; a commitment is not spent
    assert t["actual_cost_to_date"] == t["actual_labour"] and t["actual_margin"] == t["revenue"] - t["actual_labour"]
    assert t["actual_margin"] > t["forecast_margin"]
    assert all(x["actual_margin"] is None for x in rep["rows"])  # posted cost is not tied to a package: job level only


def test_totals_tie_to_the_monitor_to_the_cent_and_any_rounding_is_shown(app, big):
    org = big["org"]
    rae, finn, ola = _users()
    _person(org, rae, finn, "26.37", year=2026)
    _person(org, rae, ola, "41.37", year=2026)
    for i, h in enumerate(("0.37", "1.13", "2.07", "0.61")):
        _entry(big, finn if i % 2 else ola, h, date(2026, 12, 14 + i), element="Framing" if i < 2 else "Finishing")
    _unassign(big, "Finishing", 999999)
    project = db.session.get(Project, big["project"].id)
    rep = PC.package_cost_report(project)
    mon = assemble_monitor_v1(project, org)["with_approved_time"]
    assert rep["totals"]["actual_hours"] == mon["labour_hours"] == M("4.18")
    assert rep["totals"]["actual_labour"] == mon["labour_cost"]
    shown = sum((x["actual_labour"] for x in rep["rows"]), M(0)) + rep["unlinked"]["actual_labour"]
    assert shown + rep["rounding"] == rep["totals"]["actual_labour"] and abs(rep["rounding"]) <= M("0.02")


def test_commitments_are_not_posted_cost_and_posted_cost_counts_once_with_the_monitor(app, big):
    from app.models import FieldReceipt
    from app.models.procurement_governance import SubcontractCommitment
    from app.services.direct_cost_actuals import create_direct_cost_actual

    org = big["org"]
    rae, finn, ola = _users()
    _person(org, rae, finn, "26", year=2026)
    _entry(big, finn, 8, date(2026, 12, 22))
    project = db.session.get(Project, big["project"].id)
    framing = big["packages"]["Framing"]
    before = PC.package_cost_report(project)
    assert before["totals"]["posted_direct"] == M("0.00") and before["posted"]["any"] is False
    assert any("No direct costs have been posted" in n for n in before["coverage_notes"])
    # an approved subcontract of $4,000 on Framing is a commitment: forecast and committed move, cost to date does not
    db.session.add(SubcontractCommitment(organization_id=org, project_id=project.id, guided_stage_id=framing.id,
                                         subcontractor_name="Synthetic Framers", scope_text="Frame", amount=M("4000.00"),
                                         status="APPROVED", proposed_by_name="Rae"))
    db.session.commit()
    mid = PC.package_cost_report(project)
    assert mid["totals"]["committed"] == M("4000.00") and mid["totals"]["posted_direct"] == M("0.00")
    assert mid["totals"]["actual_cost_to_date"] == mid["totals"]["actual_labour"] == M("250.00")
    assert mid["totals"]["committed_not_posted"] == M("4000.00")
    assert any("committed" in n and "not yet posted" in n for n in mid["coverage_notes"])
    # $1,500 of it is then posted as a recorded cost: posted counts once, matches the monitor, and the commitment is not added again
    create_direct_cost_actual(project, cost_class="subcontract", amount="1500.00", incurred_on=date(2026, 12, 23),
                              actor_display_name="Rae", organization_id=org)
    rep = PC.package_cost_report(project)
    mon = assemble_monitor_v1(project, org)["with_approved_time"]
    posted_by_monitor = mon["other_costs"] + mon["receipt_cost"]
    assert rep["totals"]["posted_direct"] == posted_by_monitor == M("1500.00")
    assert rep["totals"]["actual_cost_to_date"] == mon["total"] == M("1750.00")
    assert rep["totals"]["actual_margin"] == rep["totals"]["revenue"] - mon["total"]
    assert rep["totals"]["committed_not_posted"] == M("2500.00")
    # the forecast keeps the larger of estimate and commitment: the posted cost is inside the commitment, not on top of it
    assert rep["totals"]["forecast"] == mid["totals"]["forecast"]
    # typed-in labour is left out, as the monitor leaves it out
    create_direct_cost_actual(project, cost_class="labour", amount="999.00", incurred_on=date(2026, 12, 23),
                              actor_display_name="Rae", organization_id=org)
    again = PC.package_cost_report(project)
    assert again["totals"]["posted_direct"] == M("1500.00") and again["totals"]["actual_cost_to_date"] == M("1750.00")


def test_posted_cost_above_every_commitment_and_estimate_raises_the_forecast_not_just_the_actual(app, big):
    from app.services.direct_cost_actuals import create_direct_cost_actual

    org = big["org"]
    rae, finn, ola = _users()
    _person(org, rae, finn, "26", year=2026)
    project = db.session.get(Project, big["project"].id)
    base = PC.package_cost_report(project)["totals"]
    create_direct_cost_actual(project, cost_class="material", amount="50000.00", incurred_on=date(2026, 12, 23),
                              actor_display_name="Rae", organization_id=org)
    t = PC.package_cost_report(project)["totals"]
    assert t["posted_direct"] == M("50000.00") and t["forecast"] > base["forecast"]
    nl = sum((x["estimate_direct"] for x in PC.package_cost_report(project)["rows"]), M(0))
    assert t["forecast"] >= t["posted_direct"] and t["actual_margin"] < 0


def test_approved_change_order_revenue_equals_the_monitors(app, big):
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status

    org = big["org"]
    project = db.session.get(Project, big["project"].id)
    for title, status in (("Approved one", "Approved"), ("Still draft", None)):
        chg = create_change_order(project=project, title=title, markup_percent=10, tax_percent=13, organization_id=org)
        add_change_order_item(chg, description="x", quantity=1, unit="ls", unit_price="1000.00", organization_id=org)
        if status:
            update_change_order_status(chg, status, organization_id=org)
    rep = PC.package_cost_report(db.session.get(Project, project.id))
    mon = assemble_monitor_v1(db.session.get(Project, project.id), org)
    assert rep["totals"]["change"] == mon["approved_co_revenue_delta"] == M("1100.00")  # the draft is not revenue
