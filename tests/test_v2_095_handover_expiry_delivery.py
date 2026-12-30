"""V2-095: captured handover email and warranty expiry reminders, on synthetic data. Nothing is sent: the local/test transport
captures. A reminder goes once per warranty; a customer without an email is reported; another company sees nothing."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.transactional_message import TransactionalMessage
from app.services import warranty as W
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.project_operating_lifecycle import close_project
from app.services.service_work_orders import ServiceError
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401


def _job(name="Clinic", email="owner@customer.test", close=True, owner=None):
    c = Client(organization_id=ORG, name=name + " client", email=email)
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Main", is_service=True)
    db.session.add(loc)
    db.session.flush()
    p = Project(organization_id=ORG, name=name, client_id=c.id, client_location_id=loc.id)
    db.session.add(p)
    db.session.commit()
    if close:
        close_project(p, owner)
    return p


def test_handover_email_is_captured_with_pdf_and_needs_a_closed_job(app):
    owner = _owner()
    open_job = _job("Open job", close=False)
    with pytest.raises(ServiceError, match="Close the project"):
        W.send_handover(ORG, open_job.id, user=owner)
    p = _job("Closed job", owner=owner)
    W.add_warranty(ORG, p.id, user=owner, kind="WORKMANSHIP", description="Finish carpentry", term_months=12, starts_on=local_today())
    m = W.send_handover(ORG, p.id, user=owner)
    assert m.status == "LOCAL_CAPTURED" and m.to_email == "owner@customer.test" and m.related_type == "WARRANTY_HANDOVER"
    assert [x.id for x in W.handover_deliveries(p.id)] == [m.id]
    noemail = _job("No email", email="", owner=owner)
    with pytest.raises(ServiceError, match="no email address"):
        W.send_handover(ORG, noemail.id, user=owner)
    assert W.send_handover(ORG, noemail.id, user=owner, to="alt@customer.test").to_email == "alt@customer.test"


def test_expiry_reminders_once_each_and_report_missing_emails(app):
    owner = _owner()
    today = local_today()
    a = _job("A", owner=owner)
    b = _job("B", email="", owner=owner)
    far = _job("Far", owner=owner)
    wa = W.add_warranty(ORG, a.id, user=owner, kind="EQUIPMENT", description="Boiler", term_months=12,
                        starts_on=today - timedelta(days=330))
    wb = W.add_warranty(ORG, b.id, user=owner, kind="EQUIPMENT", description="Panel", term_months=12,
                        starts_on=today - timedelta(days=340))
    W.add_warranty(ORG, far.id, user=owner, kind="WORKMANSHIP", description="Far off", term_months=36, starts_on=today)
    assert {w.id for w in W.expiring(ORG)} == {wa.id, wb.id}
    first = W.send_expiry_reminders(ORG, user=owner)
    assert [w.id for w in first["sent"]] == [wa.id] and [w.id for w in first["no_email"]] == [wb.id]
    again = W.send_expiry_reminders(ORG, user=owner)
    assert again["sent"] == [] and [w.id for w in again["already"]] == [wa.id]
    msgs = TransactionalMessage.query.filter_by(related_type="WARRANTY_EXPIRY").all()
    assert len(msgs) == 1 and msgs[0].status == "LOCAL_CAPTURED" and msgs[0].to_email == "owner@customer.test"
    assert W.expiring(ORG, today=today + timedelta(days=400)) == []  # already ended: not "expiring"


def test_other_company_sees_no_warranties_and_pages_work(app, client):
    owner = _owner()
    p = _job("Mine", owner=owner)
    W.add_warranty(ORG, p.id, user=owner, kind="EQUIPMENT", description="Boiler", term_months=12,
                   starts_on=local_today() - timedelta(days=330))
    db.session.add(Organization(id="ORG-2", legal_name="Other", display_name="Other"))
    db.session.commit()
    assert W.expiring("ORG-2") == []
    with pytest.raises(ServiceError):
        W.send_handover("ORG-2", p.id, user=owner)
    from tests.auth_fixtures import create_user  # noqa: F401
    with client.session_transaction() as s:
        s["_user_id"] = str(owner.id)
        s["_fresh"] = True
    page = client.get("/projects/warranties/expiring")
    assert page.status_code == 200 and b"Boiler" in page.data and b"data-remind" in page.data
    r = client.post("/projects/warranties/expiring/remind", follow_redirects=True)
    assert r.status_code == 200 and b"New reminder records: 1" in r.data
    assert b"Captured, not sent" in r.data and b"Customer reminded" not in r.data
    reg = client.get(f"/projects/{p.id}/warranty")
    assert reg.status_code == 200 and b"data-handover-send" in reg.data


def test_failed_handover_does_not_claim_delivery(app, client, monkeypatch):
    from app.services.transactional_email import TransportResult

    class FailedTransport:
        def send(self, payload):
            return TransportResult(status="FAILED", provider="fake", error_code="TRANSPORT_ERROR")

    monkeypatch.setitem(app.config, "TRANSACTIONAL_EMAIL_TRANSPORT", FailedTransport())
    owner = _owner()
    p = _job("Delivery", owner=owner)
    with client.session_transaction() as session:
        session["_user_id"] = str(owner.id)
        session["_fresh"] = True
    url = f"/projects/{p.id}/warranty"
    assert 'value="owner@customer.test"' in client.get(url).text
    page = client.post(url + "/handover/send", follow_redirects=True)
    assert "Delivery unconfirmed" in page.text and "Handover emailed" not in page.text
    assert "TRANSPORT_ERROR" not in page.text
