"""V2-006 closeout: the project close review warns about every supplier order that is still unresolved (placed, confirmed or with a
reported problem) whatever its delivery date, including an overdue one, and never lists a delivered or cancelled order or another
job's order. The notice only informs: closing is still allowed and nothing is cancelled, changed or sent. Synthetic rendered pages."""
from __future__ import annotations

from datetime import timedelta

import pytest
from lxml import html as lxml_html

from app import db
from app.models.supplier_portal import SupplierPurchaseOrder, SupplierRequestEvent
from app.services.local_time import local_today
from tests.test_core_close_close_reopen_fg035 import _make_owner
from tests.test_deck_takeoff_workflow import _setup, app, client  # noqa: F401
from tests.test_supplier_hub import DARCY, SIGN, _fresh_login_per_request, _give_sign_in, _supplier_client  # noqa: F401
from tests.test_v2_purchase_order_address_after_site_change import _place


def _notice(client, pid):
    page = lxml_html.fromstring(client.get(f"/projects/{pid}/close").data)
    found = page.xpath("//*[@data-open-orders]")
    return (int(found[0].get("data-open-orders")), found[0].text_content()) if found else (0, "")


@pytest.mark.parametrize("status,days,listed", [
    ("PLACED", 5, True), ("PLACED", -3, True),
    ("CONFIRMED", 5, True), ("CONFIRMED", 0, True), ("CONFIRMED", -3, True),
    ("PROBLEM", 5, True), ("PROBLEM", -3, True), ("PROBLEM", None, True),
    ("DELIVERED", -3, False), ("CANCELLED", 5, False),
])
def test_the_close_review_lists_every_unresolved_order_and_only_those(app, client, status, days, listed):
    project, other, account = _setup()
    pid, other_id = project.id, other.id
    _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    oid, number = order.id, order.number
    order.status = status
    order.scheduled_date = None if days is None else local_today() + timedelta(days=days)
    db.session.commit()
    _make_owner()
    count, text = _notice(client, pid)
    assert (count == 1 and number in text) is listed, (status, days, count, text)
    assert _notice(client, other_id) == (0, "")                                      # another job's page never shows it


def test_the_notice_is_only_a_notice_closing_still_works_and_changes_nothing(app, client):
    from app.services.project_operating_lifecycle import close_project

    project, _other, account = _setup()
    pid = project.id
    share_id, _supplier = _place(app, client, project, account)
    order = SupplierPurchaseOrder.query.one()
    oid = order.id
    order.status, order.scheduled_date = "PROBLEM", local_today() - timedelta(days=2)
    db.session.commit()
    user, _membership = _make_owner()
    events = SupplierRequestEvent.query.filter_by(share_id=share_id).count()
    assert _notice(client, pid)[0] == 1
    close_project(db.session.get(type(project), pid), user)
    db.session.expire_all()
    assert db.session.get(type(project), pid).operating_state == "CLOSED"
    row = db.session.get(SupplierPurchaseOrder, oid)
    assert row.status == "PROBLEM" and row.scheduled_date == local_today() - timedelta(days=2)    # nothing cancelled or rescheduled
    assert SupplierRequestEvent.query.filter_by(share_id=share_id).count() == events               # nothing sent or recorded
