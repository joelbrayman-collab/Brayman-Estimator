"""V2 P3 / FG-042 (automated, synthetic, isolated SQLite): the project Labour table uses the monitor's rule (an unlinked worker is
a gap, never an actual; the company rate is only a labelled provisional figure); overlapping and repeated time and payment
actions change money once; legitimate distinct entries are kept; roles stay apart. True parallel threads are not exercised on
SQLite: stale-view overlap is simulated by changing the row underneath an already-loaded object."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app import db
from app.models import Client, LabourTimeEntry
from app.models.company_admin import ClientLocation
from app.models.service_job import ServiceJobInvoice
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.monitor import assemble_monitor_v1
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.project_performance import assemble_project_labour_cost
from app.services.time_entry import TimeEntryError, approve_time, return_time, submit_time
from tests.test_work_time_fg035 import app  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _person, _profile, _worker_user  # noqa: F401
from tests.test_field_time_labour_2026_10_22 import BEN, KEVIN, TODAY, _client, _setup
from tests.test_v2_service_job_end_to_end import DAY, _call, _linked_worker


def test_labour_table_matches_the_monitor_gap_rule_and_keeps_the_company_rate_provisional(app):
    ben, kevin, project, activity = _setup()  # Kevin has no linked person cost profile
    e = submit_time(project_id=project.id, project_work_activity_id=activity.id, hours="3", work_date=TODAY, worker_user_id=kevin.id)
    approve_time(time_entry_id=e.id, reviewer_user_id=ben.id)
    cost = assemble_project_labour_cost(ORG, project.id)
    t = cost["total"]
    assert t["actual_cost"] == D("0.00") and t["person_rated_hours"] == D("0.00")
    assert t["gap_hours"] == D("3.00") and t["cost_state"] == "INCOMPLETE" and t["cost_difference"] is None
    assert t["provisional_cost"] == D("195.00")  # 3 h x the $65 company rate: labelled provisional, never an actual
    assert [g["reason"] for g in cost["coverage_gaps"]] == ["NOT_LINKED"]
    mon = assemble_monitor_v1(project, ORG)["with_approved_time"]
    assert mon["state"] == "INCOMPLETE" and mon["gap_hours"] == t["gap_hours"] and "total" not in mon and "gm" not in mon
    hub = _client(app, BEN).get(f"/projects/{project.id}").get_data(as_text=True)
    assert "data-labour-incomplete" in hub and "provisional at the company rate, not counted: $195.00" in hub


def test_a_linked_worker_is_an_actual_and_the_table_is_complete_again(app):
    from app.services.employee_rates import link_person_to_user

    ben, kevin, project, activity = _setup()
    owner = _owner()
    person = _person(owner)
    _profile(person, owner, 26, year=TODAY.year, effective_from=TODAY.replace(month=1, day=1))
    link_person_to_user(ORG, person.id, kevin.id, actor=owner)
    e = submit_time(project_id=project.id, project_work_activity_id=activity.id, hours="4", work_date=TODAY, worker_user_id=kevin.id)
    approve_time(time_entry_id=e.id, reviewer_user_id=ben.id)
    t = assemble_project_labour_cost(ORG, project.id)["total"]
    assert t["cost_state"] == "OK" and t["gap_hours"] == D("0.00") and t["provisional_cost"] == D("0.00")
    assert t["actual_cost"] == D("124.80") == assemble_monitor_v1(project, ORG)["with_approved_time"]["labour_cost"]
    assert t["cost_difference"] is not None


def test_time_actions_repeated_or_overlapping_change_it_once_and_distinct_entries_are_kept(app):
    ben, kevin, project, activity = _setup()
    kw = dict(project_id=project.id, project_work_activity_id=activity.id, work_date=TODAY, worker_user_id=kevin.id)
    first = submit_time(hours="2", **kw)
    assert submit_time(hours="2", **kw).id == first.id  # double press: same entry
    other = submit_time(hours="3", **kw)  # different hours: a legitimate second entry
    assert other.id != first.id
    approve_time(time_entry_id=first.id, reviewer_user_id=ben.id)
    with pytest.raises(TimeEntryError):  # a second approval (stale page, double click) changes nothing
        approve_time(time_entry_id=first.id, reviewer_user_id=ben.id)
    with pytest.raises(TimeEntryError):  # approved time cannot also be returned by a stale page
        return_time(time_entry_id=first.id, reviewer_user_id=ben.id, reason="stale page")
    return_time(time_entry_id=other.id, reviewer_user_id=ben.id, reason="Wrong day")
    with pytest.raises(TimeEntryError):
        return_time(time_entry_id=other.id, reviewer_user_id=ben.id, reason="Wrong day")
    with pytest.raises(TimeEntryError):  # returned time cannot be approved until it is sent again
        approve_time(time_entry_id=other.id, reviewer_user_id=ben.id)
    db.session.expire_all()
    rows = LabourTimeEntry.query.filter_by(project_id=project.id, worker_user_id=kevin.id).order_by(LabourTimeEntry.id).all()
    assert [(r.hours, r.status) for r in rows] == [(D("2.00"), "APPROVED"), (D("3.00"), "RETURNED")]
    # the field user cannot approve anyone's time
    r = _client(app, KEVIN).post(f"/time/{other.id}/approve")
    assert r.status_code in (302, 403)
    db.session.expire_all()
    assert db.session.get(LabourTimeEntry, other.id).status == "RETURNED"


def _invoiced_call(owner):
    worker = _linked_worker(owner)
    order = _call(owner, worker)
    t = sj.add_time(ORG, order.id, user=worker, hours="6", work_date=DAY, submission_token="t1")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    sj.create_invoice(ORG, order.id, user=owner, bill_rate="95", tax_percent="13")
    return order, worker


def test_service_payment_retries_overlap_and_reversals_move_the_money_once(app):
    owner = _owner()
    order, worker = _invoiced_call(owner)
    inv = sj.live_invoice(ORG, order.id)
    total = D(inv.total)
    p1 = sj.record_payment(ORG, order.id, user=owner, amount="200", method="CASH", submission_token="tok-1")
    assert sj.record_payment(ORG, order.id, user=owner, amount="200", method="CASH", submission_token="tok-1").id == p1.id
    # a second device, a moment later, paying the whole invoice from a stale screen: the amount is judged on the fresh balance
    stale = db.session.get(ServiceJobInvoice, inv.id)
    assert D(stale.amount_paid) == D("200.00")
    db.session.execute(text("update service_job_invoices set amount_paid = :v where id = :i"), {"v": str(total), "i": inv.id})
    db.session.commit()   # the other worker's payment is committed; this session still holds the stale figure until the action claims the company
    with pytest.raises(sw.ServiceError, match="more than is owing"):
        sj.record_payment(ORG, order.id, user=owner, amount="100", method="CASH", submission_token="tok-2")
    assert D(sj.live_invoice(ORG, order.id).amount_paid) == total  # nothing added on top of the fresh figure
    # put the ledger back to the true state, then reverse twice
    db.session.execute(text("update service_job_invoices set amount_paid = 200 where id = :i"), {"i": inv.id})
    db.session.commit()
    sj.reverse_payment(ORG, order.id, p1.id, user=owner, reason="Wrong customer")
    with pytest.raises(sw.ServiceError, match="already reversed"):
        sj.reverse_payment(ORG, order.id, p1.id, user=owner, reason="Wrong customer")
    assert D(sj.live_invoice(ORG, order.id).amount_paid) == D("0.00")  # subtracted once, not twice
    again = sj.record_payment(ORG, order.id, user=owner, amount="200", method="CASH", submission_token="tok-3")
    assert again.id != p1.id and D(sj.live_invoice(ORG, order.id).amount_paid) == D("200.00")
    with pytest.raises(sw.ServiceError, match="Say why"):
        sj.reverse_payment(ORG, order.id, again.id, user=owner, reason=" ")
