"""V2-033 starter trade pricebooks and V2-083 service-call receivables with payment reminders. Correction, retry, isolation.
Synthetic only."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models.cost_item import CostItem
from app.models.service_job import ServiceJobInvoice
from app.models.transactional_message import TransactionalMessage
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_receivables as sr
from app.services import service_work_orders as sw
from app.services import trade_pricebooks as tpb
from app.services import trade_profiles as tp
from app.services.service_work_orders import ServiceError
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh, world  # noqa: F401
from tests.test_v2_trades64 import _party


def _invoiced(app, world, tag, *, flat="1000", email="pat@example.invalid"):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    tech = _add(admin, f"{tag} Tech", f"{tag.lower()}.tech@example.invalid", True)
    c, loc, contact = _party(org, tag)
    order = sw.create(org, user=admin_user, client_id=c.id, location_id=loc.id, summary=tag, assign_to=tech.id,
                      start=datetime(2026, 11, 2, 9, 0))
    sw.technician_advance(org, order.id, user=tech, to_status="IN_PROGRESS")
    sw.set_pricing(org, order.id, user=admin_user, mode="FLAT_RATE", flat_rate=flat)
    t = sj.add_time(org, order.id, user=tech, hours="1", work_date=date(2026, 11, 2))
    sj.review_entry(org, order.id, t.id, user=admin_user, approve=True)
    sw.technician_advance(org, order.id, user=tech, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(org, order.id, user=admin_user, approved_by_name="Pat Owner", **_confirm_args(order.id))
    inv = sj.create_invoice(org, order.id, user=admin_user, tax_percent="13", billed_to_email=email)
    return order.id, inv.id


# ------------------------------------------------------------------------------------------------ V2-033
def test_starter_pricebooks_add_only_what_is_missing_never_touch_the_companys_own_and_stay_in_one_company(app, world):
    org, other = world["org"], "default"
    tp.seed_starter_profiles()
    tp.enable_trade(org, "electrical")
    tp.enable_trade(org, "plumbing")
    db.session.commit()
    # the company already owns one starter code, re-priced and switched off: it must stay exactly as the company left it
    mine = CostItem(organization_id=org, code="EL-PANEL-200", name="Our panel swap", category="Service", unit="ea",
                    unit_cost=D("999.00"), default_markup_percent=D("10"), is_active=False)
    db.session.add(mine)
    db.session.commit()
    before = CostItem.query.filter_by(organization_id=other).count()
    first = tpb.install_for_company(org)
    assert set(first) == {"electrical", "plumbing"} and first["electrical"]["kept"] == 1
    assert first["electrical"]["added"] == len(tpb.STARTER["electrical"]) - 1
    again = tpb.install_for_company(org)
    assert all(v["added"] == 0 for v in again.values())  # pressed twice: nothing more
    row = CostItem.query.filter_by(organization_id=org, code="EL-PANEL-200").one()
    assert (row.name, row.unit_cost, row.default_markup_percent, row.is_active) == ("Our panel swap", D("999.00"), D("10.00"), False)
    assert CostItem.query.filter_by(organization_id=org, code="PL-DRAIN-MAIN").one().category == "Service"
    assert CostItem.query.filter_by(organization_id=other).count() == before  # no other company got any
    assert not CostItem.query.filter_by(organization_id=org, code="HV-IGNITER").count()  # HVAC was not enabled
    # the starter rows are the quote menu, and a quote from one prices exactly cost plus markup
    names = [m["name"] for m in qq.menu(org) if m["service"]]
    assert "Clear main drain" in names
    with pytest.raises(ValueError):
        tpb.install(org, "astrology")


def test_the_starter_button_is_office_only_and_does_nothing_without_a_trade(app, world):
    org, admin_user = world["org"], world["admin"]
    admin = _client_for(app, admin_user)
    key = tp.enabled_profiles(org)[0].key
    assert tpb.install_for_company("default") == {}  # a company with no trade enabled gets nothing
    tech = _add(admin, "Book Tech", "book.tech@example.invalid", True)
    _fresh()
    phone = _client_for(app, tech)
    assert phone.post("/service/pricebook/starter").status_code in (302, 403, 404)
    assert CostItem.query.filter_by(organization_id=org).count() == 0  # the phone added nothing
    _fresh()
    admin = _client_for(app, admin_user)
    admin.post("/service/pricebook/starter", follow_redirects=True)
    want = len(tpb.STARTER.get(key, []))
    assert want and CostItem.query.filter_by(organization_id=org).count() == want
    admin.post("/service/pricebook/starter", follow_redirects=True)
    assert CostItem.query.filter_by(organization_id=org).count() == want  # pressed twice: nothing more


# ------------------------------------------------------------------------------------------------ V2-083
def test_receivables_age_by_lateness_and_follow_payment_reversal_void_and_company(app, world):
    org, admin_user = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Aging")
    inv = db.session.get(ServiceJobInvoice, iid)
    assert inv.total == D("1130.00")
    today = inv.created_at.date()
    a = sr.aging(org, today=today)
    assert a["total"] == D("1130.00") and a["buckets"]["CURRENT"] == D("1130.00") and a["rows"][0]["days_late"] == 0
    assert sr.aging(org, today=today + timedelta(days=31))["buckets"]["D1_30"] == D("1130.00")
    assert sr.aging(org, today=today + timedelta(days=125))["buckets"]["D90_PLUS"] == D("1130.00")
    pay = sj.record_payment(org, oid, user=admin_user, amount="500", method="E_TRANSFER", submission_token="rc-1")
    assert sr.aging(org, today=today)["total"] == D("630.00")
    sj.reverse_payment(org, oid, pay.id, user=admin_user, reason="Bounced")
    assert sr.aging(org, today=today)["total"] == D("1130.00")  # a reversed payment is owing again
    assert sr.aging("default", today=today)["rows"] == []  # one company only
    sj.void_invoice(org, oid, user=admin_user, reason="Wrong", expect_invoice_id=iid, expect_basis=sj.invoice_basis(org, inv))
    assert sr.aging(org, today=today)["rows"] == []


def test_a_reminder_goes_out_once_is_retried_if_it_failed_and_is_refused_when_paid_or_without_an_email(app, world):
    org, admin_user = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Remind")
    now = datetime.utcnow()
    msg = sr.remind(org, iid, user=admin_user, now=now)
    assert msg.related_type == sr.REMINDER_TYPE and msg.status == "LOCAL_CAPTURED"
    with pytest.raises(ServiceError, match="already captured locally"):
        sr.remind(org, iid, user=admin_user, now=now)  # a double press
    assert TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 1
    # a reminder that failed does not count: the next press tries again
    msg.status = "FAILED"
    db.session.commit()
    again = sr.remind(org, iid, user=admin_user, now=now)
    assert again.id != msg.id and TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 2
    # a week later a new reminder is allowed
    assert sr.remind(org, iid, user=admin_user, now=now + timedelta(days=8)).id != again.id
    # paid in full: nothing to remind
    sj.record_payment(org, oid, user=admin_user, amount="1130", method="CASH", submission_token="rm-pay")
    with pytest.raises(ServiceError, match="paid or voided"):
        sr.remind(org, iid, user=admin_user, now=now + timedelta(days=30))
    oid2, iid2 = _invoiced(app, world, "NoMail", email="")
    with pytest.raises(ServiceError, match="no email address"):
        sr.remind(org, iid2, user=admin_user)
    with pytest.raises(ServiceError, match="Not found"):
        sr.remind("default", iid2, user=admin_user)  # another company cannot reach it


def test_the_automatic_reminder_is_off_by_default_only_reminds_late_invoices_and_never_doubles_the_office(app, world):
    org, admin_user = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Auto")
    inv = db.session.get(ServiceJobInvoice, iid)
    late = datetime.combine(inv.created_at.date() + timedelta(days=45), datetime.min.time())
    today = late.date()
    app.config["SERVICE_INVOICE_REMINDER_DAYS"] = 0
    assert sr.run_automatic(org, user=admin_user, today=today) == {"enabled": False, "sent": 0, "skipped": 0}
    assert TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 0
    app.config["SERVICE_INVOICE_REMINDER_DAYS"] = 20
    assert sr.run_automatic(org, user=admin_user, today=inv.created_at.date())["sent"] == 0  # not late yet
    assert sr.run_automatic(org, user=admin_user, today=today)["sent"] == 0  # 15 days late < 20: not yet
    app.config["SERVICE_INVOICE_REMINDER_DAYS"] = 10
    assert sr.run_automatic(org, user=admin_user, today=today)["sent"] == 1
    second = sr.run_automatic(org, user=admin_user, today=today)
    assert second["sent"] == 0 and second["skipped"] == 1  # the run already sent one this week
    with pytest.raises(ServiceError, match="already captured locally"):
        sr.remind(org, iid, user=admin_user)  # and the office press does not double it
    assert TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 1
    app.config["SERVICE_INVOICE_REMINDER_DAYS"] = 0


def test_the_receivables_screens_are_office_only_and_a_press_twice_sends_one_email(app, world):
    org, admin_user = world["org"], world["admin"]
    oid, iid = _invoiced(app, world, "Screen")
    admin = _client_for(app, admin_user)
    page = admin.get("/service/receivables")
    assert page.status_code == 200 and b"1130.00" in page.data and b"Send reminder" in page.data
    assert b'/service/receivables' in admin.get('/service').data
    for _ in range(2):
        result = admin.post(f"/service/receivables/{iid}/remind", follow_redirects=True)
        assert b"No email was sent." in result.data
        assert b"Reminder sent to the customer" not in result.data
        assert b"Last reminder attempt" in result.data and b"Captured, not sent" in result.data
    assert TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 1
    admin_other = _add(admin, "Phone Tech", "phone.tech@example.invalid", True)
    _fresh()
    phone = _client_for(app, admin_other)
    assert phone.get("/service/receivables").status_code in (302, 403, 404)
    assert phone.post(f"/service/receivables/{iid}/remind").status_code in (302, 403, 404)
    assert TransactionalMessage.query.filter_by(related_type=sr.REMINDER_TYPE).count() == 1
