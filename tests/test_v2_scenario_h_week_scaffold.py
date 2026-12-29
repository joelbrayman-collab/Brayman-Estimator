"""V2 Scenario H, automated SCAFFOLD (not the independent human week): one company runs a working week across four trades
(electrical quoted repair, plumbing walk-in call, general contractor and steel jobs) with money going in, a wrong payment
reversed and entered again, then the books are checked: every dollar traces to one job, service calls made no project, and
service money never became a project invoice. Synthetic only; nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import datetime
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client, Project
from app.models.accounting import CustomerInvoice
from app.models.company_admin import ClientContact, ClientLocation
from app.models.customer_payment import CustomerPayment
from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.services import accounting as acc
from app.services import customer_payments as cps
from app.services import quick_quotes as qq
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services import trade_profiles
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401
from tests.service_forms import submit

pytestmark = pytest.mark.no_office_auth

TRADES = ("general_contractor", "electrical", "plumbing", "steel")


def _site(name):
    c = Client(organization_id=ORG, name=name)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label=f"{name} site", is_service=True)
    contact = ClientContact(organization_id=ORG, client_id=c.id, name=f"{name} contact", email="x@example.invalid")
    db.session.add_all([loc, contact])
    db.session.commit()
    return c, loc, contact


def _service_call(ben, name, summary, flat, day):
    c, loc, _ = _site(name)
    order = sw.create(ORG, user=ben, client_id=c.id, location_id=loc.id, summary=summary, assign_to=ben.id,
                      start=datetime(2026, 12, day, 9, 0))
    sw.technician_advance(ORG, order.id, user=ben, to_status="IN_PROGRESS")
    sw.set_pricing(ORG, order.id, user=ben, mode="FLAT_RATE", flat_rate=flat)
    sw.technician_advance(ORG, order.id, user=ben, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=ben, approved_by_name=f"{name} owner", **_confirm_args(order.id))
    return order


def test_a_working_week_across_four_trades_balances_and_stays_apart(app, people, job):
    ben = people["ben"]
    trade_profiles.seed_starter_profiles()
    for key in TRADES:
        trade_profiles.enable_trade(ORG, key, user_id=ben.id)
    db.session.commit()
    assert {p.key for p in trade_profiles.enabled_profiles(ORG)} == set(TRADES)
    projects_at_start = Project.query.count()  # the one construction job from the fixture

    # Monday, electrical: a quoted repair becomes one call, is invoiced with the quote's HST and paid in two parts
    c, loc, contact = _site("Birch Dental")
    quote = qq.create(ORG, user=ben, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Replace outlets",
                      lines=[{"description": "Outlet", "quantity": "2", "unit_price": "75"},
                             {"description": "Labour", "quantity": "1", "unit_price": "300"}], tax_percent="13")
    qq.record_acceptance(ORG, quote.id, user=ben, accepted_by="Dr. Birch", how="Phone")
    elec = qq.convert_to_call(ORG, quote.id, user=ben, assign_to=ben.id, start=datetime(2026, 12, 21, 9, 0))
    assert qq.convert_to_call(ORG, quote.id, user=ben).id == elec.id
    sw.technician_advance(ORG, elec.id, user=ben, to_status="IN_PROGRESS")
    sw.technician_advance(ORG, elec.id, user=ben, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, elec.id, user=ben, approved_by_name="Dr. Birch", **_confirm_args(elec.id))
    elec_inv = sj.create_invoice(ORG, elec.id, user=ben)
    assert elec_inv.total == D("508.50")
    sj.record_payment(ORG, elec.id, user=ben, amount="200", method="CASH", submission_token="mon-1")
    sj.record_payment(ORG, elec.id, user=ben, amount="308.50", method="E_TRANSFER", submission_token="mon-2")

    # Tuesday, plumbing: a walk-in call with no quote; the first payment is keyed wrong, reversed and entered again
    plumb = _service_call(ben, "Elm Bakery", "Burst pipe", "400", 22)
    plumb_inv = sj.create_invoice(ORG, plumb.id, user=ben, tax_percent="13")
    assert plumb_inv.total == D("452.00")
    wrong = sj.record_payment(ORG, plumb.id, user=ben, amount="452", method="CHEQUE", submission_token="tue-1")
    sj.reverse_payment(ORG, plumb.id, wrong.id, user=ben, reason="Cheque was for 425")
    sj.record_payment(ORG, plumb.id, user=ben, amount="425", method="CHEQUE", submission_token="tue-2")

    # Wednesday, general contractor: the deposit goes out and is part paid; an identical second entry is stopped as a twin
    deposit = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    deposit.status = "SENT"
    db.session.commit()
    cps.record_payment(ORG, deposit.id, user=ben, amount="1000", method="CHEQUE", reference="2001", received_on=local_today())
    with pytest.raises(acc.AccountingError, match="just recorded"):
        cps.record_payment(ORG, deposit.id, user=ben, amount="1000", method="CHEQUE", reference="2001", received_on=local_today())

    # Thursday, steel: a second construction job on its own customer
    steel_client = Client(organization_id=ORG, name="Ridge Steel Works (synthetic)")
    db.session.add(steel_client)
    db.session.flush()
    steel = Project(organization_id=ORG, client_id=steel_client.id, name="Mezzanine frame (synthetic)", status="Active",
                    address="9 Test Road, Ottawa ON")
    db.session.add(steel)
    db.session.commit()
    assert Project.query.count() == projects_at_start + 1

    # Friday, the books: each invoice ties to its own payments; nothing crossed or doubled
    db.session.expire_all()
    e, p = db.session.get(ServiceJobInvoice, elec_inv.id), db.session.get(ServiceJobInvoice, plumb_inv.id)
    assert (e.status, D(e.amount_paid)) == ("PAID", D("508.50"))
    assert (p.status, D(p.amount_paid)) == ("SENT", D("425.00"))  # 27.00 still owing

    def live(inv_id):
        return sum((x.amount for x in ServiceJobPayment.query.filter_by(invoice_id=inv_id, status="RECEIVED")), D("0"))

    assert live(e.id) == D(e.amount_paid) and live(p.id) == D(p.amount_paid)
    d = db.session.get(CustomerInvoice, deposit.id)
    assert D(d.amount_paid) == D("1000.00") and d.balance_due == D(d.total) - D("1000.00")
    assert sum((x.amount for x in CustomerPayment.query.filter_by(invoice_id=d.id) if not x.is_reversed), D("0")) == D("1000.00")
    assert ServiceWorkOrder.query.count() == 2 and ServiceJobInvoice.query.count() == 2
    assert CustomerInvoice.query.filter_by(project_id=steel.id).count() == 0
    assert {i.project_id for i in CustomerInvoice.query.all()} == {job["project"].id}  # service money never became a project invoice
    assert Project.query.count() == projects_at_start + 1  # the two service calls made no project
    assert live(e.id) + live(p.id) + D(d.amount_paid) == D("508.50") + D("425.00") + D("1000.00")


def test_another_company_working_the_same_week_sees_none_of_it_and_cannot_touch_it(app, people, job):
    from app.models.organization import Organization
    from tests.auth_fixtures import login_office_user

    ben = people["ben"]
    mine = _service_call(ben, "Elm Bakery", "Burst pipe", "400", 22)
    inv = sj.create_invoice(ORG, mine.id, user=ben, tax_percent="13")
    pay = sj.record_payment(ORG, mine.id, user=ben, amount="100", method="CASH", submission_token="iso-1")
    db.session.add(Organization(id="ORG-SYNTH-H", legal_name="Other Trades Ltd", display_name="Other Trades"))
    db.session.commit()
    other = "ORG-SYNTH-H"
    c = Client(organization_id=other, name="Other customer")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=other, client_id=c.id, label="Other site")
    db.session.add(loc)
    db.session.commit()
    theirs = sw.ServiceWorkOrder(organization_id=other, number="SC-0001", client_id=c.id, location_id=loc.id,
                                 summary="Other company's secret call", created_by_name="t")
    db.session.add(theirs)
    db.session.commit()

    client = app.test_client()
    login_office_user(client, email="ben.office@example.invalid", password="office-test-password")
    assert b"secret call" not in client.get("/service").data
    assert client.get(f"/service/{theirs.id}").status_code == 404
    # nothing of the other company can be paid, reversed, invoiced or closed from this company's screens
    assert submit(client, f"/service/{theirs.id}/payments", data={"amount": "1", "method": "CASH", "submission_token": "x"}).status_code == 404
    assert submit(client, f"/service/{theirs.id}/payments/{pay.id}/reverse", data={"reason": "x"}).status_code == 404
    with pytest.raises(sw.ServiceError):
        sj.record_payment(other, mine.id, user=ben, amount="1", method="CASH")  # my call id under their company
    with pytest.raises(sw.ServiceError):
        sj.reverse_payment(other, mine.id, pay.id, user=ben, reason="x")
    db.session.expire_all()
    assert D(db.session.get(ServiceJobInvoice, inv.id).amount_paid) == D("100.00")
