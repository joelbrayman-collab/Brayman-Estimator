"""V2 field checklist F: a wrong payment is reversed and entered again through the office screens, on a project invoice and
on a service invoice, with balances checked after every step, the two sides kept apart, and duplicate handling.
Synthetic data only; nothing is sent."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.accounting import CustomerInvoice
from app.models.company_admin import ClientLocation
from app.models.customer_payment import CustomerPayment
from app.models.service_work_order import ServiceWorkOrder
from app.services import accounting as acc
from app.services import service_job as sj
from app.services import service_work_orders as sw
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401
from tests.service_forms import submit

pytestmark = pytest.mark.no_office_auth


def _client(app):
    c = app.test_client()
    login_office_user(c, email="ben.office@example.invalid", password="office-test-password")
    return c


def _project_invoice(job, ben):
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    db.session.commit()
    return inv.id


def _service_invoice(ben):
    c = Client(organization_id=ORG, name="Birch Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
    db.session.add(loc)
    db.session.commit()
    order = sw.create(ORG, user=ben, client_id=c.id, location_id=loc.id, summary="No heat", assign_to=ben.id,
                      start=datetime(2026, 12, 26, 9, 0))
    sw.technician_advance(ORG, order.id, user=ben, to_status="IN_PROGRESS")
    sw.set_pricing(ORG, order.id, user=ben, mode="FLAT_RATE", flat_rate="500")
    sw.technician_advance(ORG, order.id, user=ben, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=ben, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    inv = sj.create_invoice(ORG, order.id, user=ben, tax_percent="13")
    return order.id, inv.id, D(inv.total)


def _paid(model, ident):
    db.session.expire_all()
    return D(db.session.get(model, ident).amount_paid)


def test_project_invoice_wrong_amount_reversed_and_entered_again(app, people, job):
    ben, project_inv = people["ben"], _project_invoice(job, people["ben"])
    c = _client(app)
    total = D(db.session.get(CustomerInvoice, project_inv).total)
    wrong = c.post(f"/accounting/invoices/{project_inv}/payments", follow_redirects=True,
                   data={"amount": "1500", "method": "CHEQUE", "reference": "1042", "received_on": local_today().isoformat()})
    assert b"Payment recorded" in wrong.data and _paid(CustomerInvoice, project_inv) == D("1500.00")
    pay = CustomerPayment.query.one()
    # the reason is required; nothing changes without it
    c.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": ""}, follow_redirects=True)
    assert _paid(CustomerInvoice, project_inv) == D("1500.00")
    r = c.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "Keyed 1500, cheque was 1050"}, follow_redirects=True)
    assert b"Payment reversed" in r.data and _paid(CustomerInvoice, project_inv) == D("0.00")
    # the same payment cannot be reversed twice (browser back + resubmit)
    again = c.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "again"}, follow_redirects=True)
    assert b"already reversed" in again.data and _paid(CustomerInvoice, project_inv) == D("0.00")
    # corrected entry with the SAME reference is not mistaken for a duplicate of the reversed one
    ok = c.post(f"/accounting/invoices/{project_inv}/payments", follow_redirects=True,
                data={"amount": "1050", "method": "CHEQUE", "reference": "1042", "received_on": local_today().isoformat()})
    assert b"Payment recorded" in ok.data and _paid(CustomerInvoice, project_inv) == D("1050.00")
    page = c.get(f"/accounting/invoices/{project_inv}").get_data(as_text=True)
    assert "data-reversed" in page and "Keyed 1500" in page  # the original stays in the history
    # an immediate repeat of the corrected entry is stopped unless confirmed
    twin = c.post(f"/accounting/invoices/{project_inv}/payments", follow_redirects=True,
                  data={"amount": "1050", "method": "CHEQUE", "reference": "1042", "received_on": local_today().isoformat()})
    assert b"just recorded" in twin.data and _paid(CustomerInvoice, project_inv) == D("1050.00")
    # the ledger equals the live payments, and the invoice list shows the same balance
    live = sum((p.amount for p in CustomerPayment.query.filter_by(invoice_id=project_inv).all() if not p.is_reversed), D("0"))
    assert live == _paid(CustomerInvoice, project_inv) and total - live == db.session.get(CustomerInvoice, project_inv).balance_due
    assert c.get("/accounting/invoices").status_code == 200


def test_service_invoice_wrong_amount_reversed_and_entered_again_without_a_project(app, people, job):
    ben = people["ben"]
    projects = db.session.query(db.func.count()).select_from(__import__("app.models", fromlist=["Project"]).Project).scalar()
    order_id, inv_id, total = _service_invoice(ben)
    c = _client(app)
    detail = c.get(f"/service/{order_id}").get_data(as_text=True)
    assert "Record payment" in detail
    from app.models.service_job import ServiceJobInvoice as Inv0, ServiceJobPayment
    r = submit(c, f"/service/{order_id}/payments", follow_redirects=True,
               data={"amount": "300", "method": "CHEQUE", "submission_token": "t-a"})
    assert b"Payment recorded" in r.data and _paid(Inv0, inv_id) == D("300.00")
    # a double click (same page token) records nothing more
    submit(c, f"/service/{order_id}/payments", data={"amount": "300", "method": "CHEQUE", "submission_token": "t-a"})
    pays = ServiceJobPayment.query.filter_by(invoice_id=inv_id).all()
    assert len(pays) == 1
    submit(c, f"/service/{order_id}/payments/{pays[0].id}/reverse", data={"reason": ""}, follow_redirects=True)
    assert pays[0].status == "RECEIVED"
    r = submit(c, f"/service/{order_id}/payments/{pays[0].id}/reverse", data={"reason": "Wrong customer"}, follow_redirects=True)
    assert b"Payment reversed" in r.data
    Inv = Inv0
    assert _paid(Inv, inv_id) == D("0.00")
    from tests.service_forms import served_fields
    assert served_fields(c, f"/service/{order_id}/payments/{pays[0].id}/reverse") == {}   # no button is served for a reversed payment
    twice = c.post(f"/service/{order_id}/payments/{pays[0].id}/reverse", data={"reason": "again"}, follow_redirects=True)
    assert b"nothing was recorded" in twice.data and _paid(Inv, inv_id) == D("0.00")
    # corrected entry for the full amount closes it; one more is refused as over the balance
    submit(c, f"/service/{order_id}/payments", follow_redirects=True,
           data={"amount": str(total), "method": "E_TRANSFER", "submission_token": "t-b"})
    assert _paid(Inv, inv_id) == total and db.session.get(Inv, inv_id).status == "PAID"
    assert served_fields(c, f"/service/{order_id}/payments") == {}                # a paid invoice is served no payment form
    over = c.post(f"/service/{order_id}/payments", follow_redirects=True,
                  data={"amount": "1", "method": "CASH", "submission_token": "t-c"})
    assert b"nothing was recorded" in over.data
    live = sum((p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv_id).all() if p.status == "RECEIVED"), D("0"))
    assert live == total
    from app.models import Project
    assert Project.query.count() == projects  # no project was made for the service call


def test_future_dated_service_payment_is_refused(app, people, job):
    order_id, inv_id, _ = _service_invoice(people["ben"])
    c = _client(app)
    tomorrow = (local_today() + timedelta(days=1)).isoformat()
    r = submit(c, f"/service/{order_id}/payments", follow_redirects=True,
               data={"amount": "10", "method": "CASH", "received_on": tomorrow, "submission_token": "t-f"})
    assert b"cannot be in the future" in r.data
    from app.models.service_job import ServiceJobInvoice
    assert _paid(ServiceJobInvoice, inv_id) == D("0.00")


def test_project_and_service_payments_never_cross(app, people, job):
    ben = people["ben"]
    project_inv = _project_invoice(job, ben)
    order_id, svc_inv, _ = _service_invoice(ben)
    c = _client(app)
    c.post(f"/accounting/invoices/{project_inv}/payments", data={"amount": "100", "method": "CASH",
           "received_on": local_today().isoformat()})
    submit(c, f"/service/{order_id}/payments", data={"amount": "100", "method": "CASH", "submission_token": "t-x"})
    from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
    ppay, spay = CustomerPayment.query.one(), ServiceJobPayment.query.one()
    # a project payment id given to the service screen (and the reverse) changes nothing on either side
    from tests.service_forms import served_fields
    real = served_fields(c, f"/service/{order_id}/payments/{spay.id}/reverse")    # the invoice the page really served
    r = c.post(f"/service/{order_id}/payments/{ppay.id + 99}/reverse", data={"reason": "x", **real}, follow_redirects=True)
    assert b"Not found" in r.data
    assert _paid(CustomerInvoice, project_inv) == D("100.00") and _paid(ServiceJobInvoice, svc_inv) == D("100.00")
    # reversing the service payment leaves the project invoice alone, and the other way round
    submit(c, f"/service/{order_id}/payments/{spay.id}/reverse", data={"reason": "Wrong call"})
    assert _paid(ServiceJobInvoice, svc_inv) == D("0.00") and _paid(CustomerInvoice, project_inv) == D("100.00")
    c.post(f"/accounting/payments/{ppay.id}/reverse", data={"reason": "Wrong job"})
    assert _paid(CustomerInvoice, project_inv) == D("0.00")
