"""Number bounds and change decisions on the service screens. A dollar sign is read only where money is typed (never in hours or
quantity); a 29-digit number is refused with a message, never a crash; every derived figure (a part line, labour, subtotal, HST,
total, quote line and quote total) must fit the stored Numeric(14,2) and is judged on exact values BEFORE anything is saved. A
refusal writes nothing and a corrected retry works. A change decision needs exactly one valid choice; two Office sessions racing
the same change form (duplicate Add, Approve against Decline) record one change and one decision, through invoice and profit.
Synthetic, local, FILE SQLite. Zero skips."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

from tests.service_forms import served_fields, current_state as _state
from tests.test_v2_field_week_from_seed import (  # noqa: F401
    PHONE, _a_time_and_materials_call_ready_to_invoice, _approve_waiting_entries, _login, _ok, _profit_text, _start_on_phone, _tech_id,
    _today_at, week)
from tests.test_v2_quote_customer_answer import _race

NINES = "9" * 29
CAP = "999999999999.99"


def _counts(app):
    from app import db
    from app.models.service_job import ServiceJobChange, ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return tuple(m.query.count() for m in (ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment, ServiceJobChange, ServiceWorkOrderEvent))


def _says(r, text):
    return text in r.data.decode()


def _office(seed):
    from app.models.user import User
    return User.query.filter_by(email=seed.OFFICE[0]).one()


# ----------------------------------------------------------------------------------------------------- dollar signs and 29 digits
def test_a_dollar_sign_is_not_hours_or_quantity_and_29_nines_are_refused_with_a_message_and_no_write(week):
    seed, out, app, office, tech, public = week
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    base = _counts(app)
    for i, bad in enumerate(["$2", "$ 2", "$2.00", NINES, NINES + ".99", "9" * 13, CAP, "99999999999999999999999999999999999"]):
        r = tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, follow_redirects=True,
                      data={"hours": bad, "note": "x", "submission_token": f"d-h-{i}"})
        assert r.status_code == 200, bad                      # a refusal on the page, never a server error
        assert _counts(app) == base, f"hours {bad!r} left a trace"
    for i, bad in enumerate(["$3", "$3.00", NINES, NINES + ".5", "9" * 13, CAP]):
        r = tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, follow_redirects=True,
                      data={"description": "Copper elbow", "quantity": bad, "submission_token": f"d-q-{i}"})
        assert r.status_code == 200, bad
        assert _counts(app) == base, f"quantity {bad!r} left a trace"
    r = tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, follow_redirects=True, data={"hours": "$2", "submission_token": "d-say"})
    assert _says(r, "cannot be read as a number") or _says(r, "not a money amount")
    # a corrected retry with the same form tokens saves what was typed
    _ok(tech.post(f"/field/service/{oid}/entry/time", headers=PHONE, data={"hours": "2", "note": "Section", "submission_token": "d-h-0"}))
    _ok(tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"description": "Copper elbow", "quantity": "3", "submission_token": "d-q-0"}))
    from app.models.service_job import ServiceJobEntry
    rows = ServiceJobEntry.query.filter_by(work_order_id=oid).order_by(ServiceJobEntry.id).all()
    assert [(e.kind, e.hours, e.quantity) for e in rows] == [("TIME", D("2.00"), None), ("PART", None, D("3.00"))]


def test_money_fields_still_take_a_dollar_sign_and_the_rate_and_payment_refuse_29_nines(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    base = _counts(app)
    for bad in [NINES, NINES + ".99", "9" * 13, "1" + "0" * 12, "$" + NINES]:
        r = office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": bad, **_state(oid)}, follow_redirects=True)
        assert r.status_code == 200, bad
        assert _counts(app) == base, f"rate {bad!r} invoiced"
    for bad in [NINES, "9" * 13, "$" + NINES]:
        r = office.post(f"/service/{oid}/invoice", data={"tax_percent": bad, "bill_rate": "100", **_state(oid)}, follow_redirects=True)
        assert r.status_code == 200 and _counts(app) == base, bad
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "$100.00", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (inv.subtotal, inv.total) == (D("230.00"), D("259.90"))
    pay_base = _counts(app)
    from tests.service_forms import submit
    for bad in [NINES, "9" * 13, "$" + NINES]:
        r = submit(office, f"/service/{oid}/payments", data={"amount": bad, "method": "CHEQUE", "submission_token": f"n-{len(bad)}"}, follow_redirects=True)
        assert r.status_code == 200 and _counts(app) == pay_base, bad
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "$259.90", "method": "CHEQUE", "submission_token": "n-ok"}))
    db.session.expire_all()
    assert ServiceJobInvoice.query.get(inv.id).amount_paid == D("259.90")


# ----------------------------------------------------------------------------------------------------- derived totals fit
def test_two_hours_at_the_largest_rate_is_refused_at_invoice_and_a_corrected_retry_works(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    base = _counts(app)
    r = office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": CAP, **_state(oid)}, follow_redirects=True)
    assert r.status_code == 200 and _says(r, "larger than can be stored")           # 2 h x 999,999,999,999.99 plus parts, a clear message
    assert _counts(app) == base and _profit_text(office, oid) is None
    # the subtotal fits but the HST pushes the total past the column: also refused, nothing is numbered or saved
    for rate in ("499999999984.00", "499999999984"):
        r = office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": rate, **_state(oid)}, follow_redirects=True)
        assert _says(r, "larger than can be stored") and _counts(app) == base, rate
    # and the preview the page shows for that rate never crashes
    assert office.get(f"/service/{oid}?bill_rate={CAP}").status_code in (200, 302)
    # corrected retry: the first number is the first number (nothing was consumed by the refusals)
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (inv.number, inv.subtotal, inv.tax_amount, inv.total) == ("SINV-0001", D("230.00"), D("29.90"), D("259.90"))
    assert sj.profit(ORG, oid)["revenue"] == D("230.00")


def test_a_part_price_whose_line_cannot_be_stored_is_refused_at_approval_and_stays_waiting(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobEntry
    oid = out["walk_in_id"]
    _ok(office.post(f"/service/{oid}/assign", data={"assign_to": str(_tech_id(app, seed)), "start": _today_at("11:00")}))
    _ok(_start_on_phone(tech, oid))
    _ok(tech.post(f"/field/service/{oid}/entry/part", headers=PHONE, data={"description": "Elbow", "quantity": "2", "submission_token": "bp-1"}))
    part = ServiceJobEntry.query.filter_by(work_order_id=oid, kind="PART").one()
    for cost, price in [("10", CAP), (CAP, "15"), ("10", NINES), ("10", "9" * 13), ("$" + NINES, "15")]:
        r = office.post(f"/service/{oid}/entries/{part.id}/review", data={"decision": "approve", "unit_cost": cost, "unit_price": price}, follow_redirects=True)
        assert r.status_code == 200
        db.session.expire_all()
        p = db.session.get(ServiceJobEntry, part.id)
        assert (p.status, p.unit_cost, p.unit_price) == ("SUBMITTED", None, None), (cost, price)
    _ok(office.post(f"/service/{oid}/entries/{part.id}/review", data={"decision": "approve", "unit_cost": "10", "unit_price": "15"}))
    db.session.expire_all()
    assert db.session.get(ServiceJobEntry, part.id).status == "APPROVED"


def test_quote_lines_subtotal_hst_and_total_must_fit_and_a_refusal_writes_no_quote(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.quick_quote import QuickQuote
    from app.services import quick_quotes as qq
    from app.services import service_work_orders as sw
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    from tests.test_v2_quote_recipient import _mk
    q, c, k = _mk(week, name="Bounds Co")
    user = _office(seed)
    n = QuickQuote.query.count()
    too_big = [
        ([{"description": "Panel", "quantity": "100000", "unit_price": "10000000"}], "13"),          # one line is 1e12
        ([{"description": "Panel", "quantity": "100000", "unit_price": "9999999"}], "13"),           # lines fit, the HST pushes the total past it
        ([{"description": "A", "quantity": "99999", "unit_price": "9999999"}, {"description": "B", "quantity": "99999", "unit_price": "9999999"}], "0"),
        ([{"description": "Panel", "quantity": "1", "unit_price": NINES}], "13"),
        ([{"description": "Panel", "quantity": NINES, "unit_price": "1"}], "13"),
    ]
    for i, (lines, pct) in enumerate(too_big):
        with pytest.raises(sw.ServiceError):
            qq.create(ORG, user=user, client_id=c.id, location_id=q.location_id, summary="Big", lines=lines, tax_percent=pct, submission_token=f"big-{i}")
        db.session.expire_all()
        assert QuickQuote.query.count() == n, i
    # an edit that cannot be stored changes nothing on the draft
    before = [(l.description, l.quantity, l.unit_price) for l in qq.get(ORG, q.id).lines]
    for i, (lines, _p) in enumerate(too_big):
        with pytest.raises(sw.ServiceError):
            qq.edit(ORG, q.id, user=user, lines=lines)
        db.session.expire_all()
        assert [(l.description, l.quantity, l.unit_price) for l in qq.get(ORG, q.id).lines] == before, i
    # a corrected retry with the same token makes the quote
    ok = qq.create(ORG, user=user, client_id=c.id, location_id=q.location_id, summary="Big", tax_percent="13",
                   lines=[{"description": "Panel", "quantity": "2", "unit_price": "1,250.50"}], submission_token="big-0")
    assert (qq.totals(ok)["subtotal"], qq.totals(ok)["total"]) == (D("2501.00"), D("2826.13"))
    # the screen says it plainly and does not crash
    r = office.post(f"/service/quotes/{ok.id}/edit", data={"line_description": ["Panel"], "line_quantity": ["100000"], "line_unit_price": ["10000000"]},
                    follow_redirects=True)
    assert r.status_code in (200, 400)


# ----------------------------------------------------------------------------------------------------- change decisions
def _call_with_a_change(week, amount="100.00", token="ch-1"):
    seed, out, app, office, tech, public = week
    from app.models.service_job import ServiceJobChange
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    _ok(office.post(f"/service/{oid}/changes", data={"description": "Extra run", "amount": amount, "submission_token": token}))
    from app import db
    db.session.expire_all()
    ch = ServiceJobChange.query.filter_by(work_order_id=oid).one()
    return oid, ch.id


def _change(cid):
    from app import db
    from app.models.service_job import ServiceJobChange
    db.session.expire_all()
    return db.session.get(ServiceJobChange, cid)


def _decisions(oid):
    from app import db
    from app.models.service_work_order import ServiceWorkOrderEvent
    db.session.expire_all()
    return [e.action for e in ServiceWorkOrderEvent.query.filter_by(work_order_id=oid).all() if e.action in ("change approved", "change declined")]


def test_a_change_decision_needs_exactly_one_valid_choice_and_a_refusal_changes_nothing(week):
    seed, out, app, office, tech, public = week
    oid, cid = _call_with_a_change(week)
    url = f"/service/{oid}/changes/{cid}/decide"
    base = _counts(app)
    bad = [
        {"decided_by": "Baker", "note": "x"},                                               # no decision at all
        {"decision": "", "decided_by": "Baker", "note": "x"},                                # blank
        {"decision": "maybe", "decided_by": "Baker", "note": "x"},                           # unknown
        {"decision": "APPROVE", "decided_by": "Baker", "note": "x"},                         # not exact
        {"decision": ["approve", "decline"], "decided_by": "Baker", "note": "no"},           # both: used to approve
        {"decision": ["decline", "approve"], "decided_by": "Baker", "note": "no"},
        {"decision": ["approve", "approve"], "decided_by": "Baker"},                         # repeated
        {"decision": "approve", "decided_by": ["Baker", "Someone"]},                         # repeated name
        {"decision": "decline", "decided_by": "Baker", "note": ["a", "b"]},
    ]
    for i, data in enumerate(bad):
        r = office.post(url, data=data, follow_redirects=True)
        assert r.status_code == 200 and _says(r, "Nothing was recorded"), i
        assert _change(cid).status == "PROPOSED" and _counts(app) == base, f"{data} changed something"
    # the one valid choice works, and a retry of it changes nothing more
    _ok(office.post(url, data={"decision": "approve", "decided_by": "Baker"}))
    assert _change(cid).status == "APPROVED" and _decisions(oid) == ["change approved"]
    again = office.post(url, data={"decision": "approve", "decided_by": "Baker"}, follow_redirects=True)
    assert _says(again, "already been answered") and _decisions(oid) == ["change approved"]
    late = office.post(url, data={"decision": "decline", "decided_by": "Baker", "note": "changed my mind"}, follow_redirects=True)
    assert _says(late, "already been answered") and _change(cid).status == "APPROVED" and _decisions(oid) == ["change approved"]


def test_an_approved_change_reaches_the_invoice_and_profit_once_and_a_declined_one_never_does(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice
    from app.services import service_job as sj
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    oid, cid = _call_with_a_change(week, amount="100.00")
    _ok(office.post(f"/service/{oid}/changes", data={"description": "Extra visit", "amount": "40.00", "submission_token": "ch-2"}))
    from app.models.service_job import ServiceJobChange
    other = [c for c in ServiceJobChange.query.filter_by(work_order_id=oid) if c.id != cid][0].id
    # an invoice cannot be made while a change waits
    r = office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", **_state(oid)}, follow_redirects=True)
    assert _says(r, "still waiting")
    _ok(office.post(f"/service/{oid}/changes/{cid}/decide", data={"decision": "approve", "decided_by": "Baker"}))
    _ok(office.post(f"/service/{oid}/changes/{cid}/decide", data={"decision": "approve", "decided_by": "Baker"}))              # a double tap
    _ok(office.post(f"/service/{oid}/changes/{other}/decide", data={"decision": "decline", "decided_by": "Baker", "note": "Not needed"}))
    assert _decisions(oid) == ["change approved", "change declined"]
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (inv.subtotal, inv.tax_amount, inv.total) == (D("330.00"), D("42.90"), D("372.90"))       # 2 h x 100 + 2 x 15 + the one approved change
    assert sj.profit(ORG, oid)["revenue"] == D("330.00")
    assert _profit_text(office, oid).startswith("Profit")
    # stale: a decision form for the call after it is invoiced is refused and the invoice is unchanged
    stale = office.post(f"/service/{oid}/changes/{other}/decide", data={"decision": "approve", "decided_by": "Baker"}, follow_redirects=True)
    assert _says(stale, "already been answered") or _says(stale, "already invoiced")
    db.session.expire_all()
    assert ServiceJobInvoice.query.filter_by(work_order_id=oid).one().total == D("372.90")


def _sessions(week, n):
    seed, out, app, *_ = week
    cs = [app.test_client() for _ in range(n)]
    for c in cs:
        _login(c, app, seed.OFFICE[0])
    return cs


@pytest.mark.parametrize("trial", range(3))
def test_two_sessions_adding_the_same_change_form_make_one_change_and_no_crash(week, trial):
    seed, out, app, office, tech, public = week
    from app.models.service_job import ServiceJobChange
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    a, b, c = _sessions(week, 3)
    data = {"description": "Extra run", "amount": "75.00", "submission_token": f"dup-{trial}"}           # one form, pressed in three windows
    results = _race([lambda x=x: x.post(f"/service/{oid}/changes", data=dict(data), follow_redirects=False).status_code for x in (a, b, c)])
    assert results == [302, 302, 302]                                                                    # no UNIQUE error, no 500
    from app import db
    db.session.expire_all()
    rows = ServiceJobChange.query.filter_by(work_order_id=oid).all()
    assert [(r.number, r.amount, r.status) for r in rows] == [(1, D("75.00"), "PROPOSED")]


@pytest.mark.parametrize("trial", range(3))
def test_simultaneous_approval_and_decline_of_one_change_record_exactly_one_decision(week, trial):
    seed, out, app, office, tech, public = week
    oid, cid = _call_with_a_change(week, token=f"race-{trial}")
    a, b = _sessions(week, 2)
    url = f"/service/{oid}/changes/{cid}/decide"
    results = _race([lambda: a.post(url, data={"decision": "approve", "decided_by": "Baker"}).status_code,
                     lambda: b.post(url, data={"decision": "decline", "decided_by": "Baker", "note": "No"}).status_code])
    assert results == [302, 302]
    ch = _change(cid)
    events = _decisions(oid)
    assert len(events) == 1 and ch.status in ("APPROVED", "DECLINED")                                    # never both events
    assert events == (["change approved"] if ch.status == "APPROVED" else ["change declined"])
    # the invoice and profit follow the one decision
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    from app import db
    from app.models.service_job import ServiceJobInvoice
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert inv.subtotal == (D("330.00") if ch.status == "APPROVED" else D("230.00"))


def test_void_is_refused_with_a_payment_standing_and_the_balance_cannot_be_overpaid_at_the_service(week):
    seed, out, app, office, tech, public = week
    from app import db
    from app.models.service_job import ServiceJobInvoice
    from app.services import service_job as sj
    from app.services import service_work_orders as sw
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
    from tests.service_forms import submit
    oid = _a_time_and_materials_call_ready_to_invoice(week)
    _ok(office.post(f"/service/{oid}/invoice", data={"tax_percent": "13", "bill_rate": "100", "billed_to_email": "bakery@synthetic.test", **_state(oid)}))
    _ok(submit(office, f"/service/{oid}/payments", data={"amount": "50.00", "method": "CHEQUE", "submission_token": "vp-1"}))
    user = _office(seed)
    assert served_fields(office, f"/service/{oid}/invoice/void") == {}                  # no Void button while a payment stands
    with pytest.raises(sw.ServiceError, match="Reverse the payments first"):
        sj.void_invoice(ORG, oid, user=user, reason="Wrong rate")
    with pytest.raises(sw.ServiceError, match="more than is owing"):
        sj.record_payment(ORG, oid, user=user, amount="259.90", method="CASH", submission_token="vp-2")
    db.session.expire_all()
    inv = ServiceJobInvoice.query.filter_by(work_order_id=oid).one()
    assert (inv.status, inv.amount_paid) != ("VOID", D("0.00")) and inv.amount_paid == D("50.00")
