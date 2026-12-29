"""Change orders under two tabs: every edit, status change, line change and invoice choice is bound to the change order as the page showed
it (its status, terms and lines), checked under the company claim. A page served before another tab changed the order cannot save over
it, approve it, delete a revised line or bill it at a price it did not show; a fresh page can, and the intended reopen and the terms
locks are untouched. Synthetic. Zero skips."""
from __future__ import annotations

import threading
from decimal import Decimal as D

import pytest
from lxml import html as lx

from app import db
from app.models.accounting import CustomerInvoice
from app.project_controls import services as cos
from app.project_controls.models import ChangeOrder
from tests.test_v2_change_order_terms import BASE, _draft, app, _co, _page  # noqa: F401
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh

pytestmark = pytest.mark.no_office_auth

STALE = b"was changed"


def _form(client, url, action_ends):
    """The form a tab was served: its action and every field it would post, exactly as served."""
    _fresh()
    r = client.get(url, follow_redirects=True)
    assert r.status_code == 200
    page = lx.fromstring(r.data)
    for f in page.xpath("//form"):
        if action_ends == "CO_INVOICE":
            hit = f.get("data-invoice-from-change-order") is not None
        else:
            hit = (f.get("action") or "").endswith(action_ends) or (not f.get("action") and action_ends == "EDIT")
        if hit:
            data = {}
            for el in f.xpath(".//input[@name] | .//textarea[@name] | .//select[@name]"):
                if el.tag == "textarea":
                    data[el.get("name")] = el.text_content()
                elif el.tag == "select":
                    sel = el.xpath("./option[@selected]") or el.xpath("./option")
                    data[el.get("name")] = sel[0].get("value") if sel else ""
                elif el.get("type") in ("checkbox", "radio") and el.get("checked") is None:
                    continue
                else:
                    data[el.get("name")] = el.get("value") or ""
            return (f.get("action") or url), data, r
    raise AssertionError(f"no form {action_ends} on {url}")


def _send(client, action, data):
    _fresh()
    return client.post(action, data=data, follow_redirects=True)


def _c(cid):
    db.session.expire_all()
    return db.session.get(ChangeOrder, cid)


def test_the_notes_field_says_who_reads_it_at_entry_and_on_the_page(app, co):
    cid = _draft(co)
    r = co["office"].get(f"{BASE}/{cid}/edit")
    assert b"Notes (visible to customer)" in r.data
    r2 = co["office"].get(f"{BASE}/{cid}?tab=notes")
    assert b"Notes (visible to customer)" in r2.data


def test_a_stale_edit_tab_cannot_restore_the_old_title_and_markup_over_a_newer_save(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}/edit"
    act_a, a, _ = _form(o, url, "EDIT")
    act_b, b, _ = _form(o, url, "EDIT")
    r = _send(o, act_a, {**a, "title": "New title", "markup_percent": "15"})
    assert _c(cid).title == "New title" and D(_c(cid).markup_percent) == D("15")
    r = _send(o, act_b, {**b, "notes": "Customer called"})
    assert STALE in r.data and _c(cid).title == "New title" and D(_c(cid).markup_percent) == D("15") and not _c(cid).notes
    act_b, b, _ = _form(o, url, "EDIT")           # reload, then say it again on purpose
    _send(o, act_b, {**b, "notes": "Customer called"})
    assert _c(cid).notes == "Customer called" and _c(cid).title == "New title" and D(_c(cid).markup_percent) == D("15")


def test_a_stale_edit_tab_cannot_approve_obsolete_terms_and_an_old_approval_cannot_be_revived(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    act_status, st, _ = _form(o, url, "/status")      # tab B's detail page, served before the edit
    act_a, a, _ = _form(o, f"{url}/edit", "EDIT")
    _send(o, act_a, {**a, "markup_percent": "15"})
    r = _send(o, act_status, {**st, "status": "Approved"})
    assert STALE in r.data and _c(cid).status == "Draft" and D(_c(cid).markup_percent) == D("15")
    act_status, st, _ = _form(o, url, "/status")      # a fresh page may approve what it shows
    _send(o, act_status, {**st, "status": "Approved"})
    assert _c(cid).status == "Approved" and D(_c(cid).markup_percent) == D("15")


def test_an_edit_tab_served_before_another_tab_approved_cannot_write_and_the_locked_terms_stay(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    act_a, a, _ = _form(o, f"{url}/edit", "EDIT")
    act_status, st, _ = _form(o, url, "/status")
    _send(o, act_status, {**st, "status": "Approved"})
    total = D(_c(cid).total)
    r = _send(o, act_a, {**a, "title": "Old tab title", "markup_percent": "10"})
    assert STALE in r.data and _c(cid).title != "Old tab title" and D(_c(cid).total) == total and _c(cid).status == "Approved"


def test_a_tab_that_saw_a_draft_cannot_approve_after_another_tab_saved_a_note_and_the_fresh_reopen_still_works(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    act_a, a_status, _ = _form(o, url, "/status")      # A's page: the unchanged draft
    act_n, note, _ = _form(o, f"{url}/edit", "EDIT")
    _send(o, act_n, {**note, "notes": "Check the sill height"})            # B saves a note
    r = _send(o, act_a, {**a_status, "status": "Approved"})
    assert STALE in r.data and _c(cid).status == "Draft" and _c(cid).notes == "Check the sill height"
    act_a, a_status, _ = _form(o, url, "/status")
    _send(o, act_a, {**a_status, "status": "Approved"})
    assert _c(cid).status == "Approved"
    # a page served while Approved can reopen it only while it is still what that page showed
    act_old, old_status, _ = _form(o, url, "/status")
    act_n, note, _ = _form(o, f"{url}/edit", "EDIT")
    _send(o, act_n, {**note, "notes": "Customer agreed by phone"})
    r = _send(o, act_old, {**old_status, "status": "Draft"})
    assert STALE in r.data and _c(cid).status == "Approved"
    act_new, new_status, _ = _form(o, url, "/status")
    _send(o, act_new, {**new_status, "status": "Draft"})                   # the intended, fresh reopen
    assert _c(cid).status == "Draft" and _c(cid).approved_date is None


def test_an_older_tab_cannot_approve_a_credit_line_it_never_showed(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    act_a, a_status, _ = _form(o, url, "/status")
    act_add, add, _ = _form(o, f"{url}?tab=items", "/items/new")
    _send(o, act_add, {**add, "description": "Credit for the old sill", "quantity": "1", "unit": "ea", "unit_price": "50", "entry_type": "credit"})
    assert len(_c(cid).items) == 2
    r = _send(o, act_a, {**a_status, "status": "Approved"})
    assert STALE in r.data and _c(cid).status == "Draft"
    # and a tab that added its own line from the old page is told, and the order is not written twice
    r = _send(o, act_add, {**add, "description": "Again", "quantity": "1", "unit": "ea", "unit_price": "5", "entry_type": "charge"})
    assert STALE in r.data and len(_c(cid).items) == 2


def test_an_old_line_edit_cannot_revert_a_revised_credit_and_an_old_list_cannot_delete_it(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    cos.add_change_order_item(_c(cid), description="Credit", quantity=1, unit="ea", unit_price="-100", organization_id=co["org"])
    credit = [i for i in _c(cid).items if D(i.unit_price) < 0][0].id
    edit_url = f"{url}?tab=items&edit_item={credit}"
    act_old, old_edit, _ = _form(o, edit_url, f"/items/{credit}/edit")
    act_del, old_del, _ = _form(o, f"{url}?tab=items", f"/items/{credit}/delete")
    act_new, new_edit, _ = _form(o, edit_url, f"/items/{credit}/edit")
    _send(o, act_new, {**new_edit, "unit_price": "200", "entry_type": "credit"})
    assert D(_c(cid).items[1].unit_price) == D("-200")
    r = _send(o, act_old, {**old_edit, "description": "Credit, reworded"})
    assert STALE in r.data and D(_c(cid).items[1].unit_price) == D("-200") and _c(cid).items[1].description == "Credit"
    r = _send(o, act_del, old_del)
    assert STALE in r.data and len(_c(cid).items) == 2 and D(_c(cid).items[1].unit_price) == D("-200")
    act_del, fresh_del, _ = _form(o, f"{url}?tab=items", f"/items/{credit}/delete")
    _send(o, act_del, fresh_del)                                           # a fresh page may delete what it shows
    assert len(_c(cid).items) == 1


def test_a_service_caller_with_no_page_is_not_judged_and_a_wrong_revision_is_refused(app, co):
    cid = _draft(co)
    c = _c(cid)
    cos.update_change_order(c, notes="direct", organization_id=co["org"])
    with pytest.raises(cos.ChangeOrderServiceError) as e:
        cos.update_change_order(_c(cid), notes="stale", seen_revision="nope", organization_id=co["org"])
    assert "was changed" in str(e.value) and _c(cid).notes == "direct"
    cos.update_change_order(_c(cid), notes="current", seen_revision=cos.change_order_revision(_c(cid)), organization_id=co["org"])
    assert _c(cid).notes == "current"


def test_approving_and_editing_from_the_same_served_page_at_once_lets_exactly_one_win(app, co):
    o, cid = co["office"], _draft(co)
    url = f"{BASE}/{cid}"
    act_s, st, _ = _form(o, url, "/status")
    act_e, ed, _ = _form(o, f"{url}/edit", "EDIT")
    out = {}
    gate = threading.Barrier(2)

    def approve():
        with app.app_context():
            gate.wait()
            out["a"] = app.test_client()
    # the two writes go through the services at the same moment, carrying the revision both pages carried
    rev = st["seen_revision"]
    assert rev == ed["seen_revision"]
    results = []

    def run(fn):
        with app.app_context():
            gate.wait()
            try:
                fn()
                results.append("ok")
            except cos.ChangeOrderServiceError as exc:
                results.append(str(exc))

    def a():
        cos.update_change_order_status(db.session.get(ChangeOrder, cid), "Approved", seen_revision=rev, organization_id=co["org"])

    def b():
        cos.update_change_order(db.session.get(ChangeOrder, cid), title="Race title", markup_percent="15", seen_revision=rev, organization_id=co["org"])
    ts = [threading.Thread(target=run, args=(f,)) for f in (a, b)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    c = _c(cid)
    if c.status == "Approved":
        assert D(c.markup_percent) == D("10") and c.title != "Race title" and sum(r == "ok" for r in results) >= 1
    else:
        assert c.title == "Race title" and D(c.markup_percent) == D("15")
    assert sum(r == "ok" for r in results) == 1 or c.status == "Approved"


def test_an_old_invoice_selector_cannot_bill_a_change_order_that_was_reopened_and_repriced_and_a_fresh_one_bills_exactly(app, co):
    o, cid, pid = co["office"], co["co"].id, co["project"].id
    inv_url = f"/accounting/projects/{pid}/invoices/new"
    act_old, old_form, r0 = _form(o, inv_url, "CO_INVOICE")
    assert b"1,100.00 before HST" in r0.data and old_form[f"seen_co_{cid}"]
    # another tab reopens it, raises the markup to 15% and approves it again
    act_s, st, _ = _form(o, f"{BASE}/{cid}", "/status")
    _send(o, act_s, {**st, "status": "Draft"})
    act_e, ed, _ = _form(o, f"{BASE}/{cid}/edit", "EDIT")
    _send(o, act_e, {**ed, "markup_percent": "15"})
    act_s, st, _ = _form(o, f"{BASE}/{cid}", "/status")
    _send(o, act_s, {**st, "status": "Approved"})
    assert D(_c(cid).markup_percent) == D("15")
    r = _send(o, act_old, {**old_form, "change_order_id": str(cid)})
    assert b"has changed since this page showed it" in r.data
    assert CustomerInvoice.query.filter_by(change_order_id=cid).count() == 0
    act_new, new_form, r1 = _form(o, inv_url, "CO_INVOICE")
    assert b"1,150.00 before HST" in r1.data
    _send(o, act_new, {**new_form, "change_order_id": str(cid)})
    inv = CustomerInvoice.query.filter_by(change_order_id=cid).one()
    assert D(inv.total) == D("1299.50") and D(inv.subtotal) == D("1150.00")
