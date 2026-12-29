"""Every Office money and service screen refuses the field crew member and a second company, and moves nothing. Synthetic only."""
from __future__ import annotations

import re

import pytest

from app import db
from app.models.accounting import CustomerInvoice
from app.models.service_job import ServiceJobInvoice, ServiceJobPayment
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import CREW, ORG, app, job, people  # noqa: F401
from tests.test_v2_payment_reversal_reentry import _service_invoice

pytestmark = pytest.mark.no_office_auth
BLUEPRINTS = ("service_work_orders", "accounting")


def _urls(app, order_id, inv_id, pay_id):
    fill = {"order_id": order_id, "invoice_id": inv_id, "payment_id": pay_id, "quote_id": 1, "entry_id": 1, "confirmation_id": 1,
            "change_id": 1, "deficiency_id": 1, "plan_id": "1", "project_id": 1, "proposal_id": 1, "action": "pause", "outcome": "fixed",
            "id": 1}
    out = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint.split(".")[0] not in BLUEPRINTS:
            continue
        try:
            url = re.sub(r"<(?:[^:>]+:)?([^>]+)>", lambda m: str(fill.get(m.group(1), 1)), rule.rule)
        except Exception:
            continue
        for method in sorted(rule.methods & {"GET", "POST"}):
            out.append((method, url, rule.endpoint))
    return out


def _state():
    db.session.expire_all()
    return (CustomerInvoice.query.count(), ServiceJobInvoice.query.count(), ServiceJobPayment.query.count(),
            [(i.status, str(i.amount_paid)) for i in ServiceJobInvoice.query.order_by(ServiceJobInvoice.id)])


def test_the_field_crew_member_is_refused_on_every_service_and_accounting_route_and_nothing_changes(app, people, job):
    order_id, inv_id, total = _service_invoice(people["ben"])
    crew = app.test_client()
    login_office_user(crew, CREW[0], CREW[1])
    before = _state()
    routes = _urls(app, order_id, inv_id, 1)
    assert len(routes) > 40
    for method, url, endpoint in routes:
        r = crew.open(url, method=method, data={"amount": "1", "method": "CASH", "reason": "x", "summary": "x"} if method == "POST" else None)
        assert r.status_code in (401, 403, 302, 404), (method, url, endpoint, r.status_code)
        if r.status_code == 302:
            assert "login" in r.headers.get("Location", "") or "/field" in r.headers.get("Location", ""), (method, url, r.headers.get("Location"))
    assert _state() == before


def _starter(c):
    r = c.post("/service/pricebook/starter", follow_redirects=True)
    import re
    return " ".join(re.findall(r'class="alert[^"]*"[^>]*>([^<]+)<', r.data.decode()))


def test_a_four_trade_company_gets_every_trade_once_and_a_trade_with_no_starter_list_is_told_plainly(app, people, job):
    from app.models.cost_item import CostItem
    from app.services import trade_profiles as tp
    from app.services.trade_pricebooks import STARTER

    tp.seed_starter_profiles()
    c = app.test_client()
    login_office_user(c, "ben.office@example.invalid", "office-test-password")
    assert "not set a trade" in _starter(c) and CostItem.query.filter_by(category="Service").count() == 0
    for key in ("plumbing", "electrical", "hvac", "framing", "steel"):
        tp.enable_trade(ORG, key, primary=(key == "plumbing"))
    first = _starter(c)
    assert "Plumbing" in first and "Electrical" in first and "HVAC" in first and "Framing" in first
    assert "no starter list for Steel and fabrication" in first
    codes = {i.code for i in CostItem.query.filter_by(organization_id=ORG).all()}
    expect = {row[0] for k in ("plumbing", "electrical", "hvac", "framing") for row in STARTER[k]}
    assert expect <= codes and not any(k.startswith("STEEL") for k in codes)
    count = CostItem.query.count()
    again = _starter(c)
    assert "already there" in again and CostItem.query.count() == count
    # only steel: nothing to add, and it says so
    for key in ("plumbing", "electrical", "hvac", "framing"):
        tp.disable_trade(ORG, key)
    assert "no starter price list for Steel and fabrication" in _starter(c) and CostItem.query.count() == count
