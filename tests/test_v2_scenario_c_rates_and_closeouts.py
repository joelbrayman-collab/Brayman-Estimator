"""V2 Scenario C/F (automated, synthetic): rates, margin and closeout stay consistent. Mixed person cost rates add up
person by person; a worker with no cost profile makes the job cost incomplete instead of guessed; a change order's markup is
part of billed revenue; the approval, the package report, the invoices and the proposal agree to the cent; wage figures stay off
pages that do not need them; legitimate separate time entries are kept while a double press is one; a changed closeout is
recorded again, a replayed one is not, and each project counts once in the calibration proposals."""
from __future__ import annotations

from datetime import date
from decimal import Decimal as M

import pytest

from app import db
from app.models import LabourTimeEntry, Project
from app.models.accounting import CustomerInvoice
from app.models.closeout import ProjectCloseoutRecord
from app.models.person import OrganizationPerson
from app.models.user import User
from app.services import labour_cost_profile as LCP
from app.services import package_controls as PC
from app.services.employee_rates import link_person_to_user
from app.services.local_time import local_today
from app.services.monitor import assemble_monitor_v1
from app.services.time_entry import approve_time, submit_time
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import _post, co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import _hours, _send_time, big  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _person(org, owner, user, wage, *, year=None):
    year = year or local_today().year
    person = OrganizationPerson(organization_id=org, full_name=f"{user.display_name} (person)", address="2 Synthetic Rd",
                                mobile_number="555-0102", email_address=f"p{user.id}@example.invalid", hourly_wage=M(wage),
                                created_by_user_id=owner.id, updated_by_user_id=owner.id)
    db.session.add(person)
    db.session.commit()
    LCP.save_profile(person, LCP.parse_inputs({"hourly_wage": str(wage)}, year=year, company_wsib=M("3.55")), actor_user=owner,
                     wsib_override=False, reason="synthetic", effective_from=date(year, 1, 1))
    link_person_to_user(org, person.id, user.id, actor=owner)
    return LCP.loaded_rate_for(person)


def _approved(big, user, hours, project=None):
    admin = User.query.filter_by(email="rae@example.invalid").one()
    if user.id == admin.id:  # nobody approves their own time
        admin = User.query.filter_by(email="ola@example.invalid").one()
    e = submit_time(project_id=big["project"].id, project_work_activity_id=big["activity"].id, hours=str(hours),
                    work_date=local_today(), worker_user_id=user.id, organization_id=big["org"])
    approve_time(time_entry_id=e.id, reviewer_user_id=admin.id, organization_id=big["org"])
    return e


def test_change_order_markup_is_billed_revenue_and_approval_report_invoices_and_proposal_agree(app, big):
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status
    org, pid, prop = big["org"], big["project"].id, big["proposal"]
    chg = create_change_order(project=big["project"], title="Extra trim", markup_percent=10, tax_percent=13, organization_id=org)
    add_change_order_item(chg, description="Trim", quantity=1, unit="ls", unit_price="600.00", organization_id=org,
                          guided_stage_id=big["elements"]["Finishing"].guided_stage_id)
    add_change_order_item(chg, description="Paint", quantity=1, unit="ls", unit_price="400.00", organization_id=org,
                          guided_stage_id=big["elements"]["Framing"].guided_stage_id)
    update_change_order_status(chg, "Approved", organization_id=org)
    billed_pre_tax = M(chg.total) - M(chg.tax)
    assert billed_pre_tax == M("1100.00")  # 1000 of work plus the change order's own 10% markup
    report = PC.package_cost_report(db.session.get(Project, pid))
    rows = {r["package"].display_name: r for r in report["rows"]}
    assert rows["Finishing"]["change"] + rows["Framing"]["change"] == billed_pre_tax
    assert rows["Finishing"]["change"] == M("660.00") and rows["Framing"]["change"] == M("440.00")
    # approval record (embedded margin) = report = proposal = invoices, to the cent
    import json
    from app.models.estimate_approval import EstimateApproval
    summary = json.loads(EstimateApproval.query.filter_by(organization_id=org).one().summary_json)
    approved = sum((M(r["sell_price"]) for r in summary["included"]), M("0"))
    contract = M(prop.total) - M(prop.tax_amount)
    assert approved == contract  # the approval's embedded margin is the contract price before HST
    assert report["totals"]["estimate_sell"] == contract
    assert report["totals"]["revenue"] == contract + billed_pre_tax
    for kw in (dict(proposal_id=prop.id, kind="FINAL"), dict(change_order_id=chg.id)):
        assert _post(big["office"], f"/accounting/projects/{pid}/invoices/new", **kw).status_code in (200, 302)
    db.session.expire_all()
    billed = sum((M(i.subtotal) for i in CustomerInvoice.query.filter_by(organization_id=org)), M("0"))
    assert billed == report["totals"]["revenue"]


def test_mixed_person_rates_add_person_by_person_and_a_missing_profile_makes_cost_incomplete_not_guessed(app, big):
    org = big["org"]
    admin = User.query.filter_by(email="rae@example.invalid").one()
    finn, ola = User.query.filter_by(email="finn@example.invalid").one(), User.query.filter_by(email="ola@example.invalid").one()
    from app.services.schedule import assign_user
    from app.models import WorkScheduleItem
    assign_user(WorkScheduleItem.query.filter_by(project_id=big["project"].id).one().id, worker_user_id=ola.id, organization_id=org)
    r_finn, r_ola = _person(org, admin, finn, "26"), _person(org, admin, ola, "41.37")
    assert r_finn != r_ola and r_finn > 0
    _approved(big, finn, 6)
    _approved(big, ola, 4)
    project = db.session.get(Project, big["project"].id)
    timed = assemble_monitor_v1(project, org)["with_approved_time"]
    assert timed["state"] == "OK" and timed["labour_hours"] == M("10.00")
    assert timed["labour_cost"] == M(6) * r_finn + M(4) * r_ola  # each person at their own rate, never an average
    # a worker with no cost profile: say so, show no margin, never guess a rate
    _approved(big, admin, 2)
    timed = assemble_monitor_v1(project, org)["with_approved_time"]
    assert timed["state"] == "INCOMPLETE" and timed["gap_hours"] == M("2.00") and "gm" not in timed and "total" not in timed
    # the package report counts the same approved hours; returned and submitted time counts in neither
    pending = submit_time(project_id=project.id, project_work_activity_id=big["activity"].id, hours="3", work_date=local_today(),
                          worker_user_id=finn.id, organization_id=org)
    assert PC.package_cost_report(project)["totals"]["actual_hours"] == M("12.00") == assemble_monitor_v1(project, org)["with_approved_time"]["labour_hours"]
    assert db.session.get(LabourTimeEntry, pending.id).status == "SUBMITTED"
    # wage and rate figures are not on the economics page, and people without the economics permission cannot open it
    pid = project.id
    _fresh(); html = big["admin"].get(f"/projects/{pid}/package-controls").get_data(as_text=True)
    for secret in (str(r_finn), str(r_ola), "26.00", "41.37"):
        assert secret not in html, secret
    for who in (big["office"], big["field"]):
        _fresh(); assert who.get(f"/projects/{pid}/package-controls").status_code in (302, 403, 404)


def test_legitimate_separate_entries_are_kept_a_double_press_is_one_and_the_day_cap_holds(app, big):
    org, pid = big["org"], big["project"].id
    finn, ola = User.query.filter_by(email="finn@example.invalid").one(), User.query.filter_by(email="ola@example.invalid").one()
    from app.models import WorkScheduleItem
    from app.services.schedule import assign_user
    assign_user(WorkScheduleItem.query.filter_by(project_id=pid).one().id, worker_user_id=ola.id, organization_id=org)
    assert _send_time(big, "4").status_code == 302
    assert _send_time(big, "4").status_code == 302  # double press: one
    e = submit_time(project_id=pid, project_work_activity_id=big["activity"].id, hours="4", work_date=local_today(),
                    worker_user_id=ola.id, organization_id=org)  # a different person at the same moment: kept
    db.session.expire_all()
    assert sorted(h for _s, h in _hours(big)) == [M("4.00"), M("4.00")]
    first = LabourTimeEntry.query.filter_by(worker_user_id=finn.id).one()
    from datetime import timedelta
    first.submitted_at -= timedelta(minutes=5)  # the second block of 4 h really was a separate sitting
    db.session.commit()
    assert _send_time(big, "4").status_code == 302
    db.session.expire_all()
    assert LabourTimeEntry.query.filter_by(worker_user_id=finn.id).count() == 2
    assert _send_time(big, "5").status_code == 302  # a different amount is a different entry, even at once
    assert _send_time(big, "20").status_code in (200, 302)  # over the 24 h day: refused with the reason, nothing added
    db.session.expire_all()
    assert sorted(h for e2 in LabourTimeEntry.query.filter_by(worker_user_id=finn.id) for h in [M(e2.hours)]) == [M("4.00"), M("4.00"), M("5.00")]
    assert e.id and LabourTimeEntry.query.filter_by(worker_user_id=ola.id).count() == 1


def test_a_changed_closeout_is_recorded_again_a_replay_is_not_and_the_project_counts_once(app, big):
    org, pid, a = big["org"], big["project"].id, big["admin"]
    finn = User.query.filter_by(email="finn@example.invalid").one()
    _approved(big, finn, 6)
    assert _post(a, f"/projects/{pid}/package-controls", note="First").status_code == 302
    assert _post(a, f"/projects/{pid}/package-controls", note="First").status_code == 302  # replay
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 1
    extra = LabourTimeEntry(organization_id=org, worker_user_id=finn.id, worker_display_name=finn.display_name,
                            work_date=date(2026, 12, 20), hours=M("10"), project_id=pid,
                            project_work_element_id=big["activity"].project_work_element_id, project_work_activity_id=big["activity"].id,
                            project_name="x", element_display_name="Framing", activity_display_name="a", scope_origin="ORIGINAL",
                            status="APPROVED")
    db.session.add(extra)
    db.session.commit()  # more approved hours since: the closeout has changed
    assert _post(a, f"/projects/{pid}/package-controls", note="After more hours").status_code == 302
    assert _post(a, f"/projects/{pid}/package-controls", note="After more hours").status_code == 302  # replay of the new one
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 2
    proposals = {p["name"]: p for p in PC.calibration_proposals(org)}
    assert proposals["Framing"]["projects"] == 1  # one project, its latest closeout
    assert proposals["Framing"]["average_factor"] == (M("16") / M("40")).quantize(M("0.001"))
    assert PC.calibration_proposals(ORG_DEFAULT()) == []


def ORG_DEFAULT():
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    return DEFAULT_ORGANIZATION_ID
