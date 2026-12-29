"""V2-006: Field time and parts through Office approval and close-out: a repeated press records nothing twice."""
from __future__ import annotations

from tests.service_forms import current_state as _state, confirm_args as _confirm_args
import pytest

from app import db
from app.models.service_work_order import ServiceWorkOrderEvent
from app.services import service_job as sj
from app.services import service_work_orders as sw
from tests.test_v2_service_job_end_to_end import ORG, _call, _linked_worker, _owner, DAY, app, client  # noqa: F401


def _events(order_id, text):
    db.session.expire_all()
    return [e for e in ServiceWorkOrderEvent.query.filter_by(work_order_id=order_id).all()
            if text in (e.note or "") or text in (e.action or "")]


def test_a_repeated_review_or_closeout_records_nothing_twice(app):
    owner = _owner()
    worker = _linked_worker(owner)
    order = _call(owner, worker, mode="FLAT_RATE", flat="100")
    t = sj.add_time(ORG, order.id, user=worker, hours="1.5", work_date=DAY, submission_token="tok-1")
    assert sj.add_time(ORG, order.id, user=worker, hours="1.5", work_date=DAY, submission_token="tok-1").id == t.id
    assert len(sj.entries(ORG, order.id, kind="TIME")) == 1
    # A bad Field hour posts nothing; the corrected one works.
    for bad in ["1_5", "1,5", "\u0661", "25", "0", "-1", "1e1"]:
        with pytest.raises(sw.ServiceError):
            sj.add_time(ORG, order.id, user=worker, hours=bad, work_date=DAY, submission_token=f"bad-{bad}")
    assert len(sj.entries(ORG, order.id, kind="TIME")) == 1
    sw.technician_advance(ORG, order.id, user=worker, to_status="AWAITING_APPROVAL")
    sj.confirm_with_customer(ORG, order.id, user=owner, approved_by_name="Dr. Birch", **_confirm_args(order.id))
    # Office approves; the same approval again is a no-op; the opposite decision is refused.
    first = sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    reviewed_at = first.reviewed_at
    again = sj.review_entry(ORG, order.id, t.id, user=owner, approve=True)
    assert again.id == t.id and again.reviewed_at == reviewed_at
    assert len(_events(order.id, "entry approved")) == 1
    with pytest.raises(sw.ServiceError, match="already been reviewed"):
        sj.review_entry(ORG, order.id, t.id, user=owner, approve=False, note="changed my mind")
    assert sj.entries(ORG, order.id, kind="TIME")[0].status == "APPROVED"
    sj.create_invoice(ORG, order.id, user=owner, tax_percent="0")
    # Close-out with a balance needs the acknowledgement; once closed, a second press changes nothing.
    with pytest.raises(sw.ServiceError, match="still owing"):
        sj.close_out(ORG, order.id, user=owner)
    sj.close_out(ORG, order.id, user=owner, accept_balance_owing=True)
    done = len(_events(order.id, "Closed out"))
    assert done == 1
    sj.close_out(ORG, order.id, user=owner, accept_balance_owing=True)
    sj.close_out(ORG, order.id, user=owner)
    assert len(_events(order.id, "Closed out")) == 1
    assert sw.get(ORG, order.id).status == "COMPLETED"
