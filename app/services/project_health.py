"""Project home health bars (Joel, 9 Dec 2026): % of budget used and an on-track signal.

Read-only. Uses the existing MONITOR projection (actual direct cost to date) and the existing locked estimate
version for the budget. Owns no data and writes nothing.
Budget = current authorized estimated direct cost when a customer commitment is recorded, otherwise the direct
cost of the project's locked (approved) estimate version. Change orders count only through MONITOR.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.estimate import Estimate, EstimateVersion
from app.services.estimate_output import version_direct_cost
from app.services.monitor import _version_is_locked, assemble_monitor_v1
from app.services.pricing_engine import as_money

GREEN = "green"
YELLOW = "yellow"
RED = "red"
NONE = "none"

WATCH_AT = Decimal("85")   # budget used, %: project needs attention
LOSS_AT = Decimal("100")   # budget used, %: spending has passed the budget
MARGIN_WATCH_POINTS = Decimal("5")  # margin below plan by more than this many points: needs attention


def _locked_estimate_cost(project):
    versions = (EstimateVersion.query.join(Estimate, EstimateVersion.estimate_id == Estimate.id)
                .filter(Estimate.project_id == project.id).order_by(EstimateVersion.id.desc()).all())
    for version in versions:
        if _version_is_locked(version):
            snapshot = getattr(version, "pricing_snapshot", None)
            selling = as_money(snapshot.pre_tax_selling_price) if snapshot is not None else None
            return as_money(version_direct_cost(version)), version.display_label, selling
    return None, None, None


def assemble_project_health(project, organization_id: str) -> dict:
    monitor = assemble_monitor_v1(project, organization_id)
    budget = monitor.get("current_authorized_estimated_cost")
    source = "customer commitment and approved change orders"
    revenue = monitor.get("current_authorized_pre_tax_revenue")
    if budget is None:
        budget, label, selling = _locked_estimate_cost(project)
        source = f"approved estimate ({label})" if label else None
        revenue = revenue if revenue is not None else selling
    actual = monitor.get("actual_direct_cost_to_date")
    result = {"revenue": revenue, "budget": budget, "actual": actual, "source": source, "used_pct": None, "bar_pct": 0,
              "status": NONE, "status_label": "", "reason": "", "margin_gap": None}
    if budget is None or Decimal(budget) <= 0:
        result["reason"] = "No approved estimate yet, so there is no budget to measure against."
        return result
    if actual is None:
        result.update(used_pct=Decimal("0"), reason="No actual costs recorded yet.", status=NONE,
                      status_label="Waiting for costs")
        return result
    used = (Decimal(actual) / Decimal(budget) * 100).quantize(Decimal("0.1"))
    result["used_pct"] = used
    result["bar_pct"] = int(min(used, Decimal(100)))
    gap = None
    gm, est = monitor.get("actual_to_date_gm"), monitor.get("estimated_gm")
    if gm is not None and est is not None:
        gap = ((est - gm) * 100).quantize(Decimal("0.1"))
        result["margin_gap"] = gap
    if used > LOSS_AT:
        result.update(status=RED, status_label="Moving to a loss",
                      reason=f"Spent {used}% of the budget, which is more than the budget.")
    elif used >= WATCH_AT or (gap is not None and gap > MARGIN_WATCH_POINTS):
        result.update(status=YELLOW, status_label="Needs attention",
                      reason=f"Spent {used}% of the budget." if used >= WATCH_AT
                      else f"Margin to date is {gap} points under plan.")
    else:
        result.update(status=GREEN, status_label="On track", reason=f"Spent {used}% of the budget.")
    return result
