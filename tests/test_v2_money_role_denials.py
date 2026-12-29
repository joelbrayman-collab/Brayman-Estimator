"""V2-006 F: a Field person, a supplier person and a PRO Desk person can read none of the money screens or press none of the
money buttons (change orders, service invoices and payments, quotes), and nothing changes. Synthetic training company only."""
from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from flask import g

from app import db
from app.models import Client, Project
from app.project_controls.models import ChangeOrder
from app.project_controls.services import create_change_order
from app.models.service_work_order import ServiceWorkOrder
from tests.test_field_crew_training import _client, app  # noqa: F401


def _post(c, url, data=None):
    g.pop("_login_user", None)
    return c.post(url, data=data or {}, follow_redirects=False)


def _get(c, url):
    g.pop("_login_user", None)
    return c.get(url, follow_redirects=False)


@pytest.fixture
def money(app):
    cl = Client(name="Denial Test Client")
    db.session.add(cl)
    db.session.flush()
    pr = Project(name="Denial Test Project", client_id=cl.id, organization_id="ORG-001") if "organization_id" in Project.__table__.c else Project(name="Denial Test Project", client_id=cl.id)
    db.session.add(pr)
    db.session.commit()
    co = create_change_order(project=pr, title="Denial CO", description="d", reason="r", requested_by="x", requested_date=date(2026, 12, 1),
                             markup_percent=0, tax_percent=None, notes="", status="Draft", organization_id=pr.organization_id)
    db.session.commit()
    return pr, co


READ = ["/project-controls/change-orders", "/project-controls/change-orders/{co}", "/project-controls/change-orders/{co}/pdf",
        "/service/receivables", "/service/quotes"]
WRITE = ["/project-controls/change-orders/new", "/project-controls/change-orders/{co}/status", "/project-controls/change-orders/{co}/items/new",
         "/project-controls/change-orders/{co}/approve-and-send", "/service/1/payments", "/service/1/invoice", "/service/1/invoice/void",
         "/service/1/closeout", "/service/1/changes/1/decide", "/service/quotes/new", "/service/quotes/1/accept", "/service/quotes/1/convert",
         "/service/receivables/1/remind"]


@pytest.mark.parametrize("who", ["kevin", "liam", "darcy", "pat"])
def test_field_supplier_and_desk_people_see_and_press_no_money(app, money, who):
    pr, co = money
    c = _client(app, who)
    before = (ChangeOrder.query.count(), ChangeOrder.query.get(co.id).status, ServiceWorkOrder.query.count())
    leaks = []
    for url in READ:
        r = _get(c, url.format(co=co.id))
        if r.status_code == 200:
            leaks.append(("GET", url, r.status_code))
    for url in WRITE:
        r = _post(c, url.format(co=co.id), {"project_id": pr.id, "title": "x", "status": "Approved", "amount": "1", "method": "CASH"})
        if r.status_code not in (302, 303, 401, 403, 404, 405):
            leaks.append(("POST", url, r.status_code))
        loc = r.headers.get("Location") or ""
        if r.status_code in (302, 303) and any(k in loc for k in ("/project-controls/change-orders/", "/service/", "/receivables")):
            leaks.append(("POST-redirect", url, loc))  # sent on to a money page instead of away from it
    assert not leaks, leaks
    assert (ChangeOrder.query.count(), ChangeOrder.query.get(co.id).status, ServiceWorkOrder.query.count()) == before


def test_the_owner_control_really_reaches_those_screens(app, money):
    pr, co = money
    c = _client(app, "ben")
    for url in READ:
        assert _get(c, url.format(co=co.id)).status_code == 200, url  # so the denials above are real, not 404s everywhere
