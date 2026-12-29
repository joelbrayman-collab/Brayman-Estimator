"""A make-an-invoice form opened before an invoice was made and voided must not create another. Synthetic only."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from lxml import html

from app import db
from app.models.accounting import CustomerInvoice, INVOICE_VOID
from tests.test_accounting_quickbooks import ORG, OFFICE, app, job, people  # noqa: F401
from tests.test_v2_co85 import _tab

pytestmark = pytest.mark.no_office_auth


def _open(c, job, marker):
    """Serve the make-an-invoice page and hold the form exactly as the browser would post it."""
    page = c.get(f"/accounting/projects/{job['project'].id}/invoices/new")
    form = html.fromstring(page.data).xpath(f"//form[@{marker}]")[0]
    return {el.get("name"): (el.get("value") or "") for el in form.xpath(".//input[@type='hidden']") if el.get("name") != "csrf_token"}


def _post(c, job, held, **extra):
    return c.post(f"/accounting/projects/{job['project'].id}/invoices/new", data={**held, **extra}, follow_redirects=True)


def _live(job, **kw):
    return CustomerInvoice.query.filter(CustomerInvoice.project_id == job["project"].id, CustomerInvoice.status != INVOICE_VOID).filter_by(**kw).all()


def _void(c, inv_id):
    c.post(f"/accounting/invoices/{inv_id}/void", data={"reason": "created in error"}, follow_redirects=True)


def _age(job):
    for i in CustomerInvoice.query.filter_by(project_id=job["project"].id).all():
        i.created_at = datetime.utcnow() - timedelta(minutes=5)
    db.session.commit()


def test_change_order_form_opened_before_a_void_cannot_make_another_but_a_fresh_page_can(app, people, job):
    co = str(job["co"].id)
    a, b = _tab(app), _tab(app)
    held_a = _open(a, job, "data-invoice-from-change-order")
    held_b = _open(b, job, "data-invoice-from-change-order")
    _post(a, job, held_a, change_order_id=co)
    (inv,) = _live(job, change_order_id=job["co"].id)
    _void(a, inv.id)
    assert _live(job, change_order_id=job["co"].id) == []
    r = _post(b, job, held_b, change_order_id=co)  # the old second tab
    assert b"out of date" in r.data and b"nothing was made" in r.data and _live(job, change_order_id=job["co"].id) == []
    fresh = _open(b, job, "data-invoice-from-change-order")  # reloaded: a deliberate reissue
    _post(b, job, fresh, change_order_id=co)
    assert len(_live(job, change_order_id=job["co"].id)) == 1
    assert CustomerInvoice.query.filter_by(change_order_id=job["co"].id, status=INVOICE_VOID).count() == 1


def test_change_order_replay_is_kept_for_an_immediate_second_tab_and_refused_later(app, people, job):
    co = str(job["co"].id)
    a, b = _tab(app), _tab(app)
    held_a = _open(a, job, "data-invoice-from-change-order")
    held_b = _open(b, job, "data-invoice-from-change-order")
    _post(a, job, held_a, change_order_id=co)
    r = _post(b, job, held_b, change_order_id=co)
    assert b"Nothing was billed twice" in r.data and len(_live(job, change_order_id=job["co"].id)) == 1
    _age(job)
    r = _post(b, job, held_b, change_order_id=co)
    assert b"already invoiced" in r.data and len(_live(job, change_order_id=job["co"].id)) == 1


@pytest.mark.parametrize("kind,extra", [("DEPOSIT", {"percent": "30"}), ("FINAL", {})])
def test_proposal_invoice_kinds_follow_the_same_rule(app, people, job, kind, extra):
    pid = str(job["proposal"].id)
    data = {"proposal_id": pid, "kind": kind, **extra}
    a, b = _tab(app), _tab(app)
    held_a = _open(a, job, "data-invoice-from-proposal")
    held_b = _open(b, job, "data-invoice-from-proposal")
    _post(a, job, held_a, **data)
    (inv,) = _live(job, kind=kind)
    # an identical press moments later from the second tab is the same invoice
    r = _post(b, job, held_b, **data)
    assert b"Nothing was billed twice" in r.data and len(_live(job, kind=kind)) == 1
    _void(a, inv.id)
    r = _post(b, job, held_b, **data)  # the old tab after the void
    assert b"out of date" in r.data and _live(job, kind=kind) == []
    fresh = _open(b, job, "data-invoice-from-proposal")
    _post(b, job, fresh, **data)
    assert len(_live(job, kind=kind)) == 1
    assert CustomerInvoice.query.filter_by(project_id=job["project"].id, kind=kind, status=INVOICE_VOID).count() == 1


def test_a_post_with_no_basis_from_older_callers_still_works(app, people, job):
    from app.services import accounting as svc

    inv = svc.create_invoice(ORG, job["project"], user=people["ben"], change_order_id=job["co"].id)
    assert inv.id and svc.invoice_form_basis(ORG, job["project"].id).startswith(f"{inv.id}-")
