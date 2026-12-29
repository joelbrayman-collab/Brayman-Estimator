"""V2-006 C/F on the synthetic seed's contract job: an approved credit change order lowers what is left to invoice on the accepted
proposal, so the final invoice, percent steps, the payment schedule and the money on the project page agree with what the customer
was promised; payments, closeout and reopen leave the money as it was; the profit view (monitor revenue) takes the credit off too."""
from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import sys
from decimal import Decimal as D
from pathlib import Path

from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_monitor_v1_fg023 import app, project  # noqa: F401,E402
from tests.test_v2_credit58 import _approve, _invoice_post, _line, _order  # noqa: E402
from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402


def _bill(o, pid, out, **kw):
    return _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
        "proposal_id": str(out["gc_proposal_id"]), "kind": "FINAL", "percent": "", "amount": "", "change_order_id": "", "description": "", **kw})


def _text(r):
    return lxml_html.fromstring(r.data).text_content()


def test_a_credit_comes_off_the_final_invoice_the_balance_and_survives_payment_closeout_and_reopen(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.project import Project

    out = seed.build(str(tmp_path / "n59a.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        # a 30 % deposit is invoiced before the credit exists: 3,529.41 + 458.82 HST
        _bill(o, pid, out, kind="DEPOSIT", percent="30")
        dep = CustomerInvoice.query.filter_by(project_id=pid, kind="DEPOSIT").one()
        assert (dep.subtotal, dep.tax_amount) == (D("3529.41"), D("458.82"))
        # the customer is then promised 500.00 off (plus its HST), and it is approved
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        # the final invoice is what is left AFTER the credit, tax included, and says so
        _bill(o, pid, out)
        fin = CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").one()
        assert (fin.subtotal, fin.tax_amount, fin.total) == (D("7735.30"), D("1005.59"), D("8740.89"))
        assert "less approved credit" in fin.description and "$500.00 before HST" in fin.description
        everything = [i for i in CustomerInvoice.query.filter_by(project_id=pid).all()]
        assert sum(i.subtotal for i in everything) == D("11264.71")  # the contract 11,764.71 less the 500.00 credit
        assert sum(i.tax_amount for i in everything) == D("1464.41")  # its 1,529.41 HST less the credit's 65.00
        # the same press twice is one invoice, and a later press says plainly nothing is left
        _bill(o, pid, out)
        assert CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").count() == 1
        # nothing more can be billed on the proposal
        db.session.expire_all()
        refused = _text(_bill(o, pid, out, kind="PROGRESS", amount="1.00"))
        assert "more than is left to invoice on this proposal ($0.00 before HST)" in refused
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 2
        # the credit order is never made into an invoice of its own
        assert CustomerInvoice.query.filter_by(project_id=pid, change_order_id=credit.id).count() == 0
        # both invoices are sent and paid in full from their served forms
        for inv in everything:
            _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
            page = lxml_html.fromstring(_go(o, "get", f"/accounting/invoices/{inv.id}").data)
            hidden = {i.get("name"): i.get("value") for i in page.xpath("//form[@data-record-payment]//input[@type='hidden']") if i.get("name") != "csrf_token"}
            _go(o, "post", f"/accounting/invoices/{inv.id}/payments", follow_redirects=True,
                data={**hidden, "amount": f"{inv.total:.2f}", "method": "E_TRANSFER", "reference": f"n59-{inv.id}"})
        db.session.expire_all()
        money = lambda: sorted((i.number, i.subtotal, i.tax_amount, i.total, i.amount_paid, i.status) for i in CustomerInvoice.query.filter_by(project_id=pid).all())
        before = money()
        assert all(row[5] == "PAID" for row in before) and sum(r[4] for r in before) == D("12729.12")
        # closeout and reopen leave every figure as it was
        _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED" and money() == before
        _go(o, "post", f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "ACTIVE" and money() == before
    finally:
        db.session.remove()
        ctx.pop()


def test_percent_steps_and_the_payment_schedule_work_from_the_contract_after_the_credit(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice

    out = seed.build(str(tmp_path / "n59b.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        credit = _order(o, pid, "Credit tile")
        _line(o, credit.id, "Drop the tile", "credit", "500")
        _approve(o, credit.id)
        # the schedule page shows the contract after the credit, and the form says the credit is applied
        page = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/schedule/{out['gc_proposal_id']}").data)
        assert page.xpath("//*[@data-contract]")[0].text_content().strip() == "$11,264.71"
        new_form = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
        assert "takes its amount off what is left to invoice" in new_form.xpath("//*[@data-credit-change-orders]")[0].text_content()
        # 30 % is of 11,264.71, with HST at the proposal's rate
        _bill(o, pid, out, kind="DEPOSIT", percent="30")
        dep = CustomerInvoice.query.filter_by(project_id=pid, kind="DEPOSIT").one()
        assert (dep.subtotal, dep.tax_amount) == (D("3379.41"), D("439.32"))
        # more than is left is refused with the amount left after the credit, and makes nothing
        text = _text(_bill(o, pid, out, kind="PROGRESS", amount="9000"))
        assert "more than is left to invoice on this proposal ($7,885.30 before HST)" in text
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 1
        # exactly what is left goes through, and with the final's HST the invoices add up to the contract less the credit's HST
        _bill(o, pid, out, kind="PROGRESS", amount="7885.30")
        inv = CustomerInvoice.query.filter_by(project_id=pid, kind="PROGRESS").one()
        assert inv.subtotal == D("7885.30") and dep.subtotal + inv.subtotal == D("11264.71")
        assert dep.tax_amount + inv.tax_amount == D("1464.41")
    finally:
        db.session.remove()
        ctx.pop()


def test_the_profit_view_takes_an_approved_credit_off_revenue_and_leaves_cost_alone(app, project):
    """Monitor revenue (the job's profit view): original selling price plus every approved order, a credit negative; no cost is invented."""
    from app import db
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status
    from app.services.monitor import assemble_monitor_v1
    from tests.test_monitor_v1_fg023 import _accept, _add_snapshot, _enter_actual, _estimate_with_line

    estimate, version = _estimate_with_line(project, number="EST-NET59-0001")
    _add_snapshot(version, direct_cost="1000.00", selling="2000.00")
    _accept(estimate, version, title="Net baseline")
    credit = create_change_order(project=project, title="Credit order", markup_percent=0, tax_percent=13, status="Draft")
    add_change_order_item(credit, description="Drop", quantity=1, unit="ea", unit_price=-300)
    update_change_order_status(credit, "Approved")
    extra = create_change_order(project=project, title="Charge order", markup_percent=10, tax_percent=13, status="Draft")
    add_change_order_item(extra, description="Add", quantity=1, unit="ea", unit_price=100)
    update_change_order_status(extra, "Approved")
    db.session.refresh(credit)
    db.session.refresh(extra)
    assert credit.subtotal == D("-300.00")
    view = assemble_monitor_v1(project, project.organization_id)
    assert view["approved_co_revenue_delta"] == D("-190.00")  # -300.00 + (100.00 + 10.00 markup)
    assert view["current_authorized_pre_tax_revenue"] == D("1810.00")
    assert view["current_authorized_estimated_cost"] == D("1000.00")  # no cost is stored for a credit
    _enter_actual(project, cost_class="subcontract", amount="905.00")
    after = assemble_monitor_v1(project, project.organization_id)
    assert after["actual_direct_cost_to_date"] == D("905.00")
    assert after["actual_to_date_gm"] == D("0.5")  # 1 - 905 / 1,810: the margin is measured on the revenue after the credit


from tests.test_v2_field_week_from_seed import (  # noqa: E402
    PHONE, _approve_waiting_entries, _ok, _start_on_phone, _tech_id, _today_at, week,  # noqa: F401
)
from tests.service_forms import submit  # noqa: E402


def test_service_call_and_quick_quote_retries_after_an_interruption_make_nothing_twice(week):
    """Every press the Office or the phone can repeat after a stall (the same form sent again) is a plain refusal or the same result:
    one acceptance, one call, one time entry, one approval, one invoice, one void, one payment, one closeout."""
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.quick_quote import QuickQuote
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    from app.models.service_work_order import ServiceWorkOrder

    qid = QuickQuote.query.filter_by(number=out["quote"]).one().id
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    answer = {"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"}
    first = public.post(f"/service-quote/{cred}/answer", headers=PHONE, data=answer, follow_redirects=True)
    second = public.post(f"/service-quote/{cred}/answer", headers=PHONE, data=answer, follow_redirects=True)
    # the repeat tap shows the customer what was recorded, not a failure
    seen = lxml_html.fromstring(second.data).text_content()
    assert first.status_code == 200 and "has already been answered" in seen and "Accepted by Dr. Synthetic" in seen
    db.session.expire_all()
    assert QuickQuote.query.get(qid).status == "ACCEPTED"
    # an office "accept" from a stale page after the customer already did is refused in plain words and changes nothing
    stale = office.post(f"/service/quotes/{qid}/accept", data={"basis": "0" * 64, "accepted_by": "Someone", "how": "PHONE"}, follow_redirects=True)
    assert b"nothing was recorded" in stale.data.lower() or b"already" in stale.data.lower()
    data = {"assign_to": str(_tech_id(app, seed)), "start": _today_at("09:00"), "confirm_conflict": "1"}
    _ok(office.post(f"/service/quotes/{qid}/convert", data=data))
    _ok(office.post(f"/service/quotes/{qid}/convert", data=data))
    db.session.expire_all()
    call = ServiceWorkOrder.query.filter_by(summary="Replace two outlets").one()
    assert ServiceWorkOrder.query.filter_by(summary="Replace two outlets").count() == 1
    _ok(_start_on_phone(tech, call.id))
    # the phone sends the same hours and the same Work done twice (a dropped signal, then a retry)
    hours = {"hours": "2", "note": "Outlets", "submission_token": "n59-1"}
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data=hours))
    _ok(tech.post(f"/field/service/{call.id}/entry/time", headers=PHONE, data=hours))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    _ok(tech.post(f"/field/service/{call.id}/done", headers=PHONE))
    from app.models.service_job import ServiceJobEntry

    db.session.expire_all()
    assert ServiceJobEntry.query.filter_by(work_order_id=call.id, kind="TIME").count() == 1
    _approve_waiting_entries(office, call.id)
    _ok(office.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(call.id)}))
    _ok(office.post(f"/service/{call.id}/customer-approval", data={"approved_by": "Dr. Synthetic", **_state(call.id)}))
    form = {"tax_percent": "13", "billed_to_email": "customer@synthetic.test"}
    _ok(office.post(f"/service/{call.id}/invoice", data={**form, **_state(call.id)}))
    _ok(office.post(f"/service/{call.id}/invoice", data={**form, **_state(call.id)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=call.id).one()
    assert inv.total == D("508.50")
    # void from the served form, pressed twice: one void, and the invoice is made again once
    page = lxml_html.fromstring(office.get(f"/service/{call.id}").data)
    vf = page.xpath("//form[contains(@action,'/invoice/void')]")[0]
    vdata = {el.get("name"): el.get("value") or "" for el in vf.xpath(".//input[@name]") if el.get("name") != "csrf_token"}
    vdata["reason"] = "Wrong email"
    _ok(office.post(f"/service/{call.id}/invoice/void", data=vdata))
    again = office.post(f"/service/{call.id}/invoice/void", data=vdata, follow_redirects=True)
    assert again.status_code == 200
    db.session.expire_all()
    assert ServiceJobInvoice.query.filter_by(work_order_id=call.id, status="VOID").count() == 1
    _ok(submit(office, f"/service/{call.id}/invoice", data=form))
    db.session.expire_all()
    live = [i for i in ServiceJobInvoice.query.filter_by(work_order_id=call.id).all() if i.status != "VOID"]
    assert len(live) == 1 and live[0].total == D("508.50")
    # the payment retried with its own token counts once; the closeout pressed twice closes once
    for _ in range(2):
        _ok(submit(office, f"/service/{call.id}/payments", data={"amount": "508.50", "method": "E_TRANSFER", "submission_token": "n59-p"}))
    db.session.expire_all()
    assert ServiceJobPayment.query.filter_by(invoice_id=live[0].id, status="RECEIVED").count() == 1
    assert b"closed out" in office.post(f"/service/{call.id}/closeout", data=_state(call.id), follow_redirects=True).data.lower()
    again = office.post(f"/service/{call.id}/closeout", data=_state(call.id), follow_redirects=True)
    assert again.status_code == 200
    db.session.expire_all()
    assert ServiceJobPayment.query.filter_by(invoice_id=live[0].id, status="RECEIVED").count() == 1
