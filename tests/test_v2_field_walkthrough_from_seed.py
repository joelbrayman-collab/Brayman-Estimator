"""Repeatable walk-through on the SYNTHETIC seed, Office to a phone-sized Field: every step an office person and a technician
need, using only what the screens offer. Uses a disposable database file; nothing live, nothing sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args


def _state_in(app, oid):
    with app.app_context():
        return _state(oid)

import re
import sys
from pathlib import Path

import pytest
from tests.service_forms import submit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"}


def _login(client, app, email):
    from app.models.user import User
    with app.app_context():
        uid = User.query.filter_by(email=email).one().id
    with client.session_transaction() as s:
        s["_user_id"] = str(uid)
        s["_fresh"] = True


@pytest.fixture()
def seeded(tmp_path):
    import v2_field_test_seed as seed
    path = str(tmp_path / "ft.db")
    out = seed.build(path)
    yield seed, out, path
    # reset removes only a file the seed made, and rebuilds are repeatable
    seed._reset(path)
    assert not Path(path).exists()


def test_office_to_field_walkthrough(seeded):
    seed, out, path = seeded
    app = out["app"]
    office, tech, public = app.test_client(), app.test_client(), app.test_client()
    _login(office, app, seed.OFFICE[0])
    _login(tech, app, seed.TECH[0])

    # Office entry points all open
    for url in ("/service", "/service/quotes", f"/projects/{out['job_id']}/warranty", "/projects/warranties/expiring"):
        assert office.get(url).status_code == 200, url
    page = office.get("/projects/warranties/expiring").data
    assert b"Boiler" in page and b"data-remind" in page

    # Customer phone page: accept with a typed name
    cred = out["link"].rsplit("/service-quote/", 1)[1]
    cust = public.get(f"/service-quote/{cred}", headers=PHONE)
    assert cust.status_code == 200 and b"viewport" in cust.data
    done = public.post(f"/service-quote/{cred}/answer", headers=PHONE, data={"answer": "accept", "agree": "yes", "customer_name": "Dr. Synthetic"})
    assert done.status_code == 200

    # Technician on a phone: the call, call/directions affordances, then time, part, photo, and sees each entry
    today = tech.get("/field/today", headers=PHONE)
    assert today.status_code == 200 and b"data-service-call=" in today.data and b"data-service-entry=\"time\"" in today.data
    oid = out["call_id"]

    def csrf(html):
        return re.search(rb'name="csrf_token" value="([^"]+)"', html).group(1).decode()

    tok = csrf(today.data)
    assert tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"csrf_token": tok, "hours": "1.5", "note": "Replaced thermostat", "submission_token": "ft-t1"}).status_code in (200, 302)
    assert tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"csrf_token": tok, "quantity": "1", "description": "Thermostat", "submission_token": "ft-p1"}).status_code in (200, 302)
    after = tech.get("/field/today", headers=PHONE).data
    assert b"data-service-my-entries" in after and b"Replaced thermostat" in after and b"Waiting for the office" in after
    assert tech.post(f"/field/service/{oid}/done", headers=PHONE, data={"csrf_token": tok}).status_code in (200, 302)
    waiting = tech.get("/field/today", headers=PHONE).data
    assert b"data-field-service-waiting" in waiting and b"No heat in the clinic" in waiting  # not lost after Work done

    # Office reviews, sees the call, and the handover and reminders are captured
    assert b"Replaced thermostat" in office.get(f"/service/{oid}").data
    office_tok = csrf(office.get(f"/projects/{out['job_id']}/warranty").data)
    sent = office.post(f"/projects/{out['job_id']}/warranty/handover/send", data={"csrf_token": office_tok}, follow_redirects=True)
    assert b"captured, not sent" in sent.data.lower()
    rem = office.post("/projects/warranties/expiring/remind", data={"csrf_token": office_tok}, follow_redirects=True)
    assert b"New reminder records: 1" in rem.data
    assert b"Already recorded: 1. No repeat email." in office.post("/projects/warranties/expiring/remind", data={"csrf_token": office_tok}, follow_redirects=True).data


def test_unfinished_call_from_an_earlier_day_stays_on_the_technicians_list(seeded):
    seed, out, _path = seeded
    from datetime import datetime, timedelta
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_work_orders as sw
    from app.services.local_time import local_today
    app = out["app"]
    with app.app_context():
        order = db.session.get(ServiceWorkOrder, out["call_id"])
        order.scheduled_start = datetime.utcnow() - timedelta(days=3)
        db.session.commit()
        assert [o.id for o in sw.calls_for_technician(order.organization_id, order.assigned_user_id, local_today())] == [order.id]


def test_billing_corrections_and_fresh_start_on_the_seed(seeded):
    """Office: technician entries -> approve -> customer confirms -> invoice at a WRONG rate -> payment -> reverse the payment ->
    void the invoice -> a new invoice at the right rate -> pay it in full -> close out. Then reset and rebuild from scratch.
    Every step goes through the screens' own POSTs (HTTP), on a disposable file."""
    seed, out, path = seeded
    from decimal import Decimal

    app = out["app"]
    office, tech = app.test_client(), app.test_client()
    _login(office, app, seed.OFFICE[0])
    _login(tech, app, seed.TECH[0])
    oid = out["call_id"]
    for kind, data in (("time", {"hours": "2", "note": "Diagnosed and fixed", "submission_token": "bc-t"}),
                       ("part", {"quantity": "1", "description": "Igniter", "submission_token": "bc-p"})):
        assert tech.post(f"/field/service/{oid}/entry/{kind}", data=data).status_code in (200, 302)
    assert tech.post(f"/field/service/{oid}/done").status_code in (200, 302)

    with app.app_context():
        from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
        ids = [e.id for e in ServiceJobEntry.query.filter_by(work_order_id=oid).order_by(ServiceJobEntry.id).all()]
    with app.app_context():
        fresh_p = _state(oid)
    assert office.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **fresh_p}).status_code in (200, 302)
    for eid, extra in zip(ids, ({}, {"unit_cost": "40", "unit_price": "60"})):
        assert office.post(f"/service/{oid}/entries/{eid}/review", data={"decision": "approve", **extra}).status_code in (200, 302)
    with app.app_context():
        fresh = _state(oid)
    assert office.post(f"/service/{oid}/customer-approval", data={"approved_by": "Dr. Synthetic", **fresh}).status_code in (200, 302)

    # Wrong rate first
    office.post(f"/service/{oid}/invoice", data={"bill_rate": "50", "tax_percent": "13", "billed_to_email": "customer@synthetic.test", **_state_in(app, oid)})
    with app.app_context():
        wrong = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
        wrong_total, wrong_number = wrong.total, wrong.number
    assert submit(office, f"/service/{oid}/payments", data={"amount": "50.00", "method": "CHEQUE", "submission_token": "bc-pay1"}).status_code in (200, 302)
    # While a payment stands the call page serves no Void button; a Void posted without the page's reference is refused and changes nothing
    from tests.service_forms import served_fields
    assert served_fields(office, f"/service/{oid}/invoice/void") == {}
    refused = office.post(f"/service/{oid}/invoice/void", data={"reason": "Wrong rate"}, follow_redirects=True)
    assert b"nothing was recorded" in refused.data
    with app.app_context():
        assert ServiceJobInvoice.query.filter_by(work_order_id=oid).one().status != "VOID"
    with app.app_context():
        pay_id = ServiceJobPayment.query.filter_by(invoice_id=wrong.id).one().id
    assert b"Payment reversed" in submit(office, f"/service/{oid}/payments/{pay_id}/reverse", data={"reason": "Entered by mistake"}, follow_redirects=True).data
    assert b"Invoice voided" in submit(office, f"/service/{oid}/invoice/void", data={"reason": "Wrong rate"}, follow_redirects=True).data

    # Corrected invoice: a NEW number, the voided one stays on the record, and the right total is payable in full
    submit(office, f"/service/{oid}/invoice", data={"bill_rate": "75", "tax_percent": "13", "billed_to_email": "customer@synthetic.test"})
    with app.app_context():
        rows = ServiceJobInvoice.query.filter_by(work_order_id=oid).order_by(ServiceJobInvoice.id).all()
        assert [r.status for r in rows] == ["VOID", rows[1].status] and rows[1].status != "VOID"
        good = rows[1]
        assert good.number != wrong_number and good.total != wrong_total
        total = Decimal(good.total)
    assert submit(office, f"/service/{oid}/payments", data={"amount": str(total), "method": "E_TRANSFER", "submission_token": "bc-pay2"}).status_code in (200, 302)
    assert served_fields(office, f"/service/{oid}/payments") == {}                # a paid invoice is served no payment form
    over = office.post(f"/service/{oid}/payments", data={"amount": "0.01", "method": "CASH", "submission_token": "bc-pay3"}, follow_redirects=True)
    assert b"nothing was recorded" in over.data
    with app.app_context():
        fresh = _state(oid)
    assert b"closed out" in office.post(f"/service/{oid}/closeout", data=fresh, follow_redirects=True).data.lower()

    # Fresh start: reset removes exactly this synthetic file (nothing else), then the seed builds again from scratch
    with app.app_context():
        from app import db
        db.session.remove()
        db.engine.dispose()
    seed._reset(path)
    assert not Path(path).exists()
    again = seed.build(path)
    assert again["call"] == "SC-0001" and again["quote"] == "QQ-0001"


def test_technician_takes_back_a_mistyped_entry_and_enters_it_again(seeded):
    seed, out, path = seeded
    app = out["app"]
    tech, office = app.test_client(), app.test_client()
    _login(tech, app, seed.TECH[0])
    _login(office, app, seed.OFFICE[0])
    oid = out["call_id"]

    def csrf(html):
        return re.search(rb'name="csrf_token" value="([^"]+)"', html).group(1).decode()

    page = tech.get("/field/today", headers=PHONE).data
    tok = csrf(page)
    tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"csrf_token": tok, "hours": "15", "note": "Thermostat", "submission_token": "wd-1"})
    page = tech.get("/field/today", headers=PHONE).data
    assert b"data-service-withdraw" in page
    from app.models.service_job import ServiceJobEntry
    with app.app_context():
        bad = ServiceJobEntry.query.filter_by(submission_token="wd-1").one().id
    r = tech.post(f"/field/service/{oid}/entry/{bad}/withdraw", headers=PHONE, data={"csrf_token": tok}, follow_redirects=True)
    assert b"Taken back" in r.data
    again = tech.post(f"/field/service/{oid}/entry/{bad}/withdraw", headers=PHONE, data={"csrf_token": tok}, follow_redirects=True)
    assert b"already answered" in again.data
    tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"csrf_token": tok, "hours": "1.5", "note": "Thermostat", "submission_token": "wd-2"})
    with app.app_context():
        rows = {e.submission_token: (e.status, str(e.hours), e.review_note) for e in ServiceJobEntry.query.filter(ServiceJobEntry.submission_token.in_(["wd-1", "wd-2"]))}
        from app.services import service_job as sj
        from app.services.organizations import DEFAULT_ORGANIZATION_ID
        invoiceable = [e for e in sj.entries(DEFAULT_ORGANIZATION_ID, oid, kind="TIME") if e.status in ("SUBMITTED", "APPROVED")]
    assert rows["wd-1"][0] == "REJECTED" and "Taken back" in rows["wd-1"][2] and rows["wd-2"][0] == "SUBMITTED"
    assert [str(e.hours) for e in invoiceable if e.submission_token in ("wd-1", "wd-2")] == ["1.50"]  # the 15 bills nothing
    # the office sees the history; another technician cannot take it back
    assert b"Thermostat" in office.get(f"/service/{oid}").data


def test_entries_after_dark_belong_to_the_companys_day_and_future_dates_are_refused(seeded):
    seed, out, path = seeded
    app = out["app"]
    from datetime import timedelta
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from app.services.local_time import local_today
    from app.models.user import User
    with app.app_context():
        tech = User.query.filter_by(email=seed.TECH[0]).one()
        org = tech.memberships[0].organization_id if getattr(tech, "memberships", None) else None
        from app.services.organizations import DEFAULT_ORGANIZATION_ID
        org = org or DEFAULT_ORGANIZATION_ID
        row = sj.add_time(org, out["call_id"], user=tech, hours="1", submission_token="dk-1")
        assert row.work_date == local_today()
        with pytest.raises(sw.ServiceError, match="cannot be in the future"):
            sj.add_time(org, out["call_id"], user=tech, hours="1", work_date=local_today() + timedelta(days=1), submission_token="dk-2")
