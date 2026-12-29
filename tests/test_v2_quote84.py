"""V2-006 quote84 (section 6 B): a quick quote becomes exactly one service call however many times the office retries: after a
declined quote is quoted again, after a refused conversion is fixed, after a conversion that stopped half way, and when two
tabs press Make the call. Synthetic only."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

from app import db
from app.models.company_admin import ClientLocation
from app.models.quick_quote import QuickQuote
from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent
from app.services import quick_quotes as qq
from app.services import service_work_orders as sw
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_change_order_review_workflow import app, client  # noqa: F401
from tests.test_fg042_m1_employee_link_dated_rate import _owner, _worker_user  # noqa: F401
from tests.test_v2_027_quick_quote_to_call import LINES, _party


def _accepted(owner, *, token="q-84", summary="Replace two outlets"):
    c, loc, contact = _party()
    q = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary=summary,
                  lines=LINES, tax_percent="13", submission_token=token)
    qq.mark_sent(ORG, q.id, user=owner)
    qq.record_acceptance(ORG, q.id, user=owner, accepted_by="Dr. Birch", how="Replied by email")
    return q, loc, contact


def _calls():
    return ServiceWorkOrder.query.filter_by(organization_id=ORG).count()


def _from_quote_events(order):
    return ServiceWorkOrderEvent.query.filter_by(work_order_id=order.id, action="from quote").count()


def test_a_declined_quote_quoted_again_converts_to_its_own_single_call_and_never_touches_the_first(app):
    owner = _owner()
    c, loc, contact = _party()
    first = qq.create(ORG, user=owner, client_id=c.id, location_id=loc.id, contact_id=contact.id, summary="Outlets",
                      lines=LINES, submission_token="q-first")
    qq.mark_sent(ORG, first.id, user=owner)
    qq.record_decline(ORG, first.id, user=owner, reason="Too dear")
    with pytest.raises(sw.ServiceError):
        qq.convert_to_call(ORG, first.id, user=owner)  # a declined quote never becomes a call
    again = qq.quote_again(ORG, first.id, user=owner)
    assert qq.quote_again(ORG, first.id, user=owner).id == again.id  # a retry of "quote again" is the same draft
    qq.mark_sent(ORG, again.id, user=owner)
    qq.record_acceptance(ORG, again.id, user=owner, accepted_by="Dr. Birch", how="Phone")
    one = qq.convert_to_call(ORG, again.id, user=owner)
    two = qq.convert_to_call(ORG, again.id, user=owner)
    assert one.id == two.id and two.replayed and _calls() == 1
    assert QuickQuote.query.get(first.id).status == "DECLINED" and QuickQuote.query.get(first.id).work_order_id is None
    assert QuickQuote.query.get(again.id).work_order_id == one.id and _from_quote_events(one) == 1


def test_a_refused_conversion_then_the_fix_then_two_retries_makes_one_call(app):
    owner = _owner()
    q, loc, contact = _accepted(owner)
    loc.is_active = False
    db.session.commit()
    for _ in range(2):
        with pytest.raises(sw.ServiceError, match="Nothing was made"):
            qq.convert_to_call(ORG, q.id, user=owner)
    assert _calls() == 0 and QuickQuote.query.get(q.id).status == "ACCEPTED"
    loc.is_active = True
    db.session.commit()
    a = qq.convert_to_call(ORG, q.id, user=owner)
    b = qq.convert_to_call(ORG, q.id, user=owner)
    assert a.id == b.id and _calls() == 1 and _from_quote_events(a) == 1


def test_a_conversion_that_stopped_half_way_is_finished_by_the_retry_with_the_same_call_and_its_history(app, monkeypatch):
    owner = _owner()
    q, _loc, _contact = _accepted(owner)
    real = sw.set_pricing
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sw.ServiceError("The price could not be set. Try again.")
        return real(*a, **k)

    monkeypatch.setattr(sw, "set_pricing", flaky)
    with pytest.raises(sw.ServiceError):
        qq.convert_to_call(ORG, q.id, user=owner)
    half = ServiceWorkOrder.query.filter_by(organization_id=ORG).one()
    assert QuickQuote.query.get(q.id).status == "ACCEPTED" and half.pricing_mode is None
    done = qq.convert_to_call(ORG, q.id, user=owner)
    assert done.id == half.id and _calls() == 1
    db.session.expire_all()
    done = db.session.get(ServiceWorkOrder, done.id)
    assert done.pricing_mode == "FLAT_RATE" and done.flat_rate_amount == D("450.00")
    assert QuickQuote.query.get(q.id).status == "CONVERTED" and QuickQuote.query.get(q.id).work_order_id == done.id
    assert _from_quote_events(done) == 1, "the retry that finished the conversion must still record where the call came from"
    assert qq.convert_to_call(ORG, q.id, user=owner).id == done.id and _from_quote_events(done) == 1


def test_a_stale_second_tab_neither_makes_a_second_call_nor_redispatches_the_first(app):
    owner = _owner()
    worker = _worker_user()
    q, _loc, _contact = _accepted(owner)
    import datetime
    first = qq.convert_to_call(ORG, q.id, user=owner, assign_to=worker.id, start=datetime.datetime(2026, 11, 2, 14, 0))
    events = ServiceWorkOrderEvent.query.filter_by(work_order_id=first.id).count()
    stale = qq.convert_to_call(ORG, q.id, user=owner, assign_to=None, start=datetime.datetime(2026, 11, 9, 9, 0), confirm_conflict=True)
    db.session.expire_all()
    assert stale.id == first.id and stale.replayed and _calls() == 1
    again = db.session.get(ServiceWorkOrder, first.id)
    assert again.assigned_user_id == worker.id and again.scheduled_start == datetime.datetime(2026, 11, 2, 14, 0)
    assert ServiceWorkOrderEvent.query.filter_by(work_order_id=first.id).count() == events
