"""V2-006 trades64: a second company runs four trades (plumbing, electrical, HVAC, carpentry) through the real screens to payment
and profit in ONE company: retries land once, another company and a field-only phone are refused, a payment taken wrongly is
reversed and paid again, and a consistent backup of the database carries the same figures. Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import sqlite3
from datetime import datetime
from decimal import Decimal as D

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.person import OrganizationPerson
from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.services import labour_cost_profile as LCP
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.employee_rates import link_person_to_user
from app.services.organization_people import create_person
from tests.service_forms import submit
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401

TRADES = [
    ("Plumbing", "Replace kitchen shutoff valve", [{"description": "Valve and fittings", "quantity": "1", "unit_price": "180"},
                                                  {"description": "Labour", "quantity": "2", "unit_price": "110"}], "26"),
    ("Electrical", "Replace two outlets", [{"description": "Replace outlet", "quantity": "2", "unit_price": "75"},
                                          {"description": "Service call", "quantity": "1", "unit_price": "300"}], "30"),
    ("HVAC", "Furnace igniter swap", [{"description": "Igniter", "quantity": "1", "unit_price": "140"},
                                     {"description": "Labour", "quantity": "2", "unit_price": "125"}], "28"),
    ("Carpentry", "Re-hang a sticking door", [{"description": "Hinges and trim", "quantity": "1", "unit_price": "60"},
                                             {"description": "Labour", "quantity": "3", "unit_price": "90"}], "24"),
]


def _party(org, trade):
    c = Client(organization_id=org, name=f"{trade} Customer (synthetic)")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Site", is_service=True)
    db.session.add(loc)
    db.session.flush()
    contact = ClientContact(organization_id=org, client_id=c.id, name="Pat Owner", email="pat@example.invalid")
    db.session.add(contact)
    db.session.commit()
    return c, loc, contact


def _rated(org, admin_user, tech, wage):
    """A pay rate on the person record linked to the sign-in, the way the People screens do it."""
    identity = create_person(organization_id=org, actor=admin_user, full_name=f"{tech.display_name} (employee)", address="1 Test Rd",
                             mobile_number="613-555-0100", email_address=f"emp-{tech.id}@example.invalid", hourly_wage=D(wage))
    person = OrganizationPerson.query.get(identity.id)
    inputs = LCP.parse_inputs({"hourly_wage": wage}, company_wsib=D("3.55"))
    LCP.save_profile(person, inputs, actor_user=admin_user, wsib_override=False, reason="synthetic",
                     effective_from=datetime(2026, 1, 1).date())
    link_person_to_user(org, person.id, tech.id, actor=admin_user)
    db.session.commit()
    return LCP.calculate(inputs)["loaded_rate"]


def test_a_second_company_runs_four_trades_to_payment_and_profit_with_retries_denials_reversal_and_a_consistent_backup(app, world, tmp_path):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    totals = {"revenue": D("0"), "cost": D("0"), "hours": D("0"), "paid": D("0")}
    done = []
    rates = []
    for n, (trade, summary, lines, wage) in enumerate(TRADES):
        tech = _add(admin, f"{trade} Tech", f"{trade.lower()}.tech@example.invalid", True)
        rate = _rated(org, admin_user, tech, wage)
        rates.append(rate)
        c, loc, contact = _party(org, trade)
        quote = qq.create(org, user=admin_user, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary=summary,
                          lines=lines, tax_percent="13", submission_token=f"b-{trade}-q")
        qt = qq.totals(quote)
        qq.mark_sent(org, quote.id, user=admin_user)
        qid = quote.id
        # not accepted yet: the call is not made; accepted, then pressed three times (and a late press): ONE call
        admin.post(f"/service/quotes/{qid}/convert", data={}, follow_redirects=True)
        assert ServiceWorkOrder.query.filter_by(organization_id=org).count() == n
        __import__("tests.quote_form_support", fromlist=["x"]).accept(admin, qid, "Pat Owner", "Phone", follow_redirects=True)
        start = f"2026-11-0{n + 2}T09:00"
        for _ in range(3):
            admin.post(f"/service/quotes/{qid}/convert", data={"assign_to": str(tech.id), "start": start}, follow_redirects=True)
        _fresh()
        order = ServiceWorkOrder.query.filter_by(organization_id=org, assigned_user_id=tech.id).one()
        oid = order.id
        assert ServiceWorkOrder.query.filter_by(organization_id=org).count() == n + 1
        assert order.flat_rate_amount == qt["subtotal"]
        # the phone: starts once, adds hours (double tap = one entry), is done
        phone = _client_for(app, tech)
        phone.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"})
        for _ in range(2):
            phone.post(f"/field/service/{oid}/entry/time", data={"hours": "2", "note": trade, "submission_token": f"b-{trade}-t"})
        phone.post(f"/field/service/{oid}/done", data={})
        _fresh()
        assert db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"
        entries = ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=oid, status="SUBMITTED").all()
        assert len(entries) == 1
        for e in entries:
            admin.post(f"/service/{oid}/entries/{e.id}/review", data={"decision": "approve"}, follow_redirects=True)
            admin.post(f"/service/{oid}/entries/{e.id}/review", data={"decision": "approve"}, follow_redirects=True)  # again
        admin.post(f"/service/{oid}/customer-approval", data={"approved_by": "Pat Owner", **_state(oid)}, follow_redirects=True)
        for _ in range(2):
            admin.post(f"/service/{oid}/invoice", data={**_state(oid)}, follow_redirects=True)
        _fresh()
        live = [i for i in ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=oid).all()
                if i.status not in ("VOID", "VOIDED")]
        assert len(live) == 1
        inv = live[0]
        assert (inv.subtotal, inv.tax_amount, inv.total) == (qt["subtotal"], qt["tax"], qt["total"])
        # a field-only phone and the Office of ANOTHER company are refused every money screen
        for url in (f"/service/{oid}", f"/service/{oid}/invoice.pdf", "/service/quotes", f"/service/quotes/{qid}"):
            assert phone.get(url, follow_redirects=False).status_code in (302, 303, 403, 404), url
        assert phone.post(f"/service/{oid}/payments", data={"amount": "1", "method": "CASH", "submission_token": "x"}).status_code in (302, 303, 403, 404)
        _fresh()
        # money: one payment pressed twice with one token; a wrong one reversed (twice); paid again once
        half = (inv.total / 2).quantize(D("0.01"))
        for _ in range(2):
            submit(admin, f"/service/{oid}/payments", data={"amount": str(half), "method": "E_TRANSFER", "submission_token": f"b-{trade}-p1"})
        _fresh()
        wrong = ServiceJobPayment.query.filter_by(organization_id=org, invoice_id=inv.id).one()
        for _ in range(2):
            submit(admin, f"/service/{oid}/payments/{wrong.id}/reverse", data={"reason": "Wrong customer's transfer"}, follow_redirects=True)
        submit(admin, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": f"b-{trade}-p2"})
        submit(admin, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": f"b-{trade}-p2"})
        _fresh()
        held = [p for p in ServiceJobPayment.query.filter_by(organization_id=org, invoice_id=inv.id).all() if p.status == "RECEIVED"]
        assert len(held) == 1 and held[0].amount == inv.total
        admin.post(f"/service/{oid}/closeout", data={**_state(oid)}, follow_redirects=True)
        admin.post(f"/service/{oid}/closeout", data={**_state(oid)}, follow_redirects=True)
        _fresh()
        final = sj.summary(org, oid)
        money = final["money"]
        assert final["order"].status == "COMPLETED"
        assert money["state"] == "OK" and money["hours"] == D("2") and money["revenue"] == qt["subtotal"]
        assert money["labour_cost"] == (D("2") * rate).quantize(D("0.01"))
        totals["revenue"] += money["revenue"]
        totals["cost"] += money["labour_cost"]
        totals["hours"] += money["hours"]
        totals["paid"] += inv.total
        done.append(oid)
    assert ServiceWorkOrder.query.filter_by(organization_id=org).count() == 4
    assert totals["hours"] == D("8") and totals["revenue"] == D("1570.00")  # 400 + 450 + 390 + 330 before HST
    assert totals["paid"] == (totals["revenue"] * D("1.13")).quantize(D("0.01"))
    profit = totals["revenue"] - totals["cost"]
    assert profit == D("1570.00") - sum((D("2") * r).quantize(D("0.01")) for r in rates)
    # --- the FIRST company's Office sees none of it and presses nothing: no call, no invoice, no payment moved
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG_A
    from tests.auth_fixtures import ensure_office_user

    assert ServiceWorkOrder.query.filter_by(organization_id=ORG_A).count() == 0
    other = _client_for(app, ensure_office_user())
    before = ServiceJobPayment.query.count()
    for oid in done:
        for url in (f"/service/{oid}", f"/service/{oid}/invoice.pdf"):
            assert other.get(url, follow_redirects=False).status_code in (302, 303, 403, 404), url
        r = other.post(f"/service/{oid}/payments", data={"amount": "1.00", "method": "CASH", "submission_token": f"a-{oid}"})
        assert r.status_code in (302, 303, 403, 404)
        other.post(f"/service/{oid}/closeout", data={**_state(oid)})
    _fresh()
    assert ServiceJobPayment.query.count() == before
    assert all(db.session.get(ServiceWorkOrder, oid).status == "COMPLETED" for oid in done)
    # --- recovery: a consistent backup of the whole database carries the same money, and the sums are read back from the copy
    backup = str(tmp_path / "recovery.db")
    raw = db.engine.raw_connection()
    try:
        dst = sqlite3.connect(backup)
        raw.driver_connection.backup(dst)
        dst.close()
    finally:
        raw.close()
    con = sqlite3.connect(backup)
    try:
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        paid = con.execute("SELECT COALESCE(SUM(amount),0) FROM service_job_payments WHERE organization_id=? AND status='RECEIVED'", (org,)).fetchone()[0]
        billed = con.execute("SELECT COALESCE(SUM(total),0) FROM service_job_invoices WHERE organization_id=? AND status NOT IN ('VOID','VOIDED')", (org,)).fetchone()[0]
        reversed_ = con.execute("SELECT COUNT(*) FROM service_job_payments WHERE organization_id=? AND status<>'RECEIVED'", (org,)).fetchone()[0]
        calls = con.execute("SELECT COUNT(*) FROM service_work_orders WHERE organization_id=? AND status='COMPLETED'", (org,)).fetchone()[0]
    finally:
        con.close()
    assert D(str(paid)) == D(str(billed)) == totals["paid"] and reversed_ == 4 and calls == 4


def test_a_used_four_trade_seed_is_backed_up_restored_to_the_same_figures_then_reset_and_rebuilt(tmp_path):
    """Recovery then reset, on a seed file the Office has really used (a credit, a final invoice, a payment, a closed job):
    the drill's backup and restore match the source exactly; the source is untouched; reset then removes it and a rebuild is the
    first build again. A restore never overwrites, and a damaged restore is caught (covered by test_v2_backup_restore_drill)."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import v2_backup_restore_drill as drill
    import v2_field_test_seed as seed
    from app.models.accounting import CustomerInvoice
    from app.models.project import Project
    from tests.test_v2_credit58 import _approve, _line, _order
    from tests.test_v2_credit60 import _pay_in_full
    from tests.test_v2_fieldseed53 import _go, _signed_in
    from tests.test_v2_net59 import _bill

    path = str(tmp_path / "week.db")
    work = tmp_path / "work"
    work.mkdir()
    out = seed.build(path)
    app = out["app"]
    with app.app_context():
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        _bill(o, pid, out)
        inv = CustomerInvoice.query.filter_by(project_id=pid).one()
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv)
        _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED"
        db.session.remove()
        db.engine.dispose()
    before = drill.fingerprint(path)
    result = drill.drill(path, str(work))
    assert result["ok"], result["problems"]
    assert drill.fingerprint(path) == before  # the source is untouched
    restored = str(work / "restored.db")
    assert drill.fingerprint(restored) == before  # the restore carries every row, to the byte
    con = sqlite3.connect(f"file:{restored}?mode=ro", uri=True)
    try:
        assert con.execute("SELECT COUNT(*) FROM customer_invoices").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM customer_payments").fetchone()[0] == 1
        assert con.execute("SELECT operating_state FROM projects WHERE id=?", (pid,)).fetchone()[0] == "CLOSED"
    finally:
        con.close()
    try:
        drill.drill(path, str(work))  # a second drill into the same folder never overwrites the first
        raised = False
    except drill.DrillError:
        raised = True
    assert raised
    seed._reset(path)
    assert not Path(path).exists()
    again = seed.build(path)
    with again["app"].app_context():
        db.session.remove()
        db.engine.dispose()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    assert con.execute("SELECT COUNT(*) FROM customer_invoices").fetchone()[0] == 0
    con.close()
    seed._reset(path)


def test_a_second_company_time_and_materials_call_bills_hours_and_parts_once_and_profit_counts_each_cost_once(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, "Tm Tech", "tm.tech@example.invalid", True)
    rate = _rated(org, admin_user, tech, "26")
    c, loc, contact = _party(org, "Tm")
    order = sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary="No heat", assign_to=tech.id,
                      start=datetime(2026, 11, 2, 9, 0))
    oid = order.id
    _fresh()
    phone = _client_for(app, tech)
    phone.post(f"/field/service/{oid}/start", data={"seen_status": "SCHEDULED"})
    admin = _client_for(app, admin_user)
    assert admin.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **_state(oid)}).status_code in (200, 302)
    _fresh()
    for _ in range(2):
        phone.post(f"/field/service/{oid}/entry/time", data={"hours": "3", "note": "Diagnosed", "submission_token": "tm-t"})
        phone.post(f"/field/service/{oid}/entry/part", data={"description": "Igniter", "quantity": "2", "submission_token": "tm-p"})
    phone.post(f"/field/service/{oid}/done", data={})
    _fresh()
    rows = ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=oid, status="SUBMITTED").all()
    assert sorted(e.kind for e in rows) == ["PART", "TIME"]  # the double taps made one of each
    admin = _client_for(app, admin_user)
    # an invoice before the entries are approved is refused and makes nothing
    admin.post(f"/service/{oid}/customer-approval", data={"approved_by": "Pat Owner", **_state(oid)}, follow_redirects=True)
    admin.post(f"/service/{oid}/invoice", data={"bill_rate": "95", **_state(oid)}, follow_redirects=True)
    _fresh()
    assert not ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=oid).count()
    for e in rows:
        form = {"decision": "approve"}
        if e.kind == "PART":
            form.update(unit_cost="20.00", unit_price="45.00")
        admin.post(f"/service/{oid}/entries/{e.id}/review", data=form, follow_redirects=True)
    for _ in range(2):
        admin.post(f"/service/{oid}/invoice", data={"bill_rate": "95", **_state(oid)}, follow_redirects=True)
    _fresh()
    invoices = ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=oid).all()
    assert len(invoices) == 1
    inv = invoices[0]
    # 3 h x 95 = 285.00 plus 2 x 45 = 90.00 -> 375.00, HST at the company's rate
    assert inv.subtotal == D("375.00") and inv.total == (D("375.00") + inv.tax_amount)
    submit(admin, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": "tm-pay"})
    submit(admin, f"/service/{oid}/payments", data={"amount": str(inv.total), "method": "E_TRANSFER", "submission_token": "tm-pay"})
    _fresh()
    assert len([p for p in ServiceJobPayment.query.filter_by(organization_id=org, invoice_id=inv.id) if p.status == "RECEIVED"]) == 1
    admin.post(f"/service/{oid}/closeout", data={**_state(oid)}, follow_redirects=True)
    _fresh()
    money = sj.summary(org, oid)["money"]
    labour = (D("3") * rate).quantize(D("0.01"))
    assert money["state"] == "OK" and money["revenue"] == D("375.00") and money["parts_cost"] == D("40.00")
    assert money["labour_cost"] == labour and money["profit"] == D("375.00") - labour - D("40.00")
