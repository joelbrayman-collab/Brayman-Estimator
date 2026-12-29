"""V2-085 holdback release: the Office releases a held amount on purpose, on the same invoice, and it then shows as due and ages.
Never automatic, one press once, correctable, one company, office roles only. Synthetic data."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as D

import pytest

from app import db
from app.models.accounting import AccountingEvent
from app.models.organization import Organization
from app.services import accounting as acc
from app.services import customer_payments as cp
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import CREW, OFFICE, app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth

STEPS = [{"label": "Deposit", "basis": "PERCENT", "value": 30},
         {"label": "Framing complete", "basis": "PERCENT", "value": 50, "holdback_percent": 10},
         {"label": "Final", "basis": "PERCENT", "value": 20, "holdback_percent": 10}]


def _held_invoice(people, job):
    ben = people["ben"]
    rows = cp.plan_schedule(ORG, job["project"], job["proposal"].id, STEPS, user=ben)
    dep = cp.invoice_milestone(ORG, job["project"], rows[0].id, user=ben)
    mid = cp.invoice_milestone(ORG, job["project"], rows[1].id, user=ben)
    for inv in (dep, mid):
        inv.status = "SENT"
    db.session.commit()
    return mid


def _events(inv):
    return [e.subject for e in AccountingEvent.query.filter_by(organization_id=ORG, record_key=inv.number).order_by(AccountingEvent.id)]


def test_release_makes_the_held_amount_due_and_aged_on_the_same_invoice_and_is_pressed_once(app, people, job):
    ben = people["ben"]
    mid = _held_invoice(people, job)
    assert mid.subtotal == D("5882.36") and cp.holdback_amount(ORG, mid) == D("588.24")
    pay = cp.due_now(ORG, mid)
    assert pay == mid.balance_due - D("588.24") == D("6058.83")  # the figures Codex saw in the browser
    cp.record_payment(ORG, mid.id, user=ben, amount=str(pay), method="E_TRANSFER")
    assert cp.due_now(ORG, mid) == D("0.00") and mid.balance_due == D("588.24")  # the screen the UAT saw
    mid.due_date = local_today() - timedelta(days=10)
    db.session.commit()
    assert all(r["invoice"].id != mid.id for r in cp.aging(ORG)["rows"])  # held: not owing yet

    out = cp.release_holdback(ORG, mid.id, user=ben, expect_held="588.24", expect_paid="%.2f" % mid.amount_paid, note="Framing accepted")
    assert out == {"released": D("588.24"), "replayed": False}
    assert cp.holdback_amount(ORG, mid) == D("0.00") and cp.due_now(ORG, mid) == D("588.24") and cp.holdback_released(ORG, mid)
    row = next(r for r in cp.aging(ORG)["rows"] if r["invoice"].id == mid.id)
    assert row["owing"] == D("588.24") and row["bucket"] == "D1_30"  # due, and aging with the rest of the same invoice
    assert mid.amount_paid == pay and mid.balance_due == D("588.24")  # no money moved: nothing was billed or paid by the release
    # a second press (double click, second tab): nothing more
    again = cp.release_holdback(ORG, mid.id, user=ben, expect_held="588.24")
    assert again["replayed"] is True and _events(mid).count(cp.RELEASED) == 1
    ev = cp.release_event(ORG, mid)
    assert ev.actor_name and ev.note == "Framing accepted" and ev.detail_json["amount"] == "588.24"
    # the rest is then paid in the ordinary way
    cp.record_payment(ORG, mid.id, user=ben, amount="588.24", method="CHEQUE", reference="chq 9")
    assert mid.status == "PAID" and cp.due_now(ORG, mid) == D("0.00")
    with pytest.raises(acc.AccountingError, match="outstanding invoice"):
        cp.undo_holdback_release(ORG, mid.id, user=ben, reason="stale")
    assert cp.holdback_released(ORG, mid)
    with pytest.raises(acc.AccountingError, match="sent invoice with a balance"):
        cp.release_holdback(ORG, mid.id, user=ben)


def test_a_release_can_be_undone_with_a_reason_and_done_again_and_the_history_keeps_both(app, people, job):
    ben = people["ben"]
    mid = _held_invoice(people, job)
    cp.record_payment(ORG, mid.id, user=ben, amount=str(cp.due_now(ORG, mid)), method="EFT")
    mid.due_date = local_today() - timedelta(days=40)
    db.session.commit()
    cp.release_holdback(ORG, mid.id, user=ben)
    assert cp.aging(ORG)["buckets"]["D31_60"] == D("588.24")
    with pytest.raises(acc.AccountingError, match="Say why"):
        cp.undo_holdback_release(ORG, mid.id, user=ben, reason=" ")
    cp.undo_holdback_release(ORG, mid.id, user=ben, reason="Released by mistake")
    assert cp.holdback_amount(ORG, mid) == D("588.24") and cp.due_now(ORG, mid) == D("0.00") and not cp.holdback_released(ORG, mid)
    assert cp.aging(ORG)["buckets"]["D31_60"] == D("0.00")
    with pytest.raises(acc.AccountingError, match="nothing to undo"):
        cp.undo_holdback_release(ORG, mid.id, user=ben, reason="again")
    assert cp.release_holdback(ORG, mid.id, user=ben)["replayed"] is False  # releasing again after a correction works
    assert _events(mid).count(cp.RELEASED) == 2 and _events(mid).count(cp.RELEASE_UNDONE) == 1


def test_refusals_a_stale_page_no_holdback_a_draft_a_void_and_another_company(app, people, job):
    ben = people["ben"]
    mid = _held_invoice(people, job)
    with pytest.raises(acc.AccountingError, match="Nothing was released"):
        cp.release_holdback(ORG, mid.id, user=ben, expect_held="500.00")  # the page showed another amount
    cp.record_payment(ORG, mid.id, user=ben, amount="100.00", method="CASH")
    with pytest.raises(acc.AccountingError, match="Payments on this invoice changed"):
        cp.release_holdback(ORG, mid.id, user=ben, expect_held="588.24", expect_paid="0.00")  # a payment since the page was drawn
    assert not cp.holdback_released(ORG, mid) and cp.RELEASED not in _events(mid)
    dep = next(i for i in acc.invoices(ORG) if i.id != mid.id)  # the deposit has no holdback
    with pytest.raises(acc.AccountingError, match="no holdback"):
        cp.release_holdback(ORG, dep.id, user=ben)
    other = Organization(id="ORG-OTHER", legal_name="Other Co (synthetic)", display_name="Other Co (synthetic)")
    db.session.add(other)
    db.session.commit()
    with pytest.raises(acc.AccountingError, match="Not found"):
        cp.release_holdback("ORG-OTHER", mid.id, user=ben)
    with pytest.raises(acc.AccountingError, match="Not found"):
        cp.undo_holdback_release("ORG-OTHER", mid.id, user=ben, reason="x")
    mid.status = "VOID"
    db.session.commit()
    with pytest.raises(acc.AccountingError, match="sent invoice"):
        cp.release_holdback(ORG, mid.id, user=ben)


def test_the_invoice_screen_shows_a_release_button_once_and_only_office_may_press_it(app, people, job):
    ben = people["ben"]
    mid = _held_invoice(people, job)
    cp.record_payment(ORG, mid.id, user=ben, amount=str(cp.due_now(ORG, mid)), method="EFT")
    office = app.test_client()
    assert login_office_user(office, OFFICE[0], OFFICE[1]).status_code == 302
    page = office.get(f"/accounting/invoices/{mid.id}")
    assert b"Release holdback" in page.data and b"data-release-holdback" in page.data and b"never releases by itself" in page.data
    assert b"Undo release" not in page.data
    from flask import g
    g.pop("_login_user", None)  # the tests share one app context; forget the office sign-in
    crew = app.test_client()
    assert login_office_user(crew, CREW[0], CREW[1]).status_code == 302
    for url in (f"/accounting/invoices/{mid.id}/holdback/release", f"/accounting/invoices/{mid.id}/holdback/undo"):
        g.pop("_login_user", None)
        denied = crew.post(url, data={"reason": "x", "expect_held": "588.24"})
        assert denied.status_code in (302, 403)
        if denied.status_code == 302:
            assert denied.headers["Location"].endswith("/field/today")  # sent back to the Field, not to the invoice
    assert not cp.holdback_released(ORG, mid) and _events(mid).count(cp.RELEASE_UNDONE) == 0  # the field-only user did nothing
    g.pop("_login_user", None)
    form = {"expect_event": "0", "expect_held": "588.24", "expect_paid": "%.2f" % mid.amount_paid, "note": ""}
    first = office.post(f"/accounting/invoices/{mid.id}/holdback/release", data=form, follow_redirects=True)
    assert b"Holdback released. It is now due." in first.data and b"Undo release" in first.data and b"Holdback released" in first.data
    second = office.post(f"/accounting/invoices/{mid.id}/holdback/release", data=form, follow_redirects=True)
    assert b"already released" in second.data and _events(mid).count(cp.RELEASED) == 1
    assert b"Release holdback" not in second.data
    bad = office.post(f"/accounting/invoices/{mid.id}/holdback/undo", data={"reason": ""}, follow_redirects=True)
    assert b"Say why" in bad.data and cp.holdback_released(ORG, mid)
    undo = {"reason": "Wrong invoice", "expect_event": str(cp.release_event(ORG, mid).id), "expect_paid": form["expect_paid"]}
    ok = office.post(f"/accounting/invoices/{mid.id}/holdback/undo", data=undo, follow_redirects=True)
    assert b"held again" in ok.data and not cp.holdback_released(ORG, mid)
    office.post(f"/accounting/invoices/{mid.id}/holdback/release", data=form)
    assert not cp.holdback_released(ORG, mid)
    form["expect_event"] = str(cp.release_event(ORG, mid).id)
    office.post(f"/accounting/invoices/{mid.id}/holdback/release", data=form)
    assert cp.holdback_released(ORG, mid)
    office.post(f"/accounting/invoices/{mid.id}/holdback/undo", data=undo)
    assert cp.holdback_released(ORG, mid)
    assert office.post(f"/accounting/invoices/{mid.id}/holdback/explode", data={}).status_code == 404
    assert office.post("/accounting/invoices/99999/holdback/release", data={}).status_code == 404
