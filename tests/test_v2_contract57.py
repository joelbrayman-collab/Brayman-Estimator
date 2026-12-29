"""V2-006 C on the synthetic seed's contract job, by the Office screens' own forms: a change order is made, priced, approved, invoiced
(kind and tax from the order), sent and paid; a punch item is added, closing is refused until it is dealt with; the job is closed
and reopened; the money and the order are the same at every step. Positive controls throughout; the technician is refused."""
from __future__ import annotations

from tests.service_forms import co_rev as _co_rev
import sys
from decimal import Decimal as D
from pathlib import Path

import pytest
from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_change_order_review_workflow import app, client  # noqa: F401,E402
from tests.test_v2_fieldseed53 import _clear, _go, _signed_in  # noqa: E402


def test_change_order_to_invoice_payment_closeout_and_reopen_on_the_seed_job(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.project import Project
    from app.project_controls.models import ChangeOrder

    out = seed.build(str(tmp_path / "c57.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        # --- the order, from the form the project page links to
        page = _go(o, "get", f"/project-controls/change-orders/new?project_id={pid}&next=hub")
        assert page.status_code == 200
        r = _go(o, "post", f"/project-controls/change-orders/new?project_id={pid}&next=hub", data={
            "next": "hub", "title": "Extra trim", "project_id": str(pid), "status": "Draft", "requested_by": "Dr. Synthetic",
            "requested_date": "2026-12-27", "markup_percent": "0", "tax_percent": "13", "description": "Trim", "reason": "Customer asked", "notes": ""})
        assert r.status_code == 302
        co = ChangeOrder.query.filter_by(project_id=pid).one()
        # a draft with no price is not billable: it is not offered on the invoice form
        invoice_form = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
        assert not invoice_form.xpath(f"//select[@name='change_order_id']/option[@value='{co.id}']")
        _go(o, "post", f"/project-controls/change-orders/{co.id}/items/new", follow_redirects=True,
            data={**_co_rev(co.id), "description": "Trim", "quantity": "1", "unit": "ls", "unit_price": "1200", "entry_type": "ADD", "cost_kind": ""})
        _go(o, "post", f"/project-controls/change-orders/{co.id}/status", data={**_co_rev(co.id), "status": "Approved"}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(ChangeOrder, co.id).status == "Approved"
        # the project page lists it, with a link to it
        hub = lxml_html.fromstring(_go(o, "get", f"/projects/{pid}").data)
        assert hub.xpath(f"//a[@href='/project-controls/change-orders/{co.id}']")
        # --- invoiced from the approved order, once, even when the press is repeated
        invoice_form = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
        assert invoice_form.xpath(f"//select[@name='change_order_id']/option[@value='{co.id}']")
        form = {"proposal_id": str(out["gc_proposal_id"]), "kind": "CHANGE_ORDER", "percent": "", "amount": "", "change_order_id": str(co.id), "description": "",
                **__import__("tests.service_forms", fromlist=["x"]).with_co_state(f"/accounting/projects/{pid}/invoices/new", {"change_order_id": str(co.id)})}
        _go(o, "post", f"/accounting/projects/{pid}/invoices/new", data=form, follow_redirects=True)
        inv = CustomerInvoice.query.filter_by(project_id=pid, change_order_id=co.id).one()
        assert (inv.subtotal, inv.tax_amount, inv.total) == (D("1200.00"), D("156.00"), D("1356.00")) and inv.status == "DRAFT"
        _go(o, "post", f"/accounting/projects/{pid}/invoices/new", data=form, follow_redirects=True)
        assert CustomerInvoice.query.filter_by(project_id=pid, change_order_id=co.id).count() == 1
        # --- sent and paid
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        page = lxml_html.fromstring(_go(o, "get", f"/accounting/invoices/{inv.id}").data)
        hidden = {i.get("name"): i.get("value") for i in page.xpath("//form[@data-record-payment]//input[@type='hidden']") if i.get("name") != "csrf_token"}
        _go(o, "post", f"/accounting/invoices/{inv.id}/payments", follow_redirects=True,
            data={**hidden, "amount": "1356.00", "method": "E_TRANSFER", "reference": "co-1"})
        db.session.expire_all()
        paid = db.session.get(CustomerInvoice, inv.id)
        assert (paid.status, paid.amount_paid, paid.balance_due) == ("PAID", D("1356.00"), D("0.00"))
        money = lambda: sorted((i.number, i.total, i.amount_paid, i.status) for i in CustomerInvoice.query.filter_by(project_id=pid).all())
        before = money()
        # --- an open punch item stops the close until it is confirmed; then close, repeat, reopen
        _go(o, "post", f"/projects/{pid}/punch-list", follow_redirects=True, data={
            "description": "Touch up trim paint", "work_source_type": "CHANGE_ORDER", "source_project_work_id": "", "source_change_order_id": str(co.id),
            "after_item_id": "0"})
        from app.models.punch_list import ProjectPunchListItem
        assert ProjectPunchListItem.query.filter_by(project_id=pid).count() == 1
        refused = _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
        db.session.expire_all()
        assert refused.status_code == 400 and db.session.get(Project, pid).operating_state == "ACTIVE"
        _go(o, "post", f"/projects/{pid}/close", data={"confirm_open_punch": "1", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED"
        again = _go(o, "post", f"/projects/{pid}/close", data={"confirm_open_punch": "1", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        assert b"already closed" in again.data.lower() or b"closed" in again.data.lower()
        assert money() == before and db.session.get(ChangeOrder, co.id).status == "Approved"
        _go(o, "post", f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "ACTIVE" and money() == before
        # --- positive control: the technician is turned back from every one of these
        t, _ = _signed_in(app, *seed.TECH)
        for method, url, data in (("post", f"/project-controls/change-orders/{co.id}/status", {"status": "Cancelled"}),
                                  ("post", f"/accounting/invoices/{inv.id}/payments", {"amount": "1", "method": "CASH"}),
                                  ("post", f"/projects/{pid}/close", {"confirm_open_punch": "1", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}),
                                  ("get", f"/project-controls/change-orders/{co.id}", None)):
            r = _go(t, method, url, **({"data": data} if data is not None else {}))
            assert r.status_code in (302, 403), url
        db.session.expire_all()
        assert db.session.get(ChangeOrder, co.id).status == "Approved" and money() == before
    finally:
        db.session.remove()
        ctx.pop()
