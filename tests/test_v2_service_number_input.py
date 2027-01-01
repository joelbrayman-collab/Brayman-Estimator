"""Typed numbers on the service screens are read one way or refused with the correction, and a refusal changes nothing.
"1,5" is not 15, "12,50" is not 1250, 0.001 is not zero and NaN is not a crash. Valid grouping ("1,500.00") and ordinary
decimals still work. Phone hours and quantity, the office invoice rate, payments, changes, flat rates and quote prices are
tested through the served screens, through approval, invoice, payment and profit. Synthetic and local. Zero skips."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
from decimal import Decimal as D

import pytest

from tests.service_forms import submit
from tests.test_v2_field_week_from_seed import (  # noqa: F401
    PHONE, _a_time_and_materials_call_ready_to_invoice, _approve_waiting_entries, _ok, _profit_text, _start_on_phone, _tech_id,
    _today_at, week)

ACCEPT = {"7": "7.00", "7.5": "7.50", ".5": "0.50", "0.50": "0.50", "12.25": "12.25", "1,500": "1500.00", "1,500.25": "1500.25",
          "12,345,678.9": "12345678.90", "1.250": "1.25", " 3 ": "3.00", "$1,500.5": "1500.50", "007": "7.00"}
REFUSE = ["1,5", "12,50", "1,50", "0,5", "1.5,0", "1,2345", ",5", "5,", "1,,500", "12,34.5", "0.001", "0.005", "1.2345", "NaN", "nan",
          "Infinity", "-Infinity", "sNaN", "1e3", "1E-3", "0x10", "1 500", "1_000", "١٢", "5-", "--5", "+5", "", "   ", ".", ",", "$", "1.", "abc",
          "1.5.2", "１５", "1,500,", "(5)", "5%", "12,50 "]


@pytest.mark.parametrize("typed,expect", sorted(ACCEPT.items()))
def test_a_valid_number_is_read_exactly(typed, expect):
    from app.services.money_input import parse_decimal
    assert parse_decimal(typed, "Amount", maximum=D("999999999"), currency=True) == D(expect)


@pytest.mark.parametrize("typed", REFUSE)
def test_an_ambiguous_or_unreadable_number_is_refused_with_the_correction(typed):
    from app.services.money_input import parse_decimal
    from app.services.service_work_orders import ServiceError
    with pytest.raises(ServiceError) as exc:
        parse_decimal(typed, "Hours", maximum=D("24"), currency=True)
    msg = str(exc.value)
    assert msg.startswith("Hours:") and ("number" in msg or "decimal" in msg or "above zero" in msg or "between" in msg), msg


def test_hours_sign_and_range_rules_are_kept():
    from app.services.money_input import parse_decimal
    from app.services.service_work_orders import ServiceError
    for bad in ("0", "0.00", "-1", "24.01", "25"):
        with pytest.raises(ServiceError):
            parse_decimal(bad, "Hours", maximum=D("24"))
    assert parse_decimal("24", "Hours", maximum=D("24")) == D("24.00")
    assert parse_decimal("-50", "Change", minimum=D("-1000000"), maximum=D("1000000"), allow_negative=True) == D("-50.00")
    with pytest.raises(ServiceError):
        parse_decimal("-1,5", "Change", minimum=D("-1000000"), maximum=D("1000000"), allow_negative=True)


def _counts(app):
    from app.models.service_job import ServiceJobChange, ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
    from app import db
    db.session.expire_all()
    return tuple(m.query.count() for m in (ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment, ServiceJobChange))


def _says(response, *needles):
    body = response.data.decode()
    return all(n in body for n in needles)


def test_phone_through_approval_invoice_payment_and_profit_with_every_bad_number_refused_without_a_trace(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    base = _counts(app)

    # the phone: hours
    for i, bad in enumerate(["1,5", "0.001", "NaN", "12,50", "Infinity", "1e1", "0", "-2", "25", ""]):
        r = tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, follow_redirects=True,
                      data={"hours": bad, "note": "x", "submission_token": f"bad-h-{i}"})
        assert r.status_code == 200, bad
        assert _counts(app) == base, f"hours {bad!r} left a trace"
    assert _says(tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, follow_redirects=True,
                           data={"hours": "1,5", "submission_token": "bad-h-x"}), "cannot be read as a number")
    # the phone: quantity
    for i, bad in enumerate(["1,5", "0.001", "NaN", "2,50", "-1", "0", "100001", "abc"]):
        r = tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, follow_redirects=True,
                      data={"description": "Copper elbow", "quantity": bad, "submission_token": f"bad-q-{i}"})
        assert r.status_code == 200, bad
        assert _counts(app) == base, f"quantity {bad!r} left a trace"
    # a refused entry can be corrected and retried with the same form token, and it saves what was typed
    _ok(tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"hours": "2", "note": "Replaced section", "submission_token": "bad-h-0"}))
    _ok(tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"description": "Copper elbow", "quantity": "2.00", "submission_token": "bad-q-0"}))
    rows = ServiceJobEntry.query.filter_by(work_order_id=oid).order_by(ServiceJobEntry.id).all()
    assert [(e.kind, e.hours, e.quantity) for e in rows] == [("TIME", D("2.00"), None), ("PART", None, D("2.00"))]
    _ok(tech.post(f"/field/service/{oid}/done", headers=PHONE))
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "FLAT_RATE", "flat_rate": "12,50", **_state(oid)}))                 # refused
    assert sj.sw.get(ORG, oid).pricing_mode is None
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **_state(oid)}))

    # office approval of the part: cost and price are numbers too
    page = _approve_waiting_entries(office, oid)
    assert page == 2
    db.session.expire_all()
    assert all(e.status == "APPROVED" for e in ServiceJobEntry.query.filter_by(work_order_id=oid))
    _ok(office.post(f"/service/{oid}/customer-approval", data={"approved_by": "Baker", **_state(oid)}))
    inv_base = _counts(app)

    # invoice: a decimal-comma rate must not become 1250/h
    for bad in ["12,50", "0.001", "NaN", "125,5", "0", "-5", "1e2", ""]:
        r = office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": bad, **_state(oid)}, follow_redirects=True)
        assert r.status_code == 200, bad
        assert _counts(app) == inv_base, f"rate {bad!r} invoiced"
    for bad in ["1,3", "NaN", "13.0001", "31", "-1"]:
        r = office.post(f"/service/{oid}/invoice", data={"tax_percent": bad, "bill_rate": "125", **_state(oid)}, follow_redirects=True)
        assert _counts(app) == inv_base, f"tax {bad!r} invoiced"
    assert _profit_text(office, oid) is None
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "125.00", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("280.00"), D("36.40"), D("316.40"))

    # payments: "1,50" is not 150, 0.001 must not reach the database
    pay_base = _counts(app)
    for bad in ["1,50", "0.001", "NaN", "316,40", "0", "-5", "1e2", "316.401", ""]:
        r = submit(office, f"/service/{oid}/payments", data={"amount": bad, "method": "CHEQUE", "submission_token": f"pb-{bad}"}, follow_redirects=True)
        assert r.status_code == 200, bad
        assert _counts(app) == pay_base, f"payment {bad!r} was posted"
        db.session.expire_all()
        assert ServiceJobInvoice.query.get(inv.id).amount_paid == D("0.00")
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "1.50", "method": "CHEQUE", "submission_token": "pg-1"}))
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "314.90", "method": "CHEQUE", "submission_token": "pg-2"}))
    db.session.expire_all()
    done = ServiceJobInvoice.query.get(inv.id)
    assert (done.status, done.amount_paid) == ("PAID", D("316.40"))
    assert sorted(p.amount for p in ServiceJobPayment.query.filter_by(invoice_id=inv.id)) == [D("1.50"), D("314.90")]

    money = sj.profit(ORG, oid)
    assert (money["state"], money["revenue"], money["labour_cost"], money["parts_cost"], money["profit"]) == ("OK", D("280.00"), D("62.40"), D("20.00"), D("197.60"))
    assert _profit_text(office, oid).startswith("Profit $197.60 on $280.00")


def test_changes_flat_rates_and_quote_prices_refuse_ambiguous_numbers(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobChange
    from app.services import quick_quotes as qq
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    from tests.test_v2_quote_recipient import _mk
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    _ok(office.post(f"/service/{oid}/pricing", data={"mode": "TIME_MATERIALS", **_state(oid)}))
    # changes
    for bad in ["12,50", "0.001", "NaN", "1e3", "-1,5", "0", "", "2,000,000"]:
        _ok(office.post(f"/service/{oid}/changes", data={"description": "Extra run", "amount": bad, "submission_token": f"c-{bad}"}))
        db.session.expire_all()
        assert ServiceJobChange.query.filter_by(work_order_id=oid).count() == 0, bad
    _ok(office.post(f"/service/{oid}/changes", data={"description": "Extra run", "amount": "1,250.50", "submission_token": "c-ok"}))
    _ok(office.post(f"/service/{oid}/changes", data={"description": "Credit", "amount": "-50", "submission_token": "c-cr"}))
    db.session.expire_all()
    assert sorted(c.amount for c in ServiceJobChange.query.filter_by(work_order_id=oid)) == [D("-50.00"), D("1250.50")]
    # flat rate
    for bad in ["12,50", "0.001", "NaN", "0", "-3"]:
        with pytest.raises(sw.ServiceError):
            sw.set_pricing(ORG, oid, user=_office(seed), mode="FLAT_RATE", flat_rate=bad)
    assert sw.get(ORG, oid).pricing_mode == "TIME_MATERIALS"
    sw.set_pricing(ORG, oid, user=_office(seed), mode="FLAT_RATE", flat_rate="1,250")
    assert sw.get(ORG, oid).flat_rate_amount == D("1250.00")
    # quote prices and quantities: a decimal comma must not become a hundred-fold price
    q, c, k = _mk(week, name="Number Co")
    user = _office(seed)
    for price, qty in [("12,50", "1"), ("0.001", "1"), ("NaN", "1"), ("100", "1,5"), ("100", "0.001"), ("100", "NaN"), ("-5", "1"), ("1e2", "1")]:
        with pytest.raises(sw.ServiceError):
            qq.edit(ORG, q.id, user=user, lines=[{"description": "Panel", "quantity": qty, "unit_price": price}])
        db.session.expire_all()
        assert [(str(l.unit_price), str(l.quantity)) for l in qq.get(ORG, q.id).lines] == [("100.00", "1.00")], (price, qty)
    qq.edit(ORG, q.id, user=user, lines=[{"description": "Panel", "quantity": "2", "unit_price": "1,250.50"}])
    assert [(l.unit_price, l.quantity) for l in qq.get(ORG, q.id).lines] == [(D("1250.50"), D("2.00"))]
    with pytest.raises(sw.ServiceError):
        qq.create(ORG, user=user, client_id=c.id, location_id=qq.get(ORG, q.id).location_id, summary="x", tax_percent="1,3",
                  lines=[{"description": "a", "quantity": "1", "unit_price": "1"}], submission_token="tax-bad")


def _office(seed):
    from app.models.user import User
    return User.query.filter_by(email=seed.OFFICE[0]).one()


def test_the_review_screen_cost_and_price_are_read_strictly(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    _ok(tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"description": "Elbow", "quantity": "2", "submission_token": "rv-1"}))
    part = ServiceJobEntry.query.filter_by(work_order_id=oid, kind="PART").one()
    for cost, price in [("10,50", "15"), ("10", "1,5"), ("0.001", "15"), ("NaN", "15"), ("10", "NaN"), ("-1", "15")]:
        _ok(office.post(f"/service/{oid}/entries/{part.id}/review", data={"decision": "approve", "unit_cost": cost, "unit_price": price}))
        db.session.expire_all()
        assert db.session.get(ServiceJobEntry, part.id).status == "SUBMITTED", (cost, price)
    _ok(office.post(f"/service/{oid}/entries/{part.id}/review", data={"decision": "approve", "unit_cost": "1,010.50", "unit_price": "1,500"}))
    db.session.expire_all()
    p = db.session.get(ServiceJobEntry, part.id)
    assert (p.status, p.unit_cost, p.unit_price) == ("APPROVED", D("1010.50"), D("1500.00"))
