"""Change order billing across two tabs, stale pages and project close/reopen (synthetic only)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Project
from app.models.accounting import CustomerInvoice, INVOICE_VOID
from app.project_controls.services import ChangeOrderServiceError, update_change_order
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import ORG, OFFICE, app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _tab(app, email=OFFICE[0], password=OFFICE[1]):
    c = app.test_client()
    login_office_user(c, email, password)
    return c


def _live(co_id):
    return CustomerInvoice.query.filter(CustomerInvoice.change_order_id == co_id, CustomerInvoice.status != INVOICE_VOID).all()


def _bill(c, job):
    return c.post(f"/accounting/projects/{job['project'].id}/invoices/new", data=__import__("tests.service_forms", fromlist=["x"]).with_co_state(f"/accounting/projects/{job['project'].id}/invoices/new", {"change_order_id": str(job["co"].id)}), follow_redirects=True)


def test_a_change_order_is_billed_once_across_two_tabs_then_a_stale_tab_is_told_plainly(app, people, job):
    co_id = job["co"].id
    a, b = _tab(app), _tab(app)
    ra = _bill(a, job)
    assert b"made:" in ra.data and len(_live(co_id)) == 1
    rb = _bill(b, job)  # second tab, same person, moments later: handed back, not billed again
    assert b"Nothing was billed twice" in rb.data and len(_live(co_id)) == 1
    for inv in _live(co_id):
        inv.created_at = datetime.utcnow() - timedelta(minutes=5)
    db.session.commit()
    rc = _bill(b, job)  # a stale page minutes later
    assert b"already invoiced" in rc.data and len(_live(co_id)) == 1


def test_a_stale_edit_of_a_billed_change_order_changes_nothing_and_a_void_frees_it_for_exactly_one_new_invoice(app, people, job):
    co = job["co"]
    a = _tab(app)
    _bill(a, job)
    before = (co.title, str(co.total_amount) if hasattr(co, "total_amount") else None)
    with pytest.raises(ChangeOrderServiceError) as exc:
        update_change_order(co, title="Edited from a stale tab")
    assert "invoiced" in str(exc.value) and "Nothing was recorded" in str(exc.value)
    db.session.expire_all()
    assert (co.title, str(co.total_amount) if hasattr(co, "total_amount") else None) == before
    (inv,) = _live(co.id)
    a.post(f"/accounting/invoices/{inv.id}/void", data={"reason": "raised in error"}, follow_redirects=True)
    assert _live(co.id) == []
    _bill(a, job)
    _bill(_tab(app), job)
    assert len(_live(co.id)) == 1
    assert CustomerInvoice.query.filter_by(change_order_id=co.id, status=INVOICE_VOID).count() == 1


def test_billing_after_close_reopen_and_retry_makes_one_invoice_and_keeps_the_close_history(app, people, job):
    from app.models.project import ProjectOperatingStateEvent

    pid, co_id = job["project"].id, job["co"].id
    a, b = _tab(app), _tab(app)
    a.post(f"/projects/{pid}/close", data={"confirm_open_punch": "on", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    _bill(a, job)  # billing a closed job is still office work: it must not duplicate whatever happens
    b.post(f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), )
    b.post(f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), )
    _bill(b, job)
    a.post(f"/projects/{pid}/close", data={"confirm_open_punch": "on", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    a.post(f"/projects/{pid}/close", data={"confirm_open_punch": "on", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
    assert len(_live(co_id)) == 1
    states = [e.event for e in ProjectOperatingStateEvent.query.filter_by(project_id=pid).order_by(ProjectOperatingStateEvent.id)]
    assert states == ["CLOSE", "REOPEN", "CLOSE"]


def test_service_payment_reversed_and_corrected_in_one_tab_is_not_undone_or_doubled_by_a_stale_second_tab(app, people, job):
    from decimal import Decimal as D

    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from tests.service_forms import submit
    from tests.test_v2_payment_reversal_reentry import _client, _paid, _service_invoice

    order_id, inv_id, total = _service_invoice(people["ben"])
    a, b = _client(app), _client(app)
    submit(a, f"/service/{order_id}/payments", follow_redirects=True, data={"amount": "100", "method": "CHEQUE", "submission_token": "x-1"})
    (first,) = ServiceJobPayment.query.filter_by(invoice_id=inv_id).all()
    first_id = first.id
    # tab A: reverse the wrong payment, enter the corrected one
    submit(a, f"/service/{order_id}/payments/{first_id}/reverse", data={"reason": "Wrong method"}, follow_redirects=True)
    submit(a, f"/service/{order_id}/payments", follow_redirects=True, data={"amount": "100", "method": "E_TRANSFER", "submission_token": "x-2"})
    assert _paid(ServiceJobInvoice, inv_id) == D("100.00")
    # tab B was open before the correction: reversing the old row again, and entering the old payment again, change nothing
    r = b.post(f"/service/{order_id}/payments/{first_id}/reverse", data={"reason": "from the old page"}, follow_redirects=True)
    assert b"nothing was recorded" in r.data.lower() and _paid(ServiceJobInvoice, inv_id) == D("100.00")
    r = submit(b, f"/service/{order_id}/payments", follow_redirects=True, data={"amount": "100", "method": "E_TRANSFER", "submission_token": "x-3"})
    assert b"just recorded" in r.data and _paid(ServiceJobInvoice, inv_id) == D("100.00")
    rows = ServiceJobPayment.query.filter_by(invoice_id=inv_id).order_by(ServiceJobPayment.id).all()
    assert [p.status for p in rows] == ["REVERSED", "RECEIVED"] and rows[0].reversed_reason == "Wrong method"
