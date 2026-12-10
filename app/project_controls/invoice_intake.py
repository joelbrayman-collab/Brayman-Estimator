"""New invoices on a change order: include them, or set them aside (10 Dec 2026).

Recorded project costs are an append-only ledger and are never changed here. A decision row says what happened to
each cost when it was offered, so a cost is offered once and an invoice cannot be added to a change order twice.
"""

from __future__ import annotations

from app import db
from app.models.direct_cost_actual import COST_CLASS_LABOUR
from app.project_controls.models import ChangeOrderCostDecision
from app.project_controls.services import ChangeOrderServiceError, add_change_order_item
from app.services.direct_cost_actuals import list_active_direct_cost_actuals

_KIND = {"material": "material", "subcontract": "subcontract", "other_direct": "other"}
_LABEL = {"material": "Material", "subcontract": "Subcontract", "other_direct": "Other direct cost"}


def pending_invoices(change_order):
    """Recorded costs on this project that no change order has decided on yet (labour is not an invoice)."""
    decided = {
        row.actual_id
        for row in ChangeOrderCostDecision.query.filter_by(
            organization_id=change_order.organization_id, project_id=change_order.project_id
        )
    }
    return [
        row
        for row in list_active_direct_cost_actuals(change_order.organization_id, change_order.project_id)
        if row.cost_class != COST_CLASS_LABOUR and row.id not in decided
    ]


def _line_text(actual):
    text = " ".join((actual.note or "").split())
    if not text:
        text = f"{_LABEL.get(actual.cost_class, 'Cost')} {actual.incurred_on:%Y-%m-%d}"
    return text[:140]


def decide_invoices(change_order, actual_ids, *, include: bool, actor: str):
    """Include the chosen pending invoices as change order lines, or set them aside. Returns how many."""
    if change_order.status != "Draft":
        raise ChangeOrderServiceError("Invoices can only be added while the change order is a draft.")
    wanted = {int(x) for x in actual_ids}
    chosen = [row for row in pending_invoices(change_order) if row.id in wanted]
    for actual in chosen:
        if include:
            add_change_order_item(
                change_order,
                description=_line_text(actual),
                quantity=1,
                unit="invoice",
                unit_price=actual.amount,
                cost_kind=_KIND.get(actual.cost_class),
            )
        db.session.add(
            ChangeOrderCostDecision(
                organization_id=change_order.organization_id,
                project_id=change_order.project_id,
                change_order_id=change_order.id,
                actual_id=actual.id,
                decision="included" if include else "excluded",
                decided_by=(actor or "")[:150] or "Unknown",
            )
        )
    db.session.commit()
    return len(chosen)
