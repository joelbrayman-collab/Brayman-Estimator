"""Time & Money uses live tasks, organization access and Accounting balances."""
from datetime import timedelta

import pytest
from flask import g

from app import db
from app.services import accounting, customer_payments
from app.services.local_time import local_today
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import OFFICE, CREW, ORG, app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def test_open_queue(app, people, job, monkeypatch):
    office = app.test_client()
    login_office_user(office, *OFFICE[:2])
    project, ben = job["project"], people["ben"]
    kwargs = dict(user=ben, proposal_id=job["proposal"].id)
    inv = accounting.create_invoice(ORG, project, **kwargs, kind="DEPOSIT", percent="30")
    inv.status = "SENT"
    inv.due_date = local_today() - timedelta(days=3)
    db.session.commit()
    customer_payments.record_payment(ORG, inv.id, user=ben, amount="1000", method="EFT")
    draft = accounting.create_invoice(ORG, project, **kwargs, kind="PROGRESS", percent="10")
    draft.due_date = local_today() - timedelta(days=20)
    db.session.commit()
    url = "/time-and-money"
    page = office.get(url + "?review=invoices").get_data(as_text=True)
    assert "1 overdue item" in page and "$2,988.23" in page
    assert page.index(inv.number) < page.index(draft.number)
    assert f'href="/accounting/invoices/{inv.id}"' in page
    assert draft.number not in office.get(url + "?review=time").get_data(as_text=True)
    assert inv.number not in office.get(url + "?review=receipts").get_data(as_text=True)
    assert inv.number in office.get(url + "?review=bad").get_data(as_text=True)
    customer_payments.record_payment(ORG, inv.id, user=ben, amount="2988.23", method="EFT")
    assert inv.number not in office.get(url).get_data(as_text=True)
    monkeypatch.setattr("app.presentation.time_and_money.has_office_financial_access", lambda *_: False)
    hidden = office.get(url + "?review=invoices").get_data(as_text=True)
    assert draft.number not in hidden and 'data-link-hub-item="accounting.invoices"' not in hidden
    g.pop("_login_user", None)
    crew = app.test_client()
    login_office_user(crew, *CREW[:2])
    response = crew.get(url)
    assert response.status_code in (302, 403)
    assert draft.number not in response.get_data(as_text=True)
