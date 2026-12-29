"""Actual-cost entries under simultaneous presses on a real file database with independent clients: one form pressed twice at
once is one row, separate invoices are separate rows, a correction pressed twice is one correction, and a stale different
correction is a clean 409. Synthetic only; no migration."""
from __future__ import annotations

import threading
import uuid
from decimal import Decimal as D

import pytest

from tests.test_v2_field_week_from_seed import week, _login  # noqa: F401

DAY = "2026-09-02"


def _project(app, email):
    from app import db
    from app.models import Client, Project
    from app.models.user import User, UserMembership
    from app.services.access_domains import ACCESS_DOMAIN_PROJECT_PERFORMANCE, grant_access_domain
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    user = User.query.filter_by(email=email).one()
    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=DEFAULT_ORGANIZATION_ID).one()
    grant_access_domain(membership_id=membership.id, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
    c = Client(name="Race client", organization_id=DEFAULT_ORGANIZATION_ID)
    db.session.add(c)
    db.session.flush()
    p = Project(name="Race job", client_id=c.id, organization_id=DEFAULT_ORGANIZATION_ID, status="Estimating")
    db.session.add(p)
    db.session.commit()
    return p


def _clients(week, n):
    seed, out, app, *_ = week
    result = []
    for _ in range(n):
        s = app.test_client()
        _login(s, app, seed.OFFICE[0])
        result.append(s)
    return result


def _fire(jobs):
    """jobs: [(client, url, data)] all released at the same instant. Returns the status codes."""
    barrier, codes, errors = threading.Barrier(len(jobs)), [None] * len(jobs), []

    def go(i):
        client, url, data = jobs[i]
        barrier.wait(timeout=20)
        try:
            codes[i] = client.post(url, data=data).status_code
        except Exception as exc:  # reported with the codes, never swallowed
            errors.append(repr(exc)[:300])

    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert not errors, errors
    return codes


def _rows(project):
    from app import db
    from app.models import ProjectDirectCostActual

    db.session.expire_all()
    return ProjectDirectCostActual.query.filter_by(project_id=project.id).order_by(ProjectDirectCostActual.id).all()


def _total(project):
    from app import db
    from app.services.direct_cost_actuals import actual_direct_cost_to_date

    db.session.expire_all()
    return actual_direct_cost_to_date(project.organization_id, project.id)


def _entry(token, note, amount="19.38"):
    return {"cost_class": "material", "amount": amount, "incurred_on": DAY, "note": note, "entry_token": token}


def test_three_invoices_each_pressed_twice_at_once_record_exactly_three_rows(week):
    app = week[2]
    project = _project(app, week[0].OFFICE[0])
    url = f"/projects/{project.id}/direct-cost-actuals"
    clients = _clients(week, 2)
    tokens = [uuid.uuid4().hex for _ in range(3)]
    jobs = [(clients[i % 2], url, _entry(tokens[i % 3], f"Invoice {1001 + i % 3}")) for i in range(6)]
    codes = _fire(jobs)
    assert all(code == 302 for code in codes), codes
    rows = _rows(project)
    assert sorted(r.note for r in rows) == ["Invoice 1001", "Invoice 1002", "Invoice 1003"]
    assert _total(project) == D("58.14")                      # 3 x 19.38, each invoice counted once
    assert len({r.provenance for r in rows}) == 3


def test_two_clients_pressing_the_same_invoice_on_different_forms_record_it_once(week):
    app = week[2]
    project = _project(app, week[0].OFFICE[0])
    url = f"/projects/{project.id}/direct-cost-actuals"
    a, b = _clients(week, 2)
    codes = _fire([(a, url, _entry(uuid.uuid4().hex, "Invoice 2001")), (b, url, _entry(uuid.uuid4().hex, "Invoice 2001"))])
    assert sorted(codes) == [302, 409], codes                 # the second is told plainly, never a second row
    assert len(_rows(project)) == 1 and _total(project) == D("19.38")


def test_one_correction_pressed_twice_at_once_is_one_correction_and_never_a_409(week):
    app = week[2]
    project = _project(app, week[0].OFFICE[0])
    a, b = _clients(week, 2)
    a.post(f"/projects/{project.id}/direct-cost-actuals", data=_entry(uuid.uuid4().hex, "Invoice 3001", "100.00"))
    (first,) = _rows(project)
    url = f"/projects/{project.id}/direct-cost-actuals/{first.id}/supersede"
    token = uuid.uuid4().hex
    codes = _fire([(a, url, _entry(token, "300 credit", "70.00")), (b, url, _entry(token, "300 credit", "70.00"))])
    assert codes == [302, 302], codes
    rows = _rows(project)
    assert len(rows) == 2 and rows[1].supersedes_id == first.id and _total(project) == D("70.00")


def test_a_stale_different_correction_at_the_same_moment_is_a_clean_409_and_totals_hold(week):
    app = week[2]
    project = _project(app, week[0].OFFICE[0])
    a, b = _clients(week, 2)
    a.post(f"/projects/{project.id}/direct-cost-actuals", data=_entry(uuid.uuid4().hex, "Invoice 4001", "100.00"))
    (first,) = _rows(project)
    url = f"/projects/{project.id}/direct-cost-actuals/{first.id}/supersede"
    codes = _fire([(a, url, _entry(uuid.uuid4().hex, "credit A", "80.00")), (b, url, _entry(uuid.uuid4().hex, "credit B", "60.00"))])
    assert sorted(codes) == [302, 409], codes
    rows = _rows(project)
    assert len(rows) == 2 and _total(project) in (D("80.00"), D("60.00"))


def test_another_company_job_is_untouched_by_a_simultaneous_press(week):
    from app import db
    from app.models import Client, Project

    app = week[2]
    project = _project(app, week[0].OFFICE[0])
    a, b = _clients(week, 2)
    url = f"/projects/{project.id}/direct-cost-actuals"
    codes = _fire([(a, url, _entry(uuid.uuid4().hex, "Invoice 5001")), (b, url, _entry(uuid.uuid4().hex, "Invoice 5002"))])
    assert codes == [302, 302] and len(_rows(project)) == 2
    from app.models import ProjectDirectCostActual
    assert ProjectDirectCostActual.query.filter(ProjectDirectCostActual.project_id != project.id).count() == 0
