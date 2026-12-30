"""V2-095: construction closeout end to end on synthetic data: approved change order -> punch list -> close -> warranty register
-> handover PDF -> warranty callback becomes a service call. Company isolation and expiry rules included."""
from __future__ import annotations

from datetime import date

import pytest

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientLocation
from app.models.organization import Organization
from app.models.service_work_order import ServiceWorkOrder
from app.models.warranty import ProjectWarranty, WarrantyCallback
from app.services import warranty as W
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from app.services.project_operating_lifecycle import close_project
from app.services.project_punch_list import complete_punch_list_item, create_punch_list_item
from app.services.service_work_orders import ServiceError
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401


def _job(owner, *, site=True):
    c = Client(organization_id=ORG, name="Birch Dental")
    db.session.add(c)
    db.session.flush()
    loc = ClientLocation(organization_id=ORG, client_id=c.id, label="Clinic", is_service=True)
    db.session.add(loc)
    db.session.flush()
    p = Project(organization_id=ORG, name="Clinic fit-out", client_id=c.id, client_location_id=loc.id if site else None)
    db.session.add(p)
    db.session.commit()
    return p


def test_close_then_warranty_handover_and_callback_to_service_call(app):
    owner = _owner()
    p = _job(owner)
    item = create_punch_list_item(p, owner, description="Touch up paint", work_source_type="OTHER")
    with pytest.raises(Exception):
        close_project(p, owner)  # open punch needs explicit confirmation
    complete_punch_list_item(p, item.id, owner)
    close_project(p, owner)
    w = W.add_warranty(ORG, p.id, user=owner, kind="WORKMANSHIP", description="All finish carpentry", term_months=24,
                       starts_on=date(2026, 12, 1), terms="Excludes damage by tenants.", submission_token="w1")
    assert W.add_warranty(ORG, p.id, user=owner, kind="OTHER", description="x", term_months=1, starts_on=date(2026, 1, 1),
                          submission_token="w1").id == w.id
    assert w.expires_on == date(2028, 12, 1)
    assert W.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    short = W.add_warranty(ORG, p.id, user=owner, kind="EQUIPMENT", description="Boiler", provider="Acme Boilers",
                           term_months=6, starts_on=date(2025, 1, 15))
    assert W.status_of(short, date(2026, 12, 26)) == "EXPIRED" and W.status_of(w, date(2026, 12, 26)) == "ACTIVE"
    assert W.status_of(w, date(2028, 11, 1)) == "EXPIRES_SOON"

    h = W.handover(ORG, p.id)
    assert h["closed"] and h["open_punch"] == 0 and h["site"] == "Clinic" and len(h["warranties"]) == 2
    assert W.handover_pdf(ORG, p.id).startswith(b"%PDF")

    cb = W.log_callback(ORG, p.id, user=owner, description="Cabinet door sagging", warranty_id=w.id,
                        reported_on=date(2027, 3, 1), submission_token="cb1")
    assert W.log_callback(ORG, p.id, user=owner, description="again", submission_token="cb1").id == cb.id
    order = db.session.get(ServiceWorkOrder, cb.work_order_id)
    assert order.summary.startswith("Warranty: Cabinet door") and order.client_id == p.client_id and not cb.outside_warranty
    assert ServiceWorkOrder.query.count() == 1
    with pytest.raises(ServiceError, match="ended on"):
        W.log_callback(ORG, p.id, user=owner, description="Boiler noise", warranty_id=short.id, reported_on=date(2026, 12, 26))
    honoured = W.log_callback(ORG, p.id, user=owner, description="Boiler noise", warranty_id=short.id,
                              reported_on=date(2026, 12, 26), honour_expired=True)
    assert honoured.outside_warranty
    with pytest.raises(ServiceError, match="Say what was done"):
        W.resolve_callback(ORG, p.id, cb.id, user=owner, resolution="")
    W.resolve_callback(ORG, p.id, cb.id, user=owner, resolution="Re-hung and adjusted")
    with pytest.raises(ServiceError, match="already resolved"):
        W.resolve_callback(ORG, p.id, cb.id, user=owner, resolution="x")
    for bad in ({"term_months": "0"}, {"term_months": "abc"}, {"kind": "NOPE"}, {"description": " "}, {"starts_on": None}):
        args = dict(kind="OTHER", description="d", term_months=12, starts_on=date(2026, 1, 1)); args.update(bad)
        with pytest.raises(ServiceError):
            W.add_warranty(ORG, p.id, user=owner, **args)


def test_callback_needs_a_site_for_the_service_call_but_not_without_one(app):
    owner = _owner()
    p = _job(owner, site=False)
    with pytest.raises(ServiceError, match="customer site"):
        W.log_callback(ORG, p.id, user=owner, description="Leak")
    assert WarrantyCallback.query.count() == 0 and ServiceWorkOrder.query.count() == 0  # nothing half-made
    cb = W.log_callback(ORG, p.id, user=owner, description="Leak", open_service_call=False)
    assert cb.work_order_id is None and cb.outside_warranty


def test_other_company_cannot_see_or_change_the_register(app):
    owner = _owner()
    p = _job(owner)
    db.session.add(Organization(id="ORG-SYNTH-6", legal_name="Six Ltd", display_name="Six"))
    db.session.commit()
    for call in (lambda: W.add_warranty("ORG-SYNTH-6", p.id, user=owner, kind="OTHER", description="d", term_months=1, starts_on=date(2026, 1, 1)),
                 lambda: W.handover("ORG-SYNTH-6", p.id), lambda: W.log_callback("ORG-SYNTH-6", p.id, user=owner, description="x")):
        with pytest.raises(ServiceError):
            call()


def test_screens(app, client):
    owner = _owner()
    p = _job(owner)
    page = client.get(f"/projects/{p.id}/warranty")
    assert page.status_code == 200 and b"data-warranty-form" in page.data and b"data-handover-pdf" in page.data
    assert b'type="number" name="term_months" min="1" max="600" step="1"' in page.data
    r = client.post(f"/projects/{p.id}/warranty", data={"kind": "WORKMANSHIP", "description": "Framing", "term_months": "12",
                    "starts_on": "2026-12-01", "submission_token": "t"}, follow_redirects=True)
    assert b"Warranty recorded" in r.data and b"Framing" in r.data and b"2027-12-01" in r.data
    assert b"Say what" in client.post(f"/projects/{p.id}/warranty/callbacks", data={"description": ""}, follow_redirects=True).data
    r = client.post(f"/projects/{p.id}/warranty/callbacks", data={"description": "Squeaky floor", "reported_on": "2027-01-10",
                    "warranty_id": ProjectWarranty.query.one().id, "open_service_call": "1", "submission_token": "c"}, follow_redirects=True)
    assert b"Callback logged" in r.data and b"service call" in r.data
    assert client.get(f"/projects/{p.id}/warranty/handover.pdf").data.startswith(b"%PDF")
    assert b"data-hub-warranty" in client.get(f"/projects/{p.id}").data
    assert client.get("/projects/999999/warranty").status_code == 404


def test_future_warranty_is_not_active_or_due_for_reminders(app, client):
    from io import BytesIO
    from datetime import timedelta

    from pypdf import PdfReader
    from app.services.local_time import local_today

    owner = _owner()
    p = _job(owner)
    today = local_today()
    start = today + timedelta(days=2)
    w = W.add_warranty(ORG, p.id, user=owner, kind="WORKMANSHIP", description="Window seal",
                       term_months=1, starts_on=start)
    assert W.status_of(w, today) == "UPCOMING" and w not in W.expiring(ORG, today=today)
    assert W.status_of(w, start) == "EXPIRES_SOON" and w in W.expiring(ORG, today=start)
    assert W.status_of(w, w.expires_on) == "EXPIRES_SOON"
    assert W.status_of(w, w.expires_on + timedelta(days=1)) == "EXPIRED"
    assert "Starts later" in client.get(f"/projects/{p.id}/warranty").text
    pdf = client.get(f"/projects/{p.id}/warranty/handover.pdf")
    assert pdf.cache_control.no_store and pdf.headers["X-Content-Type-Options"] == "nosniff"
    assert "Starts later" in PdfReader(BytesIO(pdf.data)).pages[0].extract_text()
