"""Close and Reopen under two tabs. An acknowledgement of over-billing is of the exact amount the page showed; a close or reopen page is
bound to the newest close or reopen of the job, so an old page can never undo a later close or reopen. Fresh pages still work.
Synthetic. Zero skips."""
from __future__ import annotations

import sys
from decimal import Decimal as D
from pathlib import Path

from lxml import html as lx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from app import db  # noqa: E402
from app.models.project import OPERATING_STATE_ACTIVE, OPERATING_STATE_CLOSED, Project, ProjectOperatingStateEvent  # noqa: E402
from tests.test_core_close_punch_list_c1_fg035 import _add_project, _make_owner, app, client  # noqa: E402,F401
from tests.test_v2_credit58 import _approve, _line, _order  # noqa: E402
from tests.test_v2_credit60 import _pay_in_full  # noqa: E402
from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402
from tests.test_v2_net59 import _bill  # noqa: E402


def _hidden(client, url, wanted=("close_basis", "seen_cycle", "confirm_over_billed", "confirm_open_punch")):
    r = client.get(url)
    assert r.status_code == 200
    page = lx.fromstring(r.data)
    return {el.get("name"): el.get("value") for el in page.xpath("//form//input[@name]") if el.get("name") in wanted}


def _state(pid):
    db.session.expire_all()
    return db.session.get(Project, pid).operating_state


def test_an_acknowledgement_of_500_over_billed_cannot_close_the_job_once_a_second_credit_makes_it_700(tmp_path):
    import v2_field_test_seed as seed
    from app.models.accounting import CustomerInvoice

    out = seed.build(str(tmp_path / "c107a.db"))
    app_ = out["app"]
    ctx = app_.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app_, *seed.OFFICE)
        _bill(o, pid, out)
        inv = CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").one()
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv)
        first = _order(o, pid, "Late credit")
        _line(o, first.id, "Drop the trim", "credit", "500")
        _approve(o, first.id)
        tab_a = _hidden(o, f"/projects/{pid}/close")                                 # shows 500.00, ticked here
        assert tab_a["close_basis"] and tab_a["seen_cycle"] is not None
        second = _order(o, pid, "Second credit")
        _line(o, second.id, "Drop the paint", "credit", "200")
        _approve(o, second.id)
        fresh_page = lx.fromstring(o.get(f"/projects/{pid}/close").data)
        assert fresh_page.xpath("//*[@data-over-billed='700.00']")
        r = o.post(f"/projects/{pid}/close", data={**tab_a, "confirm_over_billed": "1"})
        assert r.status_code == 400 and b"changed after you opened this page" in r.data and _state(pid) == OPERATING_STATE_ACTIVE
        assert b'data-over-billed="700.00"' in r.data                                  # answered with the fresh figure
        tab_b = _hidden(o, f"/projects/{pid}/close")
        o.post(f"/projects/{pid}/close", data={**tab_b, "confirm_over_billed": "1"})
        assert _state(pid) == OPERATING_STATE_CLOSED                                   # a fresh 700.00 acknowledgement still closes it
    finally:
        ctx.pop()


def test_an_old_close_page_cannot_undo_a_later_close_and_reopen(app, client):
    _make_owner()
    pid = _add_project("Cycle close").id
    old_close = _hidden(client, f"/projects/{pid}/close")                              # tab A: no punch items, nothing to acknowledge
    other_close = _hidden(client, f"/projects/{pid}/close")                            # tab B
    client.post(f"/projects/{pid}/close", data=other_close)
    assert _state(pid) == OPERATING_STATE_CLOSED
    reopen = _hidden(client, f"/projects/{pid}/reopen")
    client.post(f"/projects/{pid}/reopen", data=reopen)
    assert _state(pid) == OPERATING_STATE_ACTIVE
    events = ProjectOperatingStateEvent.query.filter_by(project_id=pid).count()
    r = client.post(f"/projects/{pid}/close", data=old_close, follow_redirects=True)
    assert b"closed or reopened by someone else" in r.data and _state(pid) == OPERATING_STATE_ACTIVE
    assert ProjectOperatingStateEvent.query.filter_by(project_id=pid).count() == events
    fresh = _hidden(client, f"/projects/{pid}/close")
    client.post(f"/projects/{pid}/close", data=fresh)
    assert _state(pid) == OPERATING_STATE_CLOSED


def test_an_old_reopen_page_cannot_undo_a_later_reopen_and_close(app, client):
    _make_owner()
    pid = _add_project("Cycle reopen").id
    client.post(f"/projects/{pid}/close", data=_hidden(client, f"/projects/{pid}/close"))
    old_reopen = _hidden(client, f"/projects/{pid}/reopen")
    client.post(f"/projects/{pid}/reopen", data=_hidden(client, f"/projects/{pid}/reopen"))   # a second tab reopens
    client.post(f"/projects/{pid}/close", data=_hidden(client, f"/projects/{pid}/close"))     # and closes again
    assert _state(pid) == OPERATING_STATE_CLOSED
    events = ProjectOperatingStateEvent.query.filter_by(project_id=pid).count()
    r = client.post(f"/projects/{pid}/reopen", data=old_reopen, follow_redirects=True)
    assert b"closed or reopened by someone else" in r.data and _state(pid) == OPERATING_STATE_CLOSED
    assert ProjectOperatingStateEvent.query.filter_by(project_id=pid).count() == events
    client.post(f"/projects/{pid}/reopen", data=_hidden(client, f"/projects/{pid}/reopen"))
    assert _state(pid) == OPERATING_STATE_ACTIVE


def _item(pid, text):
    from app.models.project import Project as P
    from app.services import project_punch_list as pl
    owner = _make_owner()[0]
    p = db.session.get(P, pid)
    return pl.create_punch_list_item(p, owner, description=text, work_source_type="OTHER", organization_id=p.organization_id)


def _hub_form(client, pid, item_id, kind):
    page = lx.fromstring(client.get(f"/projects/{pid}").data)
    form = page.xpath(f"//form[contains(@action,'/punch-list/{item_id}/{kind}')]")[0]
    data = {}
    for el in form.xpath(".//input[@name] | .//textarea[@name] | .//select[@name]"):
        if el.tag == "textarea":
            data[el.get("name")] = el.text_content()
        elif el.tag == "select":
            sel = el.xpath("./option[@selected]") or el.xpath("./option")
            data[el.get("name")] = sel[0].get("value") if sel else ""
        else:
            data[el.get("name")] = el.get("value") or ""
    return form.get("action"), data


def test_a_complete_page_cannot_complete_the_same_punch_item_after_it_was_completed_and_reopened(app, client):
    _make_owner()
    pid = _add_project("Repeat review").id
    item = _item(pid, "Caulk the tub")
    old_act, old = _hub_form(client, pid, item.id, "complete")                          # tab A
    fresh_act, fresh = _hub_form(client, pid, item.id, "complete")
    client.post(fresh_act, data=fresh)                                                   # tab B completes it
    reopen_act, reopen = _hub_form(client, pid, item.id, "reopen")
    client.post(reopen_act, data=reopen)                                                 # and reopens it for another look
    from app.models.punch_list import ProjectPunchListItem
    db.session.expire_all()
    row = db.session.get(ProjectPunchListItem, item.id)
    assert row.status == "OPEN" and row.description == "Caulk the tub"                  # identical words and status to what tab A saw
    r = client.post(old_act, data=old, follow_redirects=True)
    db.session.expire_all()
    assert b"changed after you opened this page" in r.data and db.session.get(ProjectPunchListItem, item.id).status == "OPEN"
    again_act, again = _hub_form(client, pid, item.id, "complete")
    client.post(again_act, data=again)
    db.session.expire_all()
    assert db.session.get(ProjectPunchListItem, item.id).status == "COMPLETE"


def test_a_reworded_and_restored_punch_item_still_refuses_the_page_served_before(app, client):
    _make_owner()
    pid = _add_project("Same punch").id
    item = _item(pid, "Fix the latch")
    old_act, old = _hub_form(client, pid, item.id, "update")
    for words in ("Fix the latch and strike plate", "Fix the latch"):
        act, data = _hub_form(client, pid, item.id, "update")
        client.post(act, data={**data, "description": words})
    r = client.post(old_act, data={**old, "description": "Fix the latch (old tab)"}, follow_redirects=True)
    from app.models.punch_list import ProjectPunchListItem
    db.session.expire_all()
    assert b"changed after you opened this page" in r.data and db.session.get(ProjectPunchListItem, item.id).description == "Fix the latch"


def test_a_walkthrough_item_decided_in_one_tab_cannot_be_decided_again_from_an_old_tab(app, client):
    from app.models.final_walkthrough import ProjectFinalWalkthroughItem
    from app.models.punch_list import ProjectPunchListItem
    from app.services.project_final_walkthrough import (
        create_walkthrough_invitation, resolve_walkthrough_access, submit_walkthrough_response)

    owner, _m = _make_owner()
    pid = _add_project("Walk decide").id
    project = db.session.get(Project, pid)
    issue = create_walkthrough_invitation(project, owner)
    access = resolve_walkthrough_access(f"{issue.lookup_key}.{issue.secret}")
    submit_walkthrough_response(access, nothing_to_add=False, item_descriptions=["Scuff on the wall", "Door rubs"])
    one, two = ProjectFinalWalkthroughItem.query.filter_by(project_id=pid).order_by(ProjectFinalWalkthroughItem.id).all()
    path = f"/projects/{pid}/final-walkthrough/items"
    ok = {"work_source_type": "OTHER"}
    client.post(f"{path}/{one.id}/accept", data=ok)                                  # tab B accepts the first
    client.post(f"{path}/{one.id}/discuss")                                          # tab A, still showing it pending, says discuss
    client.post(f"{path}/{one.id}/already-addressed")
    client.post(f"{path}/{two.id}/discuss")                                          # tab B says discuss on the second
    client.post(f"{path}/{two.id}/accept", data=ok)                                  # tab A, old, accepts it
    db.session.expire_all()
    one, two = ProjectFinalWalkthroughItem.query.filter_by(project_id=pid).order_by(ProjectFinalWalkthroughItem.id).all()
    assert one.review_status == "ACCEPTED_TO_PUNCH_LIST" or one.punch_list_item_id is not None
    assert two.review_status != "PENDING_REVIEW" and two.punch_list_item_id is None
    assert ProjectPunchListItem.query.filter_by(project_id=pid).count() == 1


def test_payments_and_reversals_after_the_job_is_closed_are_bound_to_the_ledger_the_page_showed(tmp_path):
    import v2_field_test_seed as seed
    from app.models.accounting import CustomerInvoice
    from app.models.customer_payment import CustomerPayment

    out = seed.build(str(tmp_path / "c107p.db"))
    app_ = out["app"]
    ctx = app_.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app_, *seed.OFFICE)
        _bill(o, pid, out)
        inv = CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").one()
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        close = _hidden(o, f"/projects/{pid}/close")
        o.post(f"/projects/{pid}/close", data={**close, "confirm_open_punch": "1", "confirm_over_billed": "1"})
        assert _state(pid) == OPERATING_STATE_CLOSED

        def served():
            page = lx.fromstring(o.get(f"/accounting/invoices/{inv.id}").data)
            return {i.get("name"): i.get("value") for i in page.xpath("//form[@data-record-payment]//input[@type='hidden']")
                    if i.get("name") != "csrf_token"}
        tab_a, tab_b = served(), served()
        body = {"amount": "1000.00", "method": "E_TRANSFER", "reference": "after-close"}
        o.post(f"/accounting/invoices/{inv.id}/payments", data={**tab_a, **body, "reference": "A"})
        r = o.post(f"/accounting/invoices/{inv.id}/payments", data={**tab_b, **body, "reference": "B"}, follow_redirects=True)
        db.session.expire_all()
        assert CustomerPayment.query.filter_by(invoice_id=inv.id).count() == 1             # the old tab is refused, not double-recorded
        assert b"Nothing was recorded" in r.data or b"changed" in r.data or b"already" in r.data
        pay = CustomerPayment.query.filter_by(invoice_id=inv.id).one()
        for _ in range(2):
            o.post(f"/accounting/payments/{pay.id}/reverse", data={"reason": "wrong amount"}, follow_redirects=True)
        db.session.expire_all()
        assert CustomerPayment.query.filter_by(invoice_id=inv.id).count() == 1 and db.session.get(CustomerPayment, pay.id).reversed_at is not None
        fresh = served()
        o.post(f"/accounting/invoices/{inv.id}/payments", data={**fresh, **body, "reference": "C"})
        db.session.expire_all()
        assert CustomerPayment.query.filter_by(invoice_id=inv.id).count() == 2             # a fresh retry after the reversal records
    finally:
        ctx.pop()
