"""V2-006 A/B/C/F: quote answered once, quote-to-call-to-invoice totals, payment/closeout replays, and a change-order form sent twice. Synthetic."""
from __future__ import annotations
from datetime import datetime
from decimal import Decimal as D
import pytest
from app import db
from app.models.quick_quote import QuickQuote
from app.models.service_work_order import ServiceWorkOrder
from app.services import quick_quotes as qq, service_job as sj, service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.service_forms import confirm_args as _confirm_args
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _worker_user  # noqa: F401
from tests.test_v2_027_quick_quote_to_call import _party, LINES
from tests.test_v2_field_week_from_seed import week  # noqa: F401
from tests.test_accounting_quickbooks import people, job  # noqa: F401


def _accepted(owner):
    c, loc, contact = _party()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Outlets", lines=LINES, tax_percent="13")
    qq.mark_sent(ORG, q.id, user=owner)
    qq.record_acceptance(ORG, q.id, user=owner, accepted_by="Dr. Birch", how="email")
    return q


def test_b_answers_after_the_first_are_refused(app):
    owner = _owner()
    q = _accepted(owner)
    with pytest.raises(sw.ServiceError):
        qq.record_decline(ORG, q.id, user=owner, reason="changed mind")
    with pytest.raises(sw.ServiceError):
        qq.record_acceptance(ORG, q.id, user=owner, accepted_by="Someone else", how="phone")
    assert QuickQuote.query.get(q.id).accepted_by_name == "Dr. Birch"
    order = qq.convert_to_call(ORG, q.id, user=owner)
    with pytest.raises(sw.ServiceError):
        qq.record_decline(ORG, q.id, user=owner, reason="late")
    with pytest.raises(sw.ServiceError):
        qq.edit(ORG, q.id, user=owner, lines=LINES)
    assert QuickQuote.query.get(q.id).status == "CONVERTED"


def test_b_to_a_quote_total_plus_change_equals_invoice_and_payments_cannot_overshoot(app):
    owner = _owner(); worker = _worker_user()
    q = _accepted(owner)
    order = qq.convert_to_call(ORG, q.id, user=owner)
    sw.assign(ORG, order.id, user=owner, assign_to=worker.id, start=datetime(2026, 11, 2, 14, 0))
    sw.technician_advance(ORG, order.id, user=worker, to_status="IN_PROGRESS")
    ch = sj.propose_change(ORG, order.id, user=owner, description="Extra outlet", amount="100", submission_token="c1")
    assert sj.propose_change(ORG, order.id, user=owner, description="Extra outlet", amount="100", submission_token="c1").id == ch.id
    sj.decide_change(ORG, order.id, ch.id, user=owner, approve=True, decided_by="Dr. Birch")
    with pytest.raises(sw.ServiceError, match="already been answered"):
        sj.decide_change(ORG, order.id, ch.id, user=owner, approve=False, decided_by="Dr. Birch", note="no")
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    inv = sj.create_invoice(ORG, order.id, user=owner)
    with pytest.raises(sw.ServiceError, match="already has an invoice"):
        sj.create_invoice(ORG, order.id, user=owner)
    print("TOTAL", inv.subtotal, inv.tax_amount, inv.total)
    assert (inv.subtotal, inv.total) == (D("550.00"), D("621.50"))
    p = sj.record_payment(ORG, order.id, user=owner, amount=str(inv.total), method="CHEQUE", submission_token="p1")
    p2 = sj.record_payment(ORG, order.id, user=owner, amount=str(inv.total), method="CHEQUE", submission_token="p1")
    assert p.id == p2.id
    with pytest.raises(sw.ServiceError):
        sj.record_payment(ORG, order.id, user=owner, amount="1.00", method="CHEQUE", submission_token="p2")
    assert sj.live_invoice(ORG, order.id).amount_paid == inv.total
    with pytest.raises(sw.ServiceError):
        sj.close_out(ORG, order.id, user=owner, expect_basis="stale")
    res = sj.close_out(ORG, order.id, user=owner)
    assert sw.get(ORG, order.id).status == "COMPLETED"
    again = None
    with pytest.raises(sw.ServiceError):
        sj.decide_change(ORG, order.id, ch.id, user=owner, approve=True, decided_by="x")


def test_c_a_change_order_form_sent_twice_makes_one(app, client):
    from tests.test_change_order_review_workflow import _make_client_and_project
    from app.project_controls.models import ChangeOrder
    _owner()
    customer, project = _make_client_and_project()
    data = {"project_id": str(project.id), "title": "Pocket door", "description": "d", "reason": "r", "status": "Draft",
            "tax_percent": "13.00", "submission_token": "co-form-1"}
    client.post("/project-controls/change-orders/new", data=data, follow_redirects=True)
    client.post("/project-controls/change-orders/new", data=data, follow_redirects=True)
    assert ChangeOrder.query.count() == 1
    # a second, deliberate form (new token) is a new change order, and a refused form keeps its token
    client.post("/project-controls/change-orders/new", data=dict(data, title="Pocket door, second opening", submission_token="co-form-2"), follow_redirects=True)
    assert ChangeOrder.query.count() == 2
    bad = client.post("/project-controls/change-orders/new", data=dict(data, title="", submission_token="co-form-3"), follow_redirects=True)
    assert b"co-form-3" in bad.data and ChangeOrder.query.count() == 2
    page = client.get("/project-controls/change-orders/new?project_id=" + str(project.id))
    assert b'name="submission_token"' in page.data


def test_c_a_line_item_form_and_an_approve_and_send_sent_twice_change_things_once(app, client, tmp_path):
    from tests.test_change_order_review_workflow import _make_client_and_project
    from tests.service_forms import co_rev
    from app.project_controls.models import ChangeOrder, ChangeOrderItem
    from app.models.transactional_message import TransactionalMessage
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    _owner()
    customer, project = _make_client_and_project()
    client.post("/project-controls/change-orders/new", data={"project_id": str(project.id), "title": "Door", "description": "d", "reason": "r",
                "status": "Draft", "tax_percent": "13.00", "submission_token": "x1"})
    co = ChangeOrder.query.one()
    form = {**co_rev(co.id), "description": "Door", "entry_type": "charge", "quantity": "1", "unit": "ea", "unit_price": "100"}
    client.post(f"/project-controls/change-orders/{co.id}/items/new", data=form)
    r = client.post(f"/project-controls/change-orders/{co.id}/items/new", data=form, follow_redirects=True)  # the same served form again
    assert ChangeOrderItem.query.filter_by(change_order_id=co.id).count() == 1, "a phone retry added the line twice"
    assert ChangeOrder.query.get(co.id).subtotal == D("100.00")


def _co_form(project, **over):
    return {"project_id": str(project.id), "title": "Lost response door", "description": "Supply door", "reason": "Customer asked",
            "status": "Draft", "tax_percent": "13.00", "markup_percent": "10", **over}


def test_c_a_retry_from_a_session_that_never_saw_the_answer_makes_one(app, client):
    from tests.test_change_order_review_workflow import _make_client_and_project
    from app.project_controls.models import ChangeOrder
    _owner()
    customer, project = _make_client_and_project()
    first = client.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="a1"))
    assert first.status_code == 302 and ChangeOrder.query.count() == 1
    # the response was lost: the phone sends the identical form again, with the session it had BEFORE it was submitted
    fresh = app.test_client()
    fresh = client.application.test_client()
    with client.session_transaction() as s:
        keep = {k: v for k, v in s.items() if k != "co_form_tokens"}
    with fresh.session_transaction() as s:
        s.update(keep)
    again = fresh.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="a1"), follow_redirects=True)
    assert ChangeOrder.query.count() == 1 and b"already saved" in again.data
    # a different word is a different change order; a fresh form with other content is made
    fresh.post("/project-controls/change-orders/new", data=_co_form(project, title="Second door", submission_token="a2"))
    assert ChangeOrder.query.count() == 2


def test_c_an_old_identical_draft_is_not_a_retry_and_a_draft_with_lines_is_not_either(app, client):
    from datetime import datetime, timedelta
    from tests.test_change_order_review_workflow import _make_client_and_project
    from tests.service_forms import co_rev
    from app.project_controls.models import ChangeOrder
    _owner()
    customer, project = _make_client_and_project()
    client.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="b1"))
    co = ChangeOrder.query.one()
    co.created_at = datetime.utcnow() - timedelta(minutes=30)
    db.session.commit()
    client.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="b2"))
    assert ChangeOrder.query.count() == 2  # same words half an hour later is a new, intentional change order
    newest = ChangeOrder.query.order_by(ChangeOrder.id.desc()).first()
    client.post(f"/project-controls/change-orders/{newest.id}/items/new", data={**co_rev(newest.id), "description": "Door", "entry_type": "charge",
                "quantity": "1", "unit": "ea", "unit_price": "100"})
    client.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="b3"))
    assert ChangeOrder.query.count() == 3  # the earlier one now has work on it, so identical words are not a retry of it


@pytest.mark.parametrize("trial", range(3))
def test_c_four_sessions_sending_the_same_form_at_once_make_one_and_other_projects_are_separate(week, trial):
    from tests.test_v2_field_week_from_seed import _login
    from tests.test_v2_quote_customer_answer import _race
    from app.models import Project
    from app.project_controls.models import ChangeOrder
    from app.project_controls import routes as pcr
    seed, out, app, office, tech, public = week
    db.session.expire_all()
    projects = [p for p in Project.query.order_by(Project.id).all() if p.client_id and p.operating_state == "ACTIVE"][:2]
    assert len(projects) == 2, "the seed has two customer projects"
    a, b = projects
    before = ChangeOrder.query.count()
    data = _co_form(a, title=f"Concurrent door {trial}")

    def press():
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        r = c.post("/project-controls/change-orders/new", data=dict(data, submission_token=f"t{trial}"))
        return r.status_code if r.status_code != 200 else __import__("re").findall(rb"(?:alert|flash)[^<]*<[^>]*>([^<]{5,120})", r.data)[:2]
    results = _race([press, press, press, press])
    assert all(r == 302 for r in results), results
    db.session.expire_all()
    assert ChangeOrder.query.filter_by(project_id=a.id, title=f"Concurrent door {trial}").count() == 1
    # the same words on another project are that project's own change order
    c = app.test_client()
    _login(c, app, seed.OFFICE[0])
    c.post("/project-controls/change-orders/new", data=dict(_co_form(b, title=f"Concurrent door {trial}"), submission_token="other"))
    db.session.expire_all()
    assert ChangeOrder.query.filter_by(title=f"Concurrent door {trial}").count() == 2
    assert ChangeOrder.query.count() == before + 2
    # another company never sees this company's draft as its twin
    with app.test_request_context("/", method="POST", data=data):
        assert pcr._co_submission("ORG-OTHER", a.id, None, None, dict(data, submission_token=f"t{trial}"))[0] is None


def test_c_approve_and_send_pressed_twice_sends_once_and_the_total_does_not_move(app, client, tmp_path):
    from pathlib import Path
    from tests.test_change_order_review_workflow import _make_client_and_project
    from tests.service_forms import co_rev
    from app.models.signing import SigningRequest
    from app.project_controls.models import ChangeOrder
    from app.project_controls.services import add_change_order_item
    app.config["MAIL_CAPTURE_ROOT"] = str(tmp_path)
    app.config["CHANGE_ORDER_REVIEWER_EMAIL"] = "ben@brayman.ca"
    _owner()
    _, project = _make_client_and_project()
    client.post("/project-controls/change-orders/new", data=_co_form(project, submission_token="s1"))
    co = ChangeOrder.query.one()
    add_change_order_item(co, description="Door", quantity=1, unit="ls", unit_price=1250)
    client.post(f"/project-controls/change-orders/{co.id}/status", data={**co_rev(co.id), "status": "Pending Approval"})
    db.session.expire_all()
    total = ChangeOrder.query.get(co.id).total
    sent_before = len(list(Path(tmp_path).glob("*.txt")))
    form = {"signer_name": "Sam Example", "signer_email": "sam@example.com", "confirm_ready": "yes", "expiry_days": "14"}
    first = client.post(f"/project-controls/change-orders/{co.id}/approve-and-send", data=form, follow_redirects=True)
    after_first = len(list(Path(tmp_path).glob("*.txt")))
    requests_first = SigningRequest.query.count()
    second = client.post(f"/project-controls/change-orders/{co.id}/approve-and-send", data=form, follow_redirects=True)
    assert SigningRequest.query.count() == requests_first == 1
    assert len(list(Path(tmp_path).glob("*.txt"))) == after_first > sent_before, "the second press sent another email"
    db.session.expire_all()
    assert ChangeOrder.query.get(co.id).total == total == D("1553.75")  # 1250 + 10% markup, then 13% tax
    assert b"already" in second.data.lower()

@pytest.mark.parametrize("markup", ["0.00", "10.00"])
def test_change_order_retry_is_bound_to_form_not_content(app, client, markup):
    from tests.test_change_order_review_workflow import _make_client_and_project
    from app.project_controls.models import ChangeOrder
    from app.project_controls.services import add_change_order_item

    _owner()
    _, project = _make_client_and_project()
    url = "/project-controls/change-orders/new"
    data = _co_form(project, markup_percent=markup, submission_token="one")
    first = client.post(url, data=data)
    assert first.status_code == 302
    assert client.post(url, data=data).location == first.location
    assert client.post(url, data=dict(data, submission_token="two")).location != first.location
    assert ChangeOrder.query.count() == 2
    add_change_order_item(ChangeOrder.query.order_by(ChangeOrder.id).first(),
                          description="Seal", quantity=1, unit="ea", unit_price="100")
    assert client.post(url, data=data).location == first.location
    for changed in (dict(title="Other"), dict(project_id="99999999")):
        assert client.post(url, data=dict(data, **changed)).status_code == 200
    assert ChangeOrder.query.count() == 2


def test_a_form_token_belongs_to_one_call_and_one_kind_of_entry(app):
    from tests.test_v2_service_job_end_to_end import _call, _linked_worker, PNG
    owner = _owner()
    worker = _linked_worker(owner)
    one = _call(owner, worker)
    two = sw.create(ORG, user=owner, client_id=one.client_id, location_id=one.location_id, summary="Second call", assign_to=worker.id,
                    start=datetime(2026, 11, 2, 20, 0))
    sw.technician_advance(ORG, two.id, user=worker, to_status="IN_PROGRESS")
    part = sj.add_part(ORG, one.id, user=worker, description="Igniter", quantity="1", submission_token="tok-1")
    assert sj.add_part(ORG, one.id, user=worker, description="Igniter", quantity="1", submission_token="tok-1").id == part.id  # a true retry
    with pytest.raises(sw.ServiceError, match="already used for something else"):
        sj.add_time(ORG, one.id, user=worker, hours="2", submission_token="tok-1")      # same token, another kind: not a retry
    with pytest.raises(sw.ServiceError, match="already used for something else"):
        sj.add_part(ORG, two.id, user=worker, description="Igniter", quantity="1", submission_token="tok-1")  # another call
    with pytest.raises(sw.ServiceError, match="already used for something else"):
        sj.add_photo(ORG, two.id, user=worker, data=PNG, submission_token="tok-1")
    assert len(sj.entries(ORG, one.id)) == 1 and len(sj.entries(ORG, two.id)) == 0
    # a fresh form (new token) for the same part is a deliberate second entry
    sj.add_part(ORG, one.id, user=worker, description="Igniter", quantity="1", submission_token="tok-2")
    assert len(sj.entries(ORG, one.id, kind="PART")) == 2


@pytest.mark.parametrize("trial", range(3))
def test_b_four_presses_of_one_served_quote_send_form_capture_one_email(week, trial):
    from tests.test_v2_quote_recipient import _mk, _old_form, _captured
    from tests.test_v2_quote_customer_answer import _race
    from tests.test_v2_field_week_from_seed import _login
    seed, out, app, *_ = week
    office = week[3]
    q, c, k = _mk(week, name=f"Concurrent Send {trial}", contact_email=f"conc{trial}@synthetic.test")
    action, data = _old_form(office, q.id)

    def press():
        cl = app.test_client()
        _login(cl, app, seed.OFFICE[0])
        return cl.post(action, data=dict(data)).status_code
    results = _race([press, press, press, press])
    assert all(r in (200, 302) for r in results), results
    db.session.expire_all()
    assert _captured(f"conc{trial}@synthetic.test") == 1



def test_f_a_release_form_from_before_an_undo_cannot_release_the_holdback_again(app, people, job):
    from app.services import accounting as acc
    from app.services import customer_payments as cp
    from tests.test_v2_release68 import _held_invoice
    ben = people["ben"]
    mid = _held_invoice(people, job)
    cp.record_payment(ORG, mid.id, user=ben, amount=str(cp.due_now(ORG, mid)), method="EFT")
    paid = "%.2f" % mid.amount_paid
    old_form = dict(expect_held="588.24", expect_paid=paid, expect_event="0")           # the page as first served
    assert cp.release_holdback(ORG, mid.id, user=ben, **old_form)["replayed"] is False
    assert cp.release_holdback(ORG, mid.id, user=ben, **old_form)["replayed"] is True     # double press: nothing more
    cp.undo_holdback_release(ORG, mid.id, user=ben, reason="Released by mistake")
    with pytest.raises(acc.AccountingError, match="Holdback history changed"):
        cp.release_holdback(ORG, mid.id, user=ben, **old_form)                            # the old tab, after the undo
    assert not cp.holdback_released(ORG, mid) and cp.holdback_amount(ORG, mid) == D("588.24")
    fresh = dict(old_form, expect_event=str(cp.release_event(ORG, mid).id))             # a fresh page is a deliberate second release
    assert cp.release_holdback(ORG, mid.id, user=ben, **fresh)["replayed"] is False
    assert cp.holdback_released(ORG, mid) and cp.due_now(ORG, mid) == D("588.24")
