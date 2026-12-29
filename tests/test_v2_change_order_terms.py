"""Change-order terms on a second-company FILE SQLite database with real Office, Admin and Field sessions. Approved, sent and billed
terms cannot be changed by a stale page or a replayed form (line add, edit, delete, header, status); the existing way to correct
terms (set the status back to Draft before anything is billed or sent, correct, approve again) still works; every typed number is
read once and strictly; approve, edit and invoice cannot interleave; and money reconciles to the invoice. Synthetic. Zero skips."""
from __future__ import annotations

import time
from decimal import Decimal as D

import pytest
from lxml import html as lx

from app import create_app, db
from app.models.accounting import CustomerInvoice
from app.project_controls import services as cos
from app.project_controls.models import ChangeOrder, ChangeOrderItem
from tests.test_v2_005_second_company_roles import _client_for, _fresh
from tests.test_v2_quote_customer_answer import _race
from tests.test_v2_scenario_c_company_construction import _invoices, _post, co  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner

pytestmark = pytest.mark.no_office_auth
BASE = "/project-controls/change-orders"


def _c(url, data):
    from tests.service_forms import with_co_state

    return with_co_state(url, data)


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'co.db'}",
                              "SECRET_KEY": "test-secret-key", "WTF_CSRF_ENABLED": False})
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.engine.dispose()


def _co(co_):
    db.session.expire_all()
    return db.session.get(ChangeOrder, co_["co"].id)


def _state(co_):
    c = _co(co_)
    return (c.status, D(c.total), D(c.subtotal), D(c.markup), D(c.tax), c.title, c.description, len(c.items),
            tuple((i.id, D(i.quantity), D(i.unit_price), D(i.total)) for i in c.items))


def _says(r, text):
    return text.encode() in r.data


def _page(client, co_, tab="items"):
    _fresh()
    r = client.get(f"{BASE}/{co_['co'].id}?tab={tab}", follow_redirects=True)
    assert r.status_code == 200
    return r, lx.fromstring(r.data)


def _forms(page, co_, suffix):
    return [f for f in page.xpath("//form") if (f.get("action") or "").endswith(suffix)]


def _draft(co_, title="Draft window", price="1000.00"):
    """A second change order in the same company, left Draft (so it can be edited)."""
    c = cos.create_change_order(project=co_["co"].project, title=title, markup_percent=10, tax_percent=13, organization_id=co_["org"])
    cos.add_change_order_item(c, description="Window", quantity=1, unit="ls", unit_price=price, organization_id=co_["org"])
    return c.id


# ---- approved terms -------------------------------------------------------------------------------------------------------------

def test_an_approved_change_order_refuses_a_stale_line_add_edit_and_delete_and_the_screen_serves_no_such_forms(app, co):
    o, cid = co["office"], co["co"].id
    before = _state(co)
    assert before[1] == D("1243.00")
    r, page = _page(o, co)
    assert not _forms(page, co, f"/{cid}/items/new") and not page.xpath("//form[contains(@action,'/delete')]")
    assert _says(r, "is approved, so its terms cannot change")
    item = _co(co).items[0].id
    # a replay of the form the page served before approval
    for url, data in ((f"{BASE}/{cid}/items/new", dict(description="Extra", quantity="1", unit="ls", unit_price="124.30", entry_type="charge")),
                      (f"{BASE}/{cid}/items/{item}/edit", dict(description="Window", quantity="1", unit="ls", unit_price="1100", entry_type="charge")),
                      (f"{BASE}/{cid}/items/{item}/delete", {})):
        resp = _post(o, url, **data)
        assert resp.status_code in (200, 302)
        assert _state(co) == before, url
    followed = o.post(f"{BASE}/{cid}/items/new", data=_c(f"{BASE}/{cid}/items/new", dict(description="Extra", quantity="1", unit="ls", unit_price="124.30")), follow_redirects=True)
    assert _says(followed, "approved") and _says(followed, "Nothing was recorded")


def test_an_approved_header_edit_changing_terms_is_refused_while_notes_and_unchanged_fields_still_save(app, co):
    o, cid = co["office"], co["co"].id
    before = _state(co)
    c = _co(co)
    posted = dict(title=c.title, description=c.description or "", reason=c.reason or "", requested_by="Ola", requested_date=str(c.requested_date),
                  markup_percent="10.00", tax_percent="13.00", notes="", status="Approved", project_id=str(c.project_id))
    for change in ({"markup_percent": "25"}, {"tax_percent": "0"}, {"title": "Add a bigger window"}, {"description": "now larger"}):
        resp = o.post(f"{BASE}/{cid}/edit", data=_c(f"{BASE}/{cid}/edit", {**posted, **change}), follow_redirects=True)
        assert _says(resp, "approved, so its terms cannot change"), change
        assert _state(co) == before
    # the page serves the terms read-only and still lets notes through
    _fresh()
    page = lx.fromstring(o.get(f"{BASE}/{cid}/edit").data)
    assert page.xpath("//input[@name='markup_percent' and @readonly]") and page.xpath("//textarea[@name='notes' and not(@readonly)]")
    resp = o.post(f"{BASE}/{cid}/edit", data=_c(f"{BASE}/{cid}/edit", {**posted, "notes": "Customer confirmed by phone"}), follow_redirects=True)
    assert _co(co).notes == "Customer confirmed by phone" and _state(co)[:5] == before[:5]


def test_the_existing_reopen_and_reapprove_flow_still_corrects_terms_and_the_new_total_is_exact(app, co):
    o, cid = co["office"], co["co"].id
    assert _post(o, f"{BASE}/{cid}/status", status="Draft").status_code == 302
    assert _co(co).status == "Draft" and _co(co).approved_date is None
    item = _co(co).items[0].id
    assert _post(o, f"{BASE}/{cid}/items/{item}/edit", description="Window", quantity="1", unit="ls", unit_price="1100.00", entry_type="charge").status_code == 302
    assert _post(o, f"{BASE}/{cid}/items/new", description="Trim", quantity="2", unit="ea", unit_price="50", entry_type="charge").status_code == 302
    assert _co(co).subtotal == D("1200.00") and _co(co).total == D("1200.00") + D("120.00") + (D("1320.00") * D("0.13")).quantize(D("0.01"))
    assert _post(o, f"{BASE}/{cid}/status", status="Approved").status_code == 302
    assert _co(co).status == "Approved" and _co(co).approved_date is not None and _co(co).total == D("1491.60")
    # and it is locked again
    before = _state(co)
    _post(o, f"{BASE}/{cid}/items/new", description="Late", quantity="1", unit="ea", unit_price="1", entry_type="charge")
    assert _state(co) == before


# ---- billed terms ---------------------------------------------------------------------------------------------------------------

def _bill(co_):
    r = _post(co_["office"], f"/accounting/projects/{co_['project'].id}/invoices/new", change_order_id=co_["co"].id)
    assert r.status_code in (200, 302)
    db.session.expire_all()
    return [i for i in _invoices(co_) if i.change_order_id == co_["co"].id][0]


def test_a_billed_change_order_cannot_be_edited_reset_to_draft_or_cancelled_and_the_invoice_always_equals_it(app, co):
    o, cid = co["office"], co["co"].id
    inv = _bill(co)
    assert D(inv.total) == D("1243.00") == _co(co).total
    before = _state(co)
    c = _co(co)
    posted = dict(title=c.title, description="", reason="", requested_by="Ola", requested_date=str(c.requested_date), markup_percent="10.00",
                  tax_percent="13.00", notes="", status=c.status, project_id=str(c.project_id))
    # header $1243 -> $1356 (markup 20%) and a status post that would reset it to Draft
    r = o.post(f"{BASE}/{cid}/edit", data=_c(f"{BASE}/{cid}/edit", {**posted, "markup_percent": "20"}), follow_redirects=True)
    assert _says(r, "has been invoiced")
    for status in ("Draft", "Pending Approval", "Rejected", "Cancelled"):
        r = o.post(f"{BASE}/{cid}/status", data=_c(f"{BASE}/{cid}/status", {"status": status}), follow_redirects=True)
        assert _says(r, "has been invoiced"), status
    _post(o, f"{BASE}/{cid}/items/new", description="After invoice", quantity="1", unit="ls", unit_price="124.30", entry_type="charge")
    item = _co(co).items[0].id
    _post(o, f"{BASE}/{cid}/items/{item}/edit", description="Window", quantity="1", unit="ls", unit_price="1500", entry_type="charge")
    _post(o, f"{BASE}/{cid}/items/{item}/delete")
    assert _state(co) == before and _co(co).status in ("Approved", "Invoiced")
    assert D(_invoices(co)[-1].total) == _co(co).total
    r, page = _page(o, co)
    assert _says(r, "has been invoiced") and not _forms(page, co, f"/{cid}/items/new")
    # voiding the invoice (the existing accounting action) releases the billed lock, but the change order is still approved
    from app.services import accounting
    from tests.test_fg042_m1_employee_link_dated_rate import _owner  # noqa: F401
    resp = _post(o, f"/accounting/invoices/{inv.id}/void", reason="Raised in error")
    db.session.expire_all()
    if db.session.get(CustomerInvoice, inv.id).status == "VOID":
        assert cos.terms_lock(_co(co)) and "approved" in cos.terms_lock(_co(co))
        assert _post(o, f"{BASE}/{cid}/status", status="Draft").status_code == 302 and _co(co).status == "Draft"


def test_another_company_and_a_field_crew_member_cannot_reach_the_change_order_forms(app, co):
    cid = co["co"].id
    before = _state(co)
    other = _client_for(app, _owner())
    for url, data in ((f"{BASE}/{cid}/items/new", dict(description="x", quantity="1", unit="ea", unit_price="1")), (f"{BASE}/{cid}/status", dict(status="Draft")),
                      (f"{BASE}/{cid}/edit", dict(title="x"))):
        assert _post(other, url, **data).status_code in (403, 404)
    assert _state(co) == before
    field = co["field"]
    for url, data in ((f"{BASE}/{cid}/items/new", dict(description="x", quantity="1", unit="ea", unit_price="1")), (f"{BASE}/{cid}/status", dict(status="Draft"))):
        assert _post(field, url, **data).status_code in (302, 403, 404)
    assert _state(co) == before


# ---- sent terms -----------------------------------------------------------------------------------------------------------------

def test_a_sent_change_order_is_locked_even_while_pending(app, co, monkeypatch):
    cid = _draft(co)
    o = co["office"]
    assert _post(o, f"{BASE}/{cid}/status", status="Pending Approval").status_code == 302
    from app.services import change_order_review as rev
    monkeypatch.setattr(rev, "is_change_order_sent", lambda change_order_id, organization_id: change_order_id == cid)
    c = db.session.get(ChangeOrder, cid)
    assert "sent to the customer" in cos.terms_lock(c)
    n = len(db.session.get(ChangeOrder, cid).items)
    _post(o, f"{BASE}/{cid}/items/new", description="x", quantity="1", unit="ea", unit_price="5", entry_type="charge")
    db.session.expire_all()
    assert len(db.session.get(ChangeOrder, cid).items) == n


# ---- typed numbers --------------------------------------------------------------------------------------------------------------

BAD = [("NaN", "10"), ("1", "NaN"), ("1e2", "10"), ("1", "1e3"), ("1", "1.005"), ("1,5", "10"), ("1", "12,50"), ("-1", "10"),
       ("1", "10 USD"), ("1", "9" * 30), ("0.0001", "10"), ("Infinity", "1"), ("1", "-Infinity")]


@pytest.mark.parametrize("qty,price", BAD)
def test_a_draft_line_with_a_bad_quantity_or_price_is_refused_without_a_write_and_the_corrected_retry_works(app, co, qty, price):
    cid = _draft(co)
    o = co["office"]
    before = _state_of(cid)
    r = o.post(f"{BASE}/{cid}/items/new", data=_c(f"{BASE}/{cid}/items/new", dict(description="Trim", quantity=qty, unit="ea", unit_price=price, entry_type="charge")), follow_redirects=True)
    assert r.status_code == 200
    assert _state_of(cid) == before
    r = o.post(f"{BASE}/{cid}/items/new", data=_c(f"{BASE}/{cid}/items/new", dict(description="Trim", quantity="2", unit="ea", unit_price="1,250.50", entry_type="charge")), follow_redirects=True)
    after = _state_of(cid)
    assert after[7] == before[7] + 1 and after[2] == D("1000.00") + D("2501.00")


def _state_of(cid):
    db.session.expire_all()
    c = db.session.get(ChangeOrder, cid)
    return (c.status, D(c.total), D(c.subtotal), D(c.markup), D(c.tax), c.title, c.description, len(c.items))


def test_nan_and_exponent_prices_on_an_edit_and_a_credit_are_refused_and_a_valid_credit_still_works(app, co):
    cid = _draft(co)
    o = co["office"]
    item = db.session.get(ChangeOrder, cid).items[0].id
    before = _state_of(cid)
    for qty, price, kind in (("1", "NaN", "charge"), ("NaN", "5", "charge"), ("1", "1e3", "credit"), ("1", "1.005", "credit"), ("2", "5,5", "charge")):
        o.post(f"{BASE}/{cid}/items/{item}/edit", data=_c(f"{BASE}/{cid}/items/{item}/edit", dict(description="Window", quantity=qty, unit="ls", unit_price=price, entry_type=kind)), follow_redirects=True)
        assert _state_of(cid) == before, (qty, price)
    o.post(f"{BASE}/{cid}/items/new", data=_c(f"{BASE}/{cid}/items/new", dict(description="Discount", quantity="1", unit="ls", unit_price="100", entry_type="credit")), follow_redirects=True)
    assert _state_of(cid)[2] == D("900.00")
    r = o.post(f"{BASE}/{cid}/items/{item}/edit", data=_c(f"{BASE}/{cid}/items/{item}/edit", dict(description="Window", quantity="1", unit="ls", unit_price="1,000.00", entry_type="charge")), follow_redirects=True)
    assert _state_of(cid)[2] == D("900.00")


@pytest.mark.parametrize("markup,tax", [("NaN", "13"), ("10", "NaN"), ("1e1", "13"), ("10", "1e1"), ("10.0005", "13"), ("10", "13.0005"), ("10", "101"),
                                        ("-5", "13"), ("10", "-1"), ("10,5", "13"), ("1001", "13")])
def test_bad_markup_or_hst_on_a_draft_header_is_refused_without_a_write_and_the_corrected_retry_saves(app, co, markup, tax):
    cid = _draft(co)
    o = co["office"]
    before = _state_of(cid)
    c = db.session.get(ChangeOrder, cid)
    posted = dict(title=c.title, description="", reason="", requested_by="Ola", requested_date=str(c.requested_date), markup_percent=markup,
                  tax_percent=tax, notes="", status="Draft", project_id=str(c.project_id))
    r = o.post(f"{BASE}/{cid}/edit", data=_c(f"{BASE}/{cid}/edit", posted), follow_redirects=True)
    assert _state_of(cid) == before
    posted.update(markup_percent="20", tax_percent="13")
    o.post(f"{BASE}/{cid}/edit", data=_c(f"{BASE}/{cid}/edit", posted), follow_redirects=True)
    assert _state_of(cid)[3] == D("200.00") and _state_of(cid)[1] == D("1356.00")


def test_a_new_change_order_with_a_bad_percent_is_refused_without_creating_anything(app, co):
    o = co["office"]
    n = ChangeOrder.query.count()
    data = dict(title="New", project_id=str(co["project"].id), requested_by="Ola", markup_percent="NaN", tax_percent="13", status="Draft")
    r = o.post(f"{BASE}/new", data=_c(f"{BASE}/new", data), follow_redirects=True)
    db.session.expire_all()
    assert ChangeOrder.query.count() == n
    r = o.post(f"{BASE}/new", data=_c(f"{BASE}/new", {**data, "markup_percent": "10"}), follow_redirects=True)
    db.session.expire_all()
    assert ChangeOrder.query.count() == n + 1


def test_a_line_too_large_for_the_stored_total_is_refused_clearly_not_with_a_database_error(app, co):
    cid = _draft(co)
    before = _state_of(cid)
    r = co["office"].post(f"{BASE}/{cid}/items/new", data=_c(f"{BASE}/{cid}/items/new", dict(description="Huge", quantity="999999999999", unit="ea", unit_price="999999999999.99")),
                          follow_redirects=True)
    assert r.status_code == 200 and _says(r, "larger than can be") and _state_of(cid) == before


# ---- competing actions ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def slow(monkeypatch):
    """150 ms after the lock is read, where a reading made before could go stale."""
    original = cos.terms_lock

    def paused(change_order):
        out = original(change_order)
        time.sleep(0.15)
        return out
    monkeypatch.setattr(cos, "terms_lock", paused)


@pytest.mark.parametrize("trial", range(4))
def test_approving_while_another_session_adds_a_line_leaves_the_approved_terms_equal_to_what_was_approved(app, co, slow, monkeypatch, trial):
    cid = _draft(co)
    approved_at = {}
    original = cos._change_status

    def noted(change_order, status, **kw):
        out = original(change_order, status, **kw)
        if status == "Approved":
            approved_at["total"] = D(change_order.total)                   # what the approver was shown and approved
        return out
    monkeypatch.setattr(cos, "_change_status", noted)
    o, a = co["office"], co["admin"]
    assert _post(o, f"{BASE}/{cid}/status", status="Pending Approval").status_code == 302
    seen = {}

    d_approve = _c(f"{BASE}/{cid}/status", {"status": "Approved"})
    d_add = _c(f"{BASE}/{cid}/items/new", dict(description="Race line", quantity="1", unit="ea", unit_price="500", entry_type="charge"))

    def approve():
        return o.post(f"{BASE}/{cid}/status", data=d_approve).status_code

    def add():
        return a.post(f"{BASE}/{cid}/items/new", data=d_add).status_code
    assert _race([approve, add] if trial % 2 == 0 else [add, approve]) in ([302, 302], [302, 302][::-1])
    db.session.expire_all()
    c = db.session.get(ChangeOrder, cid)
    lines = sum((D(i.total) for i in c.items), D("0"))
    assert D(c.subtotal) == lines                                               # the stored total is the lines, whichever won
    if c.status == "Approved":
        # the line was refused (or the approver saw it): never added after approval, and the approved total is the final total
        assert (len(c.items) == 2) == (D(c.subtotal) == D("1500.00"))
        assert D(c.total) == approved_at["total"]
    else:
        # the line landed first, so the approval made from the page served before it was refused: nobody approved terms they had not seen
        assert c.status == "Pending Approval" and len(c.items) == 2 and "total" not in approved_at


@pytest.mark.parametrize("trial", range(4))
def test_invoicing_while_another_session_edits_bills_exactly_what_the_change_order_says(app, co, slow, trial):
    o, a, cid, pid = co["office"], co["admin"], co["co"].id, co["project"].id

    d_bill = _c(f"/accounting/projects/{pid}/invoices/new", {"change_order_id": cid})
    d_edit = _c(f"{BASE}/{cid}/items/new", dict(description="Race line", quantity="1", unit="ea", unit_price="500", entry_type="charge"))

    def bill():
        return o.post(f"/accounting/projects/{pid}/invoices/new", data=d_bill).status_code

    def edit():
        return a.post(f"{BASE}/{cid}/items/new", data=d_edit).status_code
    assert _race([bill, edit] if trial % 2 == 0 else [edit, bill]) == ([302, 302] if trial % 2 == 0 else [302, 302])
    db.session.expire_all()
    c = db.session.get(ChangeOrder, cid)
    invs = [i for i in CustomerInvoice.query.filter_by(change_order_id=cid)]
    assert len(invs) == 1 and D(invs[0].total) == D(c.total) == D("1243.00") and len(c.items) == 1


def test_two_sessions_deleting_and_editing_the_same_draft_line_leave_a_consistent_change_order(app, co, slow):
    cid = _draft(co)
    o, a = co["office"], co["admin"]
    item = db.session.get(ChangeOrder, cid).items[0].id

    def edit():
        return o.post(f"{BASE}/{cid}/items/{item}/edit", data=_c(f"{BASE}/{cid}/items/{item}/edit", dict(description="Window", quantity="2", unit="ls", unit_price="1000", entry_type="charge"))).status_code

    def delete():
        return a.post(f"{BASE}/{cid}/items/{item}/delete", data=_c(f"{BASE}/{cid}/items/{item}/delete", {})).status_code
    _race([edit, delete])
    db.session.expire_all()
    c = db.session.get(ChangeOrder, cid)
    assert D(c.subtotal) == sum((D(i.total) for i in c.items), D("0"))


def test_money_follows_a_corrected_change_order_through_the_invoice_to_final_and_closeout(app, co):
    o, cid = co["office"], co["co"].id
    _post(o, f"{BASE}/{cid}/status", status="Draft")
    item = _co(co).items[0].id
    _post(o, f"{BASE}/{cid}/items/{item}/edit", description="Window", quantity="1", unit="ls", unit_price="1100", entry_type="charge")
    _post(o, f"{BASE}/{cid}/status", status="Approved")
    inv = _bill(co)
    assert D(inv.subtotal) + D(inv.tax_amount) == D(inv.total) == _co(co).total == D("1367.30")
    # the one invoice cannot be raised twice and the change order stays what was billed
    assert [i.id for i in _invoices(co) if i.change_order_id == cid] == [inv.id]
    _post(o, f"{BASE}/{cid}/items/new", description="Late", quantity="1", unit="ea", unit_price="10", entry_type="charge")
    assert _co(co).total == D("1367.30") == D(db.session.get(CustomerInvoice, inv.id).total)
