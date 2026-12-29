"""V2-006 C on the synthetic seed's contract job, by the screens' own forms: a change order with credits (a credit-only order, a mixed
order, an order that nets to nothing) is priced and approved, and what the invoice form offers and says is true; extra work reported
by the technician in Field reaches the office's change order, is priced with a charge and a credit, approved and invoiced once."""
from __future__ import annotations

from tests.service_forms import co_rev as _co_rev
import sys
import uuid
from decimal import Decimal as D
from pathlib import Path

from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402


def _order(o, pid, title, tax="13"):
    from app.project_controls.models import ChangeOrder

    _go(o, "post", f"/project-controls/change-orders/new?project_id={pid}&next=hub", follow_redirects=True, data={
        "next": "hub", "title": title, "project_id": str(pid), "status": "Draft", "requested_by": "Dr. Synthetic",
        "requested_date": "2026-12-27", "markup_percent": "0", "tax_percent": tax, "description": "d", "reason": "r", "notes": ""})
    return ChangeOrder.query.filter_by(project_id=pid, title=title).one()


def _line(o, co_id, description, kind, price, qty="1"):
    _go(o, "post", f"/project-controls/change-orders/{co_id}/items/new", follow_redirects=True, data={**_co_rev(co_id),
        "description": description, "quantity": qty, "unit": "ls", "unit_price": price, "entry_type": kind, "cost_kind": ""})


def _approve(o, co_id):
    _go(o, "post", f"/project-controls/change-orders/{co_id}/status", data={**_co_rev(co_id), "status": "Approved"}, follow_redirects=True)


def _figures(co_id):
    from app import db
    from app.project_controls.models import ChangeOrder

    db.session.expire_all()
    co = db.session.get(ChangeOrder, co_id)
    return co.subtotal, co.tax, co.total, co.status


def _invoice_post(o, pid, out, co_id):
    return _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
        "proposal_id": str(out["gc_proposal_id"]), "kind": "CHANGE_ORDER", "percent": "", "amount": "", "change_order_id": str(co_id), "description": "",
        **__import__("tests.service_forms", fromlist=["x"]).with_co_state(f"/accounting/projects/{pid}/invoices/new", {"change_order_id": str(co_id)})})


def _offered(o, pid, co_id):
    f = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
    return bool(f.xpath(f"//select[@name='change_order_id']/option[@value='{co_id}']")), f


def test_credit_orders_are_priced_signed_and_never_offered_or_invoiced_as_a_bill(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice

    out = seed.build(str(tmp_path / "c58a.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        # a credit-only order is signed negative, HST follows it, and it can be approved
        credit = _order(o, pid, "Credit only")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        assert _figures(credit.id)[:3] == (D("-500.00"), D("-65.00"), D("-565.00"))
        _approve(o, credit.id)
        assert _figures(credit.id)[3] == "Approved"
        # it is not offered as something to bill; the form says so in plain words and links the order
        offered, form = _offered(o, pid, credit.id)
        assert not offered
        note = form.xpath("//*[@data-credit-change-orders]")
        assert note and "credit of $500.00 before HST" in note[0].text_content()
        assert note[0].xpath(f".//a[@href='/project-controls/change-orders/{credit.id}']")
        # a posted attempt is refused with the same plain words and makes nothing
        refused = _invoice_post(o, pid, out, credit.id)
        text = lxml_html.fromstring(refused.data).text_content()
        assert "is a credit of $500.00 before HST, so there is nothing to invoice on it. Nothing was made." in text
        db.session.expire_all()
        assert CustomerInvoice.query.filter_by(project_id=pid, change_order_id=credit.id).count() == 0
        # a mixed order (charge 900, credit 300) bills what it nets to, with HST on the net
        mixed = _order(o, pid, "Mixed")
        _line(o, mixed.id, "Add a door", "charge", "900")
        _line(o, mixed.id, "Credit the tile", "credit", "300")
        assert _figures(mixed.id)[:3] == (D("600.00"), D("78.00"), D("678.00"))
        _approve(o, mixed.id)
        assert _offered(o, pid, mixed.id)[0]
        _invoice_post(o, pid, out, mixed.id)
        inv = CustomerInvoice.query.filter_by(project_id=pid, change_order_id=mixed.id).one()
        assert (inv.subtotal, inv.tax_amount, inv.total, inv.kind) == (D("600.00"), D("78.00"), D("678.00"), "CHANGE_ORDER")
        # an order whose charge and credit cancel is worth nothing: not offered, refused, nothing made
        zero = _order(o, pid, "Nets to nothing")
        _line(o, zero.id, "Add", "charge", "400")
        _line(o, zero.id, "Credit", "credit", "400")
        assert _figures(zero.id)[:3] == (D("0.00"), D("0.00"), D("0.00"))
        _approve(o, zero.id)
        assert not _offered(o, pid, zero.id)[0]
        text = lxml_html.fromstring(_invoice_post(o, pid, out, zero.id).data).text_content()
        assert "is worth nothing before HST, so there is nothing to invoice on it. Nothing was made." in text
        assert CustomerInvoice.query.filter_by(project_id=pid, change_order_id=zero.id).count() == 0
        # editing a billed order's lines does not re-open it for a second bill
        _invoice_post(o, pid, out, mixed.id)
        assert CustomerInvoice.query.filter_by(project_id=pid, change_order_id=mixed.id).count() == 1
        # the technician cannot price or approve anything
        t, _ = _signed_in(app, *seed.TECH)
        for url in (f"/project-controls/change-orders/{credit.id}/status", f"/project-controls/change-orders/{credit.id}/items/new"):
            assert _go(t, "post", url, data={**_co_rev(credit.id), "status": "Cancelled", "description": "x", "quantity": "1", "unit": "ea", "unit_price": "1", "entry_type": "charge"}).status_code in (302, 403)
        assert _figures(credit.id)[:3] == (D("-500.00"), D("-65.00"), D("-565.00"))
    finally:
        db.session.remove()
        ctx.pop()


def test_extra_work_from_the_technician_reaches_the_office_change_order_and_is_billed_once(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.work_structure import ProjectWorkElement
    from app.models.field_operations import ExtraWorkReport
    from app.services.local_time import local_today
    from app.services.schedule import assign_user, create_schedule_item

    out = seed.build(str(tmp_path / "c58b.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        from app.models.user import User

        pid = out["gc_project_id"]
        org = db.session.get(__import__("app.models.project", fromlist=["Project"]).Project, pid).organization_id
        tech = User.query.filter_by(email=seed.TECH[0]).one()
        element = ProjectWorkElement(organization_id=org, project_id=pid, display_name="Finish carpentry", sort_order=1, status="ACTIVE")
        db.session.add(element)
        db.session.flush()
        item = create_schedule_item(project_id=pid, project_work_element_id=element.id, scheduled_start=local_today(),
                                    scheduled_end=local_today(), organization_id=org)
        assign_user(item.id, worker_user_id=tech.id, organization_id=org)
        # --- the technician (Field only): confirm the job, then report the extra work
        t, _ = _signed_in(app, *seed.TECH)
        _go(t, "post", f"/field/projects/{pid}", follow_redirects=True, data={"next": "extra_work"})
        page = _go(t, "get", f"/field/projects/{pid}/extra-work")
        assert page.status_code == 200
        form = {"description": "Customer asked for a second set of stairs", "requested_by": "Dr. Synthetic",
                "work_date": local_today().isoformat(), "client_uuid": str(uuid.uuid4())}
        first = _go(t, "post", f"/field/projects/{pid}/extra-work", data=form, follow_redirects=True)
        assert b"Extra work recorded" in first.data
        # a repeat of the same press (same client id) does not make a second report
        _go(t, "post", f"/field/projects/{pid}/extra-work", data=form, follow_redirects=True)
        db.session.expire_all()
        assert ExtraWorkReport.query.filter_by(project_id=pid).count() == 1
        report = ExtraWorkReport.query.filter_by(project_id=pid).one()
        # the technician cannot open the pricing form
        assert _go(t, "get", f"/project-controls/change-orders/new?extra_work_activity_id={report.activity_id}").status_code in (302, 403)
        # --- the office prepares the order from the report's own link, prices a charge and a credit, approves, invoices once
        o, _ = _signed_in(app, *seed.OFFICE)
        review = lxml_html.fromstring(_go(o, "get", f"/operations/extra-work/{report.id}").data)
        link = review.xpath("//a[@data-prepare-change-order]/@href")
        assert link and f"extra_work_activity_id={report.activity_id}" in link[0]
        assert _go(o, "get", link[0]).status_code == 200
        _go(o, "post", link[0].replace("&next=hub", ""), follow_redirects=True, data={
            "project_id": str(pid), "title": "Second stairs", "description": "Extra stairs", "requested_by": "Dr. Synthetic",
            "requested_date": local_today().isoformat(), "markup_percent": "0", "tax_percent": "13", "status": "Draft"})
        from app.project_controls.models import ChangeOrder

        co = ChangeOrder.query.filter_by(project_id=pid, title="Second stairs").one()
        db.session.expire_all()
        assert db.session.get(ExtraWorkReport, report.id).activity.change_order_id == co.id
        _line(o, co.id, "Stairs, labour and lumber", "charge", "1500")
        _line(o, co.id, "Credit: railing not needed", "credit", "250")
        assert _figures(co.id)[:3] == (D("1250.00"), D("162.50"), D("1412.50"))
        # approving extra work asks for the internal direct cost first (by design): without it the order stays a draft
        _go(o, "post", f"/project-controls/change-orders/{co.id}/status", data={**_co_rev(co.id), "status": "Approved"}, follow_redirects=True)
        assert _figures(co.id)[3] == "Draft"
        assert not _offered(o, pid, co.id)[0]
        _go(o, "post", f"/project-controls/change-orders/{co.id}/status", data={**_co_rev(co.id), "status": "Approved", "approved_internal_direct_cost": "900.00"},
            follow_redirects=True)
        assert _figures(co.id)[3] == "Approved"
        assert _offered(o, pid, co.id)[0]
        _invoice_post(o, pid, out, co.id)
        _invoice_post(o, pid, out, co.id)
        inv = CustomerInvoice.query.filter_by(project_id=pid, change_order_id=co.id).one()
        assert (inv.subtotal, inv.tax_amount, inv.total) == (D("1250.00"), D("162.50"), D("1412.50"))
    finally:
        db.session.remove()
        ctx.pop()
