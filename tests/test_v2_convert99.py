"""Quick quote to service call under simultaneous presses from independent office clients on a real file database: Make the call
pressed by several clients at once makes exactly one call (and no stray project), a retry afterwards is a replay, an acceptance
racing a conversion leaves one coherent state. Synthetic only."""
from __future__ import annotations

import threading

import pytest

from tests.test_v2_field_week_from_seed import week, _login  # noqa: F401
from tests.test_v2_quote_recipient import _mk


def _clients(week, n):
    seed, out, app, *_ = week
    result = []
    for _ in range(n):
        c = app.test_client()
        _login(c, app, seed.OFFICE[0])
        result.append(c)
    return result


def _race(app, jobs):
    barrier, out, errors = threading.Barrier(len(jobs)), [None] * len(jobs), []

    def go(i):
        barrier.wait(timeout=20)
        try:
            with app.app_context():
                out[i] = jobs[i]()
        except Exception as exc:  # reported, never swallowed
            errors.append(repr(exc)[:300])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    assert not errors, errors
    return out


def _accepted(week, name):
    from app.models.user import User
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG

    q, c, k = _mk(week, name=name)
    user = User.query.filter_by(email=week[0].OFFICE[0]).one()
    qq.mark_sent(ORG, q.id, user=user)
    qq.record_acceptance(ORG, q.id, user=user, accepted_by="Dr. Birch", how="Phone")
    return q, c


def _counts(q):
    from app import db
    from app.models import Project
    from app.models.quick_quote import QuickQuote
    from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent

    db.session.expire_all()
    quote = db.session.get(QuickQuote, q.id)
    orders = ServiceWorkOrder.query.filter_by(client_id=quote.client_id).all()
    events = sum(ServiceWorkOrderEvent.query.filter_by(work_order_id=o.id, action="from quote").count() for o in orders)
    return quote, orders, events, Project.query.filter_by(client_id=quote.client_id).count()


@pytest.mark.parametrize("presses", [2, 4])
def test_make_the_call_pressed_at_once_by_independent_clients_makes_one_call_and_no_project(week, presses):
    q, _c = _accepted(week, f"Convert Race {presses}")
    qid = q.id
    clients = _clients(week, presses)
    codes = _race(week[2], [(lambda c=c: c.post(f"/service/quotes/{qid}/convert", data={}).status_code) for c in clients])
    assert all(code in (200, 302) for code in codes), codes
    quote, orders, events, projects = _counts(q)
    assert quote.status == "CONVERTED" and len(orders) == 1 and quote.work_order_id == orders[0].id
    assert events == 1 and projects == 0                          # one "from quote" line, and no stray project made for it
    again = clients[0].post(f"/service/quotes/{qid}/convert", data={}, follow_redirects=True)
    assert b"Nothing was made twice" in again.data and len(_counts(q)[1]) == 1


def test_a_conversion_racing_a_second_office_acceptance_leaves_one_converted_quote(week):
    from app.models.user import User
    from app.services import quick_quotes as qq
    from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG

    q, _c = _accepted(week, "Convert vs Accept")
    qid = q.id
    clients = _clients(week, 2)
    user_id = User.query.filter_by(email=week[0].OFFICE[0]).one().id

    def accept_again():
        try:
            qq.record_acceptance(ORG, qid, user=User.query.get(user_id), accepted_by="Dr. Birch", how="Phone again")
            return "ok"
        except Exception as exc:  # a refusal is a valid outcome
            return type(exc).__name__

    out = _race(week[2], [lambda: clients[0].post(f"/service/quotes/{qid}/convert", data={}).status_code, accept_again])
    assert out[0] in (200, 302)
    quote, orders, events, projects = _counts(q)
    assert len(orders) == 1 and events == 1 and projects == 0 and quote.status == "CONVERTED"
