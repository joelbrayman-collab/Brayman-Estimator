"""MONITOR V1 live projection (FG-023 Slice A).

Read-only comparison of frozen estimated baseline versus BUILD office actuals.
Does not own actuals. Does not convert Field Events into cost.
No MONITOR snapshot table. No forecast-final GM. No NET PROFIT.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.estimate import AUTO_LOCK_VERSION_STATUSES, Estimate, EstimateVersion
from app.models.proposal import Proposal
from app.project_controls.models import ChangeOrder
from app.services.direct_cost_actuals import (
    actual_cost_by_class,
    actual_direct_cost_to_date,
    last_actual_created_at,
    list_active_direct_cost_actuals,
)
from app.services.estimate_output import version_direct_cost
from app.services.pricing_engine import as_money
from app.services.work_scope import change_order_is_extra_work
from app.presentation.contractor_copy import (
    CO_COST_DELTA_INCLUDED,
    CO_COST_DELTA_NOT_CAPTURED,
)

AUTHORIZED_CO_STATUSES = ("Approved", "Invoiced")
CO_COST_DELTA_COPY = "CO cost delta not stored"
EXTRA_WORK_COST_NONE = "NONE"
EXTRA_WORK_COST_COMPLETE = "COMPLETE"
EXTRA_WORK_COST_NOT_CAPTURED = "NOT_CAPTURED"

BASELINE_COMPLETE = "COMPLETE"
BASELINE_MISSING_CUSTOMER_COMMITMENT = "MISSING_CUSTOMER_COMMITMENT"
BASELINE_MISSING_ORIGINAL_BASELINE = "MISSING_ORIGINAL_BASELINE"
BASELINE_AMBIGUOUS_COMMITMENT = "AMBIGUOUS_COMMITMENT"

ACTUALS_MISSING = "MISSING_ACTUALS"
ACTUALS_PRESENT = "PRESENT"


def _gross_margin(cost, revenue):
    if cost is None or revenue is None:
        return None
    denominator = Decimal(revenue)
    if denominator == 0:
        return None
    return Decimal("1") - (Decimal(cost) / denominator)


def _version_is_locked(version: EstimateVersion | None) -> bool:
    if version is None:
        return False
    return bool(version.is_locked) or version.status in AUTO_LOCK_VERSION_STATUSES


def _accepted_proposals(project):
    return (
        Proposal.query.join(Estimate, Proposal.estimate_id == Estimate.id)
        .filter(
            Estimate.project_id == project.id,
            Proposal.status == "Accepted",
        )
        .order_by(Proposal.id.asc())
        .all()
    )


def _authorized_change_orders(project):
    return (
        ChangeOrder.query.filter(
            ChangeOrder.project_id == project.id,
            ChangeOrder.status.in_(AUTHORIZED_CO_STATUSES),
        )
        .order_by(ChangeOrder.id.asc())
        .all()
    )


def _approved_co_revenue_delta(change_orders) -> Decimal:
    total = Decimal("0")
    for change_order in change_orders:
        total += Decimal(change_order.subtotal or 0) + Decimal(
            change_order.markup or 0
        )
    return as_money(total)


def _empty_monitor(*, actuals_state=ACTUALS_MISSING, baseline_state=BASELINE_MISSING_CUSTOMER_COMMITMENT):
    return {
        "original_estimated_direct_cost": None,
        "original_estimated_pre_tax_selling_price": None,
        "estimated_gm": None,
        "approved_co_revenue_delta": Decimal("0.00"),
        "authorized_co_ids": [],
        "authorized_co_count": 0,
        "current_authorized_estimated_cost": None,
        "current_authorized_pre_tax_revenue": None,
        "actual_direct_cost_to_date": None,
        "actual_cost_by_class": None,
        "actual_to_date_gm": None,
        "gm_variance": None,
        "actuals_state": actuals_state,
        "baseline_state": baseline_state,
        "unlocked_source": None,
        "provenance": {
            "source_estimate_version_id": None,
            "pricing_snapshot_id": None,
            "accepted_proposal_id": None,
            "authorized_co_ids": [],
            "last_actual_created_at": None,
        },
        "current_actuals": [],
        "co_cost_delta_stored": False,
        "co_cost_delta_copy": CO_COST_DELTA_COPY,
        "extra_work_internal_cost_state": EXTRA_WORK_COST_NONE,
        "extra_work_approved_internal_direct_cost": None,
    }


def assemble_monitor_v1(project, organization_id: str) -> dict:
    if project is None or project.organization_id != organization_id:
        return _empty_monitor()

    authorized = _authorized_change_orders(project)
    authorized_ids = [change_order.id for change_order in authorized]
    co_delta = _approved_co_revenue_delta(authorized)
    extra_work_cos = [
        change_order
        for change_order in authorized
        if change_order_is_extra_work(
            change_order, organization_id=organization_id
        )
    ]
    extra_work_internal_cost_state = EXTRA_WORK_COST_NONE
    extra_work_approved_internal_direct_cost = None
    extra_copy = CO_COST_DELTA_COPY
    extra_stored = False
    if extra_work_cos:
        if any(
            change_order.approved_internal_direct_cost is None
            for change_order in extra_work_cos
        ):
            extra_work_internal_cost_state = EXTRA_WORK_COST_NOT_CAPTURED
            extra_copy = CO_COST_DELTA_NOT_CAPTURED
        else:
            extra_work_internal_cost_state = EXTRA_WORK_COST_COMPLETE
            extra_total = Decimal("0")
            for change_order in extra_work_cos:
                extra_total += Decimal(change_order.approved_internal_direct_cost)
            extra_work_approved_internal_direct_cost = as_money(extra_total)
            extra_copy = CO_COST_DELTA_INCLUDED
            extra_stored = True

    accepted = _accepted_proposals(project)
    baseline_state = BASELINE_COMPLETE
    original_dc = None
    original_selling = None
    source_version_id = None
    snapshot_id = None
    accepted_proposal_id = None
    unlocked_source = None

    if len(accepted) == 0:
        baseline_state = BASELINE_MISSING_CUSTOMER_COMMITMENT
    elif len(accepted) > 1:
        baseline_state = BASELINE_AMBIGUOUS_COMMITMENT
    else:
        proposal = accepted[0]
        accepted_proposal_id = proposal.id
        source_version_id = proposal.estimate_version_id
        version = None
        if source_version_id is not None:
            version = EstimateVersion.query.filter_by(id=source_version_id).first()
            if version is not None and version.estimate.project_id != project.id:
                version = None
        if version is None or not _version_is_locked(version):
            baseline_state = BASELINE_MISSING_ORIGINAL_BASELINE
            if version is not None:
                # The accepted proposal's estimate exists but is not locked yet: the hub
                # offers the existing lock step instead of a dead end (V1 workflow, 15 Oct).
                unlocked_source = {
                    "estimate_id": version.estimate_id,
                    "version_id": version.id,
                    "label": version.display_label,
                    "estimate_number": version.estimate.estimate_number,
                }
        else:
            snapshot = getattr(version, "pricing_snapshot", None)
            if snapshot is not None:
                original_dc = as_money(snapshot.direct_cost_basis)
                original_selling = as_money(snapshot.pre_tax_selling_price)
                snapshot_id = snapshot.id
            else:
                original_dc = version_direct_cost(version)
                original_selling = as_money(
                    Decimal(proposal.subtotal or 0)
                    + Decimal(proposal.overhead_amount or 0)
                    + Decimal(proposal.profit_amount or 0)
                )

    estimated_gm = _gross_margin(original_dc, original_selling)
    current_authorized_estimated_cost = original_dc
    if (
        extra_work_internal_cost_state == EXTRA_WORK_COST_COMPLETE
        and original_dc is not None
        and extra_work_approved_internal_direct_cost is not None
    ):
        current_authorized_estimated_cost = as_money(
            original_dc + extra_work_approved_internal_direct_cost
        )
    current_authorized_pre_tax_revenue = None
    if original_selling is not None:
        current_authorized_pre_tax_revenue = as_money(original_selling + co_delta)

    actual_total = actual_direct_cost_to_date(organization_id, project.id)
    class_totals = actual_cost_by_class(organization_id, project.id)
    current_actuals = list_active_direct_cost_actuals(organization_id, project.id)
    if actual_total is None:
        actuals_state = ACTUALS_MISSING
        actual_to_date_gm = None
    else:
        actuals_state = ACTUALS_PRESENT
        actual_to_date_gm = _gross_margin(
            actual_total, current_authorized_pre_tax_revenue
        )

    gm_variance = None
    if estimated_gm is not None and actual_to_date_gm is not None:
        gm_variance = actual_to_date_gm - estimated_gm

    with_time = job_cost_with_approved_time(organization_id, project.id, class_totals,
                                            current_authorized_pre_tax_revenue)

    return {
        "original_estimated_direct_cost": original_dc,
        "original_estimated_pre_tax_selling_price": original_selling,
        "estimated_gm": estimated_gm,
        "approved_co_revenue_delta": co_delta,
        "authorized_co_ids": authorized_ids,
        "authorized_co_count": len(authorized_ids),
        "current_authorized_estimated_cost": current_authorized_estimated_cost,
        "current_authorized_pre_tax_revenue": current_authorized_pre_tax_revenue,
        "actual_direct_cost_to_date": actual_total,
        "actual_cost_by_class": class_totals,
        "actual_to_date_gm": actual_to_date_gm,
        "gm_variance": gm_variance,
        "with_approved_time": with_time,
        "actuals_state": actuals_state,
        "baseline_state": baseline_state,
        "unlocked_source": unlocked_source,
        "provenance": {
            "source_estimate_version_id": source_version_id
            if len(accepted) == 1
            else None,
            "pricing_snapshot_id": snapshot_id
            if baseline_state == BASELINE_COMPLETE
            else None,
            "accepted_proposal_id": accepted_proposal_id,
            "authorized_co_ids": authorized_ids,
            "last_actual_created_at": last_actual_created_at(
                organization_id, project.id
            ),
        },
        "current_actuals": current_actuals,
        "co_cost_delta_stored": extra_stored,
        "co_cost_delta_copy": extra_copy,
        "extra_work_internal_cost_state": extra_work_internal_cost_state,
        "extra_work_approved_internal_direct_cost": extra_work_approved_internal_direct_cost,
    }


def approved_receipt_cost(organization_id, project_id):
    """Cost of the job's APPROVED Field receipts, before HST (the company recovers it), each receipt once: the receipt
    record is the only source, so a receipt cannot be counted twice by being reviewed, approved or synced. Receipts
    that are new, flagged or only reviewed, and Shop / Company expenses, are not job cost. Returns (amount, count)."""
    from app.models.field_operations import RECEIPT_READY, RECEIPT_SYNCED, SCOPE_PROJECT, FieldReceipt

    rows = FieldReceipt.query.filter(FieldReceipt.organization_id == organization_id,
                                     FieldReceipt.project_id == project_id,
                                     FieldReceipt.expense_scope == SCOPE_PROJECT,
                                     FieldReceipt.status.in_((RECEIPT_READY, RECEIPT_SYNCED))).all()
    total = Decimal("0")
    for row in rows:
        before_tax = row.subtotal if row.subtotal is not None else (Decimal(row.total or 0) - Decimal(row.tax_amount or 0))
        total += Decimal(before_tax or 0)
    return as_money(total), len(rows)


def posted_direct_costs(organization_id, project_id, class_totals=None) -> dict:
    """The job's POSTED direct costs, each once: recorded direct-cost actuals (labour typed in is left out, because approved
    time is the labour) plus approved Field receipts before HST. A commitment (approved subcontract, placed order) is not a
    posted cost and is never counted here. The one source for the monitor and the package report."""
    from app.services.direct_cost_actuals import actual_cost_by_class

    if class_totals is None:
        class_totals = actual_cost_by_class(organization_id, project_id)
    others = Decimal("0")
    entered_labour = Decimal("0")
    for cost_class, amount in (class_totals or {}).items():
        if amount is None:
            continue
        if cost_class == "labour":
            entered_labour = Decimal(amount)
        else:
            others += Decimal(amount)
    receipt_cost, receipt_count = approved_receipt_cost(organization_id, project_id)
    return {"other_costs": as_money(others), "entered_labour_left_out": as_money(entered_labour),
            "receipt_cost": receipt_cost, "receipt_count": receipt_count,
            "posted_total": as_money(others + receipt_cost), "any": bool(class_totals) or receipt_count > 0}


def job_cost_with_approved_time(organization_id, project_id, class_totals, revenue):
    """Job cost to date counting crew labour once (Joel, 22 Oct 2026): labour comes from APPROVED time x the
    company costing rate (the Project page's Labour table); material, subcontract and other direct costs come
    from the recorded actuals. Labour typed in as a direct cost is shown but left out, so it is never counted
    twice. The original estimate is not touched. Read only."""
    from app.services.project_performance import assemble_project_labour_cost

    try:
        labour = assemble_project_labour_cost(organization_id, project_id)
    except Exception:  # noqa: BLE001 - a read-only figure never breaks the page
        return None
    gaps = labour.get("coverage_gaps") or []
    if gaps:
        # V2-007: margin needs a complete, in-force person rate on every approved hour. Say exactly what is missing.
        from app.services.employee_rates import GAP_WORDS

        by_reason = {}
        for g in gaps:
            by_reason[g["reason"]] = by_reason.get(g["reason"], Decimal("0")) + Decimal(str(g["hours"]))
        return {"state": "INCOMPLETE", "labour_hours": labour["total"]["actual_hours"],
                "gap_hours": sum(by_reason.values(), Decimal("0")),
                "gaps": [{"reason": r, "hours": h, "words": GAP_WORDS[r]} for r, h in sorted(by_reason.items())]}
    if labour["total"]["unrated_hours"] > 0:
        return {"state": "NO_RATE", "labour_hours": labour["total"]["actual_hours"]}
    posted = posted_direct_costs(organization_id, project_id, class_totals)
    others, entered_labour = posted["other_costs"], posted["entered_labour_left_out"]
    labour_cost = labour["total"]["actual_cost"] or Decimal("0")
    receipt_cost, receipt_count = posted["receipt_cost"], posted["receipt_count"]
    total = as_money(others + labour_cost + receipt_cost)
    return {"state": "OK", "labour_hours": labour["total"]["actual_hours"], "labour_cost": as_money(labour_cost),
            "receipt_cost": receipt_cost, "receipt_count": receipt_count,
            "other_costs": as_money(others), "entered_labour_left_out": as_money(entered_labour),
            "total": total, "gm": _gross_margin(total, revenue) if total else None,
            "waiting_hours": labour["total"]["waiting_hours"]}



def preview_completion_cost(monitor, *, outstanding, remaining):
    """Read-only estimate. Both remaining amounts must be explicit, including zero."""
    from app.services.money_input import STORED_MAX, parse_decimal

    actual = monitor.get("with_approved_time") or {}
    revenue = monitor.get("current_authorized_pre_tax_revenue")
    if revenue is None or actual.get("state") != "OK" or actual.get("total") is None or actual.get("waiting_hours"):
        return None
    open_cost = parse_decimal(outstanding, "Open commitments", allow_zero=True, maximum=STORED_MAX)
    uncommitted = parse_decimal(remaining, "Other work left", allow_zero=True, maximum=STORED_MAX)
    cost = as_money(actual["total"] + open_cost + uncommitted)
    return {"revenue": revenue, "cost": cost, "profit": revenue - cost,
            "margin": _gross_margin(cost, revenue), "actual": actual["total"],
            "outstanding": open_cost, "remaining": uncommitted}
