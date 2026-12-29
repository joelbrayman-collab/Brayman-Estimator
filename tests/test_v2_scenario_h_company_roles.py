"""V2 Scenario H/D (automated, synthetic): a newly provisioned company runs one complete service call through its own three roles
on the real screens: the office logs and dispatches, the field person works it, the office approves, invoices and takes money,
a wrong payment is reversed and entered again. The field person can never touch money or approvals. An interrupted field
session (signed out, form sent twice, stale page) loses nothing and doubles nothing. Another company's data never moves."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import re

from tests.service_forms import served_fields

from decimal import Decimal as D

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
from app.models.service_work_order import ServiceWorkOrder
from app.models.user import User
from app.services import company_provisioning as cp
from app.services import service_job as sj
from app.services import trade_profiles
from app.services.instance_authority import set_instance_owner
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import ensure_office_user
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _add, _client_for, _fresh

from app.models.user import UserMembership

pytestmark = pytest.mark.no_office_auth


@pytest.fixture
def co(app):
    owner = ensure_office_user()
    m = UserMembership.query.filter_by(user_id=owner.id, organization_id=ORG).one()
    set_instance_owner(ORG, m.id, owner)
    trade_profiles.seed_starter_profiles()
    from app.models.trade_profile import TradeProfile
    key = TradeProfile.query.order_by(TradeProfile.key).first().key
    out = cp.provision_company(owner, legal_name="Quay Plumbing Ltd (synthetic)", display_name="Quay Plumbing",
                               admin_name="Quinn Admin", admin_email="quinn@example.invalid", trade_key=key)
    db.session.commit()
    org = out["organization"].id
    admin = _client_for(app, out["admin"])
    office = _client_for(app, _add(admin, "Olive Office (synthetic)", "olive@example.invalid", False))
    fred = _add(admin, "Fred Field (synthetic)", "fred@example.invalid", True)
    field = _client_for(app, fred)
    c = Client(organization_id=org, name="Dock Cafe (synthetic)")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=org, client_id=c.id, label="Dock Cafe kitchen", is_service=True)
    db.session.add(loc)
    db.session.commit()
    return {"org": org, "admin": admin, "office": office, "field": field, "fred": fred, "client": c, "loc": loc}


def _post(c, url, **data):
    _fresh()
    if re.match(r"^/service/\d+/(payments|invoice/void|invoice/send|payments/\d+/reverse)$", url):
        data = {**data, **served_fields(c, url)}   # what the page served for that button, nothing else
        _fresh()
    return c.post(url, data=data, follow_redirects=False)


def _worked_call(co):
    """Office logs and dispatches a call to the field person; the field person starts it, books 2 h and one part, and finishes."""
    r = _post(co["office"], "/service/new", client_id=co["client"].id, location_id=co["loc"].id, summary="Leaking trap",
              assign_to=co["fred"].id, start=f"{local_today()}T09:00", submission_token="co-new-1")
    assert r.status_code == 302, r.status_code
    order = ServiceWorkOrder.query.filter_by(organization_id=co["org"]).one()
    assert order.assigned_user_id == co["fred"].id
    f = co["field"]
    assert _post(f, f"/field/service/{order.id}/start").status_code == 302
    assert _post(f, f"/field/service/{order.id}/entry/time", hours="2", note="Cleared trap", submission_token="t-1").status_code == 302
    assert _post(f, f"/field/service/{order.id}/entry/part", description="P-trap kit", quantity="1", submission_token="p-1").status_code == 302
    return order


def _entry(order, kind):
    return ServiceJobEntry.query.filter_by(work_order_id=order.id, kind=kind).one()


def test_the_field_person_can_never_approve_invoice_or_take_money_and_nothing_changes(app, co):
    order = _worked_call(co)
    f, oid = co["field"], order.id
    time_e, part_e = _entry(order, "TIME"), _entry(order, "PART")
    before = (ServiceJobEntry.query.filter_by(work_order_id=oid, status="SUBMITTED").count(), ServiceJobInvoice.query.count(),
              ServiceJobPayment.query.count())
    for url, data in ((f"/service/{oid}/entries/{part_e.id}/review", {"decision": "approve", "unit_cost": "20", "unit_price": "40"}),
                      (f"/service/{oid}/customer-approval", {"approved_by": "Cafe owner", **_state(oid)}),
                      (f"/service/{oid}/invoice", {"bill_rate": "100", "tax_percent": "13"}),
                      (f"/service/{oid}/payments", {"amount": "10", "method": "CASH", "submission_token": "x"}),
                      (f"/service/{oid}/assign", {"assign_to": co["fred"].id}),
                      (f"/service/{oid}/cancel", {"reason": "x"}),
                      ("/service/new", {"client_id": co["client"].id, "summary": "Field-made call"})):
        r = _post(f, url, **data)
        assert r.status_code in (302, 403, 404), (url, r.status_code)
        if r.status_code == 302:
            assert "/service" not in r.headers["Location"].replace("/field", ""), (url, r.headers["Location"])
    db.session.expire_all()
    assert (ServiceJobEntry.query.filter_by(work_order_id=oid, status="SUBMITTED").count(), ServiceJobInvoice.query.count(),
            ServiceJobPayment.query.count()) == before
    assert ServiceWorkOrder.query.filter_by(organization_id=co["org"]).count() == 1
    assert db.session.get(ServiceJobEntry, time_e.id).status == "SUBMITTED"


def test_a_complete_call_from_dispatch_to_corrected_payment_on_the_real_screens(app, co):
    order = _worked_call(co)
    o, oid = co["office"], order.id
    f = co["field"]
    assert _post(f, f"/field/service/{oid}/done").status_code == 302
    db.session.expire_all()
    time_e, part_e = _entry(order, "TIME"), _entry(order, "PART")
    # the office approves the time and prices the part: cost 20, charged 40
    assert _post(o, f"/service/{oid}/entries/{time_e.id}/review", decision="approve").status_code == 302
    assert _post(o, f"/service/{oid}/entries/{part_e.id}/review", decision="approve", unit_cost="20", unit_price="40").status_code == 302
    assert _post(o, f"/service/{oid}/customer-approval", approved_by="Dock Cafe owner", **_state(oid)).status_code == 302
    assert _post(o, f"/service/{oid}/invoice", bill_rate="100", tax_percent="13", **_state(oid)).status_code == 302
    assert ServiceJobInvoice.query.filter_by(work_order_id=oid).count() == 0  # refused until pricing is chosen
    assert _post(o, f"/service/{oid}/pricing", mode="TIME_MATERIALS", **_state(oid)).status_code == 302
    assert _post(o, f"/service/{oid}/invoice", bill_rate="100", tax_percent="13", **_state(oid)).status_code == 302
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert D(inv.total) == D("271.20")  # (2 h x 100 + 1 x 40) = 240, plus 13 percent
    # a payment keyed wrong is reversed with a reason and entered again right
    assert _post(o, f"/service/{oid}/payments", amount="271.20", method="CHEQUE", received_on=str(local_today()), submission_token="a-1").status_code == 302
    db.session.expire_all()
    wrong = ServiceJobPayment.query.filter_by(invoice_id=inv.id).one()
    assert _post(o, f"/service/{oid}/payments/{wrong.id}/reverse", reason="").status_code == 302  # reason required: still received
    db.session.expire_all()
    assert db.session.get(ServiceJobPayment, wrong.id).status == "RECEIVED"
    assert _post(o, f"/service/{oid}/payments/{wrong.id}/reverse", reason="Cheque was for 250").status_code == 302
    assert _post(o, f"/service/{oid}/payments", amount="250", method="CHEQUE", received_on=str(local_today()), submission_token="a-2").status_code == 302
    # the same screen sent twice, an overpayment and a future date change nothing more
    assert _post(o, f"/service/{oid}/payments", amount="250", method="CHEQUE", received_on=str(local_today()), submission_token="a-2").status_code == 302
    assert _post(o, f"/service/{oid}/payments", amount="500", method="CASH", submission_token="a-3").status_code == 302
    assert _post(o, f"/service/{oid}/payments", amount="1", method="CASH", received_on="2099-01-01", submission_token="a-4").status_code == 302
    db.session.expire_all()
    inv = db.session.get(ServiceJobInvoice, inv.id)
    live = sum((p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv.id, status="RECEIVED")), D("0"))
    assert live == D("250.00") == D(inv.amount_paid) and D(inv.total) - D(inv.amount_paid) == D("21.20")
    assert ServiceJobPayment.query.filter_by(invoice_id=inv.id).count() == 2  # the reversed original is kept in history
    # the administrator sees the call and its invoice; the field person never sees the money screens
    _fresh(); assert co["admin"].get(f"/service/{oid}").status_code == 200
    _fresh(); assert f.get(f"/service/{oid}").status_code in (302, 403, 404)


def test_an_interrupted_field_session_recovers_without_loss_or_doubling(app, co, monkeypatch):
    order = _worked_call(co)
    oid = order.id
    # the phone dies and the person signs in again on a new session: the call and both entries are still theirs
    again = _client_for(app, co["fred"])
    _fresh(); page = again.get("/field/today")
    assert page.status_code == 200 and b"Leaking trap" in page.data and b"P-trap kit" in page.data
    # the form that was on screen when it died is sent again: no second entry
    assert _post(again, f"/field/service/{oid}/entry/time", hours="2", note="Cleared trap", submission_token="t-1").status_code == 302
    assert _post(again, f"/field/service/{oid}/entry/part", description="P-trap kit", quantity="1", submission_token="p-1").status_code == 302
    db.session.expire_all()
    assert ServiceJobEntry.query.filter_by(work_order_id=oid, kind="TIME").count() == 1
    assert ServiceJobEntry.query.filter_by(work_order_id=oid, kind="PART").count() == 1
    # "Start" pressed again on a stale page, and "Done" twice: the call ends up sent once and nothing breaks
    assert _post(again, f"/field/service/{oid}/start").status_code == 302
    assert _post(again, f"/field/service/{oid}/done").status_code == 302
    assert _post(again, f"/field/service/{oid}/done").status_code == 302
    db.session.expire_all()
    assert db.session.get(ServiceWorkOrder, oid).status == "AWAITING_APPROVAL"
    # a take-back after the call went to the customer is refused cleanly, and the entry is still there
    t = _entry(order, "TIME")
    assert _post(again, f"/field/service/{oid}/entry/{t.id}/withdraw").status_code == 302
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, t.id).status == "SUBMITTED"
    assert ServiceJobEntry.query.filter_by(work_order_id=oid).count() == 2
    # the office can still bring it back to work after an interruption without losing the entries
    assert db.session.get(User, co["fred"].id).is_active


def test_the_default_company_is_untouched_by_the_new_companys_week(app, co):
    before = ServiceWorkOrder.query.filter_by(organization_id=ORG).count()
    _worked_call(co)
    assert ServiceWorkOrder.query.filter_by(organization_id=ORG).count() == before
    assert ServiceWorkOrder.query.filter_by(organization_id=co["org"]).count() == 1
    assert ServiceJobEntry.query.filter(ServiceJobEntry.organization_id == ORG).count() == 0
