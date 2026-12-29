"""Field delivery receipts: partial, short, damaged, a stale second tab, correction, roles and companies. Synthetic only."""
from __future__ import annotations

import uuid
from decimal import Decimal

from app import db
from app.models import DeliveryConfirmation
from app.services import delivery_confirmations as D
from app.services.direct_cost_actuals import actual_direct_cost_to_date
from tests.test_magnificent_seven import Person, _fresh, env  # noqa: F401


def _url(facts):
    return f"/field/projects/{facts['project'].id}/deliveries/{facts['order'].id}"


def _rows():
    db.session.expire_all()
    return DeliveryConfirmation.query.order_by(DeliveryConfirmation.id).all()


def test_a_stale_second_tab_cannot_add_a_zero_receipt_after_everything_was_counted(env):
    app, facts = env
    k = Person(app, "kevin")
    order = facts["order"]
    order.status = "PLACED"  # the supplier has not confirmed in the app, so counting everything does not close the order
    db.session.commit()
    first = str(uuid.uuid4())
    k.flash_after(_url(facts), {"outcome": "RECEIVED", "client_uuid": first})
    assert len(_rows()) == 1 and not D.outstanding(_fresh(type(order), order.id))
    # the same press again (same id) is the same receipt; a second tab (new id) is refused plainly; neither adds a row
    assert "already been counted" not in k.flash_after(_url(facts), {"outcome": "RECEIVED", "client_uuid": first})
    page = k.flash_after(_url(facts), {"outcome": "RECEIVED", "client_uuid": str(uuid.uuid4())})
    assert "already been counted on site" in page and "Nothing was recorded" in page
    assert len(_rows()) == 1


def test_partial_short_then_a_stale_repeat_is_refused_and_the_rest_closes_the_order_with_each_line_counted_once(env):
    app, facts = env
    k, ben = Person(app, "kevin"), Person(app, "ben")
    order = facts["order"]
    ordered = {l["number"]: l["ordered"] for l in D.field_lines(order)}
    body = {"outcome": "SHORT", "received_1": "35", "received_2": "60", "note": "5 boards short"}
    k.flash_after(_url(facts), {**body, "client_uuid": str(uuid.uuid4())})
    stale = k.flash_after(_url(facts), {**body, "client_uuid": str(uuid.uuid4())})  # the old tab, a different page id
    assert "more than the 5 still to come" in stale and "Nothing was recorded" in stale
    assert len(_rows()) == 1
    short = _rows()[0]
    ben.post(f"/operations/deliveries/{short.id}", data={"resolution": "REST_COMING", "note": "Friday"})
    k.flash_after(_url(facts), {"outcome": "RECEIVED", "received_1": "5", "client_uuid": str(uuid.uuid4())})
    order = _fresh(type(order), order.id)
    assert order.status == "DELIVERED" and len(_rows()) == 2
    assert D.received_by_line(order) == {n: Decimal(str(q)) for n, q in ordered.items()}  # each line exactly once, never doubled


def test_damaged_pieces_are_not_counted_and_the_correction_is_the_office_closing_it_with_a_reason(env):
    app, facts = env
    k, ben = Person(app, "kevin"), Person(app, "ben")
    order = facts["order"]
    k.flash_after(_url(facts), {"outcome": "DAMAGED", "received_1": "40", "damaged_1": "2", "received_2": "60", "note": "2 split",
                                "client_uuid": str(uuid.uuid4())})
    row = _rows()[0]
    assert D.received_by_line(_fresh(type(order), order.id))[1] == Decimal("38")
    assert _fresh(type(order), order.id).status != "DELIVERED"
    assert "Say why" in ben.flash_after(f"/operations/deliveries/{row.id}", {"resolution": "ACCEPT_CLOSE"})
    ben.post(f"/operations/deliveries/{row.id}", data={"resolution": "ACCEPT_CLOSE", "note": "Credit agreed"})
    assert _fresh(type(order), order.id).status == "DELIVERED"
    again = ben.flash_after(f"/operations/deliveries/{row.id}", {"resolution": "ACCEPT_CLOSE", "note": "twice"})
    assert "already resolved" in again


def test_deliveries_post_no_cost_by_themselves_so_the_job_cost_is_only_what_the_office_enters_once(env):
    app, facts = env
    k = Person(app, "kevin")
    before = actual_direct_cost_to_date(facts["project"].organization_id, facts["project"].id)
    k.flash_after(_url(facts), {"outcome": "SHORT", "received_1": "35", "received_2": "60", "note": "short",
                                "client_uuid": str(uuid.uuid4())})
    assert actual_direct_cost_to_date(facts["project"].organization_id, facts["project"].id) == before


def test_the_supplier_login_and_another_company_cannot_confirm_a_delivery_and_nothing_changes(env):
    app, facts = env
    for who in ("darcy", "other"):
        p = Person(app, who)
        r = p.http.post(_url(facts), data={"outcome": "RECEIVED", "client_uuid": str(uuid.uuid4())})
        assert r.status_code in (302, 401, 403, 404), (who, r.status_code)
        if r.status_code == 302:
            assert any(w in r.headers["Location"] for w in ("login", "supplier", "/field/choose"))  # sent away, not into the job
    assert _rows() == []
