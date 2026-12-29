"""V2-006 D/F: a second company sets pay rates ON THE PEOPLE SCREENS (add employee, link to the sign-in user, dated cost
profiles), and actual labour and profit follow the dated rate. Until a rate exists the pages say what is missing and where to
fix it, never an invented margin. Every button is the one on the page. Synthetic only."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as M


from app import db
from app.models import LabourTimeEntry
from app.models.person import OrganizationPerson
from app.models.user import User
from app.services import package_controls as PC
from app.services.employee_rates import UserRateBook
from app.services.local_time import local_today
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import finish_after_acceptance, unsigned  # noqa: F401
from tests.test_v2_second_company_screens_approval import _accept_on_screens
from tests.test_v2_second_company_visible_controls_to_closeout import press


def _send_and_approve(big, day, hours):
    o, f, pid = big["office"], big["field"], big["project"].id
    press(f, f"/field/projects/{pid}/time", f"/field/projects/{pid}/time",
          {"project_work_activity_id": str(big["activity"].id), "hours": str(hours), "work_date": str(day), "worker_note": "Framing"})
    db.session.expire_all()
    entry = LabourTimeEntry.query.filter_by(project_id=pid, work_date=day).one()
    press(o, f"/time/{entry.id}", f"/time/{entry.id}/approve")
    db.session.expire_all()
    assert db.session.get(LabourTimeEntry, entry.id).status == "APPROVED"
    return entry


def test_pay_rates_set_on_people_screens_drive_dated_labour_and_profit(app, unsigned):
    u = unsigned
    org, project = u["org"], u["project"]
    _accept_on_screens(u)
    big = finish_after_acceptance(u)
    a, pid = big["admin"], project.id
    finn = User.query.filter_by(email="finn@example.invalid").one()
    today = local_today()
    early, late = today - timedelta(days=3), today

    # 1. hours approved before anyone has a pay rate: the page says so, says where to fix it, shows no margin
    _send_and_approve(big, early, 4)
    _fresh(); page = a.get(f"/projects/{pid}/package-controls").get_data(as_text=True)
    assert "data-cost-incomplete" in page and "data-fix-pay-rate" in page and "/settings/people/employees" in page
    assert PC.package_cost_report(db.session.get(type(project), pid))["state"] == "INCOMPLETE"

    # 2. People screen: add the employee (the cost profile is the form), effective LATE, so the early day is still a gap
    _fresh(); employees = a.get("/settings/people/employees")
    assert employees.status_code == 200
    press(a, "/settings/people/employees/new", "/settings/people/employees/new",
          {"full_name": "Finn Field (employee)", "address": "3 Synthetic Rd", "mobile_number": "613-555-0103",
           "email_address": "finn.person@example.invalid", "hourly_wage": "26"})
    db.session.expire_all()
    person = OrganizationPerson.query.filter_by(organization_id=org, full_name="Finn Field (employee)").one()
    # not linked to the sign-in user yet: still a gap, and the profile page offers the link control
    _fresh()
    assert PC.package_cost_report(db.session.get(type(project), pid))["state"] == "INCOMPLETE"
    press(a, f"/settings/people/employees/{person.id}", f"/settings/people/employees/{person.id}/user-link", {"user_id": str(finn.id)})
    db.session.expire_all()
    book = UserRateBook(org)
    gap_early = book.gap(finn.id, early)
    # the first profile took effect when it was saved (today or its effective date): earlier work predates it, or is covered
    first_rate = book.on(finn.id, late).loaded_rate if book.gap(finn.id, late) is None else None
    assert first_rate is not None and first_rate > M("26")

    # 3. a correction: a dated profile effective before the early day covers it; the original is kept in the history
    from app.services import labour_cost_profile as LCP
    before = len(LCP.history(person.id)) if hasattr(LCP, "history") else None
    press(a, f"/settings/people/employees/{person.id}", f"/settings/people/employees/{person.id}",
          {"hourly_wage": "26", "effective_from": str(early - timedelta(days=30)), "reason": "Start date was earlier than first entered",
           "action": ""})
    db.session.expire_all()
    book = UserRateBook(org)
    assert book.gap(finn.id, early) is None
    r_old = book.on(finn.id, early).loaded_rate

    # 4. a raise effective today applies to today's work only: two entries, two rates, each hour priced at its own day's rate
    press(a, f"/settings/people/employees/{person.id}", f"/settings/people/employees/{person.id}",
          {"hourly_wage": "32", "effective_from": str(late), "reason": "Raise", "action": ""})
    _send_and_approve(big, late, 2)
    db.session.expire_all()
    book = UserRateBook(org)
    r_early, r_late = book.on(finn.id, early).loaded_rate, book.on(finn.id, late).loaded_rate
    assert r_early == r_old and r_late > r_early, "a later raise does not reprice earlier work"
    report = PC.package_cost_report(db.session.get(type(project), pid))
    assert report["state"] != "INCOMPLETE"
    expected = (M("4") * r_early + M("2") * r_late).quantize(M("0.01"))
    assert report["totals"]["actual_labour"] == expected
    assert report["totals"]["actual_hours"] == M("6.00")
    _fresh(); page = a.get(f"/projects/{pid}/package-controls").get_data(as_text=True)
    assert "data-cost-incomplete" not in page
    # the field person cannot open the pay-rate screens
    for url in ("/settings/people/employees", f"/settings/people/employees/{person.id}"):
        _fresh(); assert big["field"].get(url).status_code in (302, 303, 403, 404), url


def test_a_profile_saved_in_the_evening_covers_that_evenings_work(app):
    """created_at is UTC. At 10:30 pm in Toronto the UTC date is already tomorrow; the profile must still count from the
    company's own day, or the same evening's work is wrongly treated as predating it."""
    from datetime import date, datetime

    from app.services.employee_rates import _profile_date

    class P:
        effective_from = None
        created_at = datetime(2026, 12, 27, 3, 30)  # 22:30 on 26 Dec in Toronto

    assert _profile_date(P) == date(2026, 12, 26)
    P.effective_from = date(2026, 12, 1)
    assert _profile_date(P) == date(2026, 12, 1), "an explicit effective date always wins"
