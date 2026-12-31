"""Cost and margin control, execution actuals and closeout by work package (Joel, 30 Oct 2026).

One view, by the same governed work packages that priced the job:
- estimate: direct cost, selling price and hours of the approved version (Gate 1);
- change: approved change-order items tied to the package;
- committed: approved subcontracts and placed purchase orders (Gate 3);
- actual: approved labour time on the work plan items built from the package (hours x the estimate's labour rate);
- forecast and margin.

Closeout compares estimated and actual hours and durations, and proposes calibration factors for the next estimate.
Proposals only: a person records the closeout (decision 3). Nothing changes an estimate or a rate by itself.
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from typing import Optional

from app import db

ZERO = Decimal("0")
CENT = Decimal("0.01")


def _q(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def approved_version(project):
    """The project's latest approved (Gate 1) estimate version, or None."""
    from app.models import Estimate, EstimateApproval

    row = (EstimateApproval.query.join(Estimate, Estimate.id == EstimateApproval.estimate_id)
           .filter(Estimate.project_id == project.id).order_by(EstimateApproval.id.desc()).first())
    return row.estimate_version if row is not None else None


def _actual_hours_by_package(project) -> dict:
    from app.models import LabourTimeEntry, ProjectWorkElement
    from app.models.time_entry import TIME_STATUS_APPROVED

    element_package = {e.id: e.guided_stage_id
                       for e in ProjectWorkElement.query.filter_by(project_id=project.id,
                                                                   organization_id=project.organization_id)}
    hours: dict = {}
    dates: dict = {}
    for entry in LabourTimeEntry.query.filter_by(project_id=project.id, organization_id=project.organization_id,
                                                 status=TIME_STATUS_APPROVED):
        key = element_package.get(entry.project_work_element_id)
        hours[key] = hours.get(key, ZERO) + Decimal(str(entry.hours or 0))
        dates.setdefault(key, []).append(entry.work_date)
    return hours, dates


def _labour_actuals(project) -> dict:
    """Approved hours priced the way the monitor prices them (FG-042 / V2-007): each hour at its worker's loaded rate on the
    work date, from the person's dated cost profile. A worker with no linked person, no profile or no profile in force on
    that date is a gap: those hours are counted and listed, never priced at a guessed or zero rate."""
    from app.models import LabourTimeEntry, ProjectWorkElement
    from app.models.time_entry import TIME_STATUS_APPROVED
    from app.services.employee_rates import UserRateBook

    org = project.organization_id
    element_package = {e.id: e.guided_stage_id for e in ProjectWorkElement.query.filter_by(project_id=project.id, organization_id=org)}
    book = UserRateBook(org)
    by_package: dict = {}
    reasons: dict = {}
    for entry in LabourTimeEntry.query.filter_by(project_id=project.id, organization_id=org, status=TIME_STATUS_APPROVED):
        row = by_package.setdefault(element_package.get(entry.project_work_element_id),
                                    {"hours": ZERO, "cost": ZERO, "gap_hours": ZERO})
        hours = Decimal(str(entry.hours or 0))
        row["hours"] += hours
        gap = book.gap(entry.worker_user_id, entry.work_date)
        if gap is None:
            row["cost"] += hours * book.on(entry.worker_user_id, entry.work_date).loaded_rate
        else:
            row["gap_hours"] += hours
            reasons[gap] = reasons.get(gap, ZERO) + hours
    return {"by_package": by_package, "gap_reasons": reasons}


def _change_by_package(project) -> dict:
    from app.services.monitor import _authorized_change_orders

    out: dict = {}
    for change in _authorized_change_orders(project):  # the monitor's own list of approved change orders
        # What the customer is billed before HST is the items plus the change order's own markup, so the markup is shared out
        # across its items in proportion and the packages add up to the billed amount to the cent.
        items = list(change.items)
        base = sum((Decimal(str(i.total or 0)) for i in items), ZERO)
        billed = Decimal(str(change.subtotal or 0)) + Decimal(str(change.markup or 0))  # the monitor's approved revenue
        left = billed if base > 0 and billed > 0 else None
        for n, item in enumerate(items):
            key = getattr(item, "guided_stage_id", None)
            part = Decimal(str(item.total or 0))
            if left is not None:
                part = left if n == len(items) - 1 else _q(billed * part / base)
                left -= part
            out[key] = out.get(key, ZERO) + part
    return out


def package_cost_report(project) -> dict:
    from app.services import procurement_gate as PG
    from app.services import work_packages as WP
    from app.services.estimate_economics import economics
    from app.services.estimate_labour_hours import is_labour_line
    from app.services.guided_estimating import get_guided

    version = approved_version(project)
    if version is None:
        return {"version": None, "rows": [], "totals": None,
                "message": "Approve the estimate to compare actual costs with the planned budget."}
    e = economics(version)
    rate = Decimal(str(e.get("labour_rate") or 0))
    actuals = _labour_actuals(project)
    committed, orders, subcontracts = PG.commitment_breakdown(project)
    changes = _change_by_package(project)
    rows = []
    shown_ids = set()
    exact = {"actual_labour": ZERO, "forecast": ZERO, "non_labour": ZERO}
    for package in WP.packages_in(get_guided(project.organization_id, project.id), version):
        if not WP.package_participates(package, version):
            continue
        shown_ids.add(package.id)
        lines = WP.package_lines(package, version)
        est_direct = sum((Decimal(str(l.extended_cost or 0)) for l in lines), ZERO)
        est_sell = sum((Decimal(str(l.sell_price or 0)) for l in lines), ZERO)
        est_hours = sum((Decimal(str(l.quantity or 0)) for l in lines if is_labour_line(l)), ZERO)
        est_labour = sum((Decimal(str(l.extended_cost or 0)) for l in lines if is_labour_line(l)), ZERO)
        act = actuals["by_package"].get(package.id, {"hours": ZERO, "cost": ZERO, "gap_hours": ZERO})
        act_hours = act["hours"]
        incomplete = act["gap_hours"] > 0
        # The estimate's labour stays as the frozen comparison. Actual labour is the approved hours at each person's own
        # loaded rate; with any hour that cannot be priced it is unknown, and so are the forecast and margins.
        act_labour = None if incomplete else act["cost"]
        com = committed.get(package.id, ZERO)
        change = changes.get(package.id, ZERO)
        non_labour = max(est_direct - est_labour, com)
        forecast = None if incomplete else non_labour + max(est_labour, act_labour)
        revenue = est_sell + change
        exact["non_labour"] += non_labour
        if not incomplete:
            exact["actual_labour"] += act_labour
            exact["forecast"] += forecast
        rows.append({"package": package, "estimate_direct": _q(est_direct), "estimate_sell": _q(est_sell),
                     "estimate_hours": _q(est_hours), "change": _q(change), "committed": _q(com),
                     "actual_hours": _q(act_hours), "actual_labour": None if incomplete else _q(act_labour),
                     "gap_hours": _q(act["gap_hours"]), "forecast": None if incomplete else _q(forecast),
                     "revenue": _q(revenue),
                     # Forecast margin: revenue less the forecast cost at completion (the larger of the estimate and the actual
                     # labour, plus committed cost). Actual margin to date: revenue less what has actually been spent so far.
                     "margin": None if incomplete else _q(revenue - forecast),
                     "forecast_margin": None if incomplete else _q(revenue - forecast),
                     "actual_margin": None,  # posted costs are not tied to a package, so margin to date is shown for the job only
                     "hours_variance": _q(act_hours - est_hours)})
    est_labour_total = sum((Decimal(str(l.extended_cost or 0)) for pk in WP.packages_in(get_guided(project.organization_id, project.id), version)
                            if WP.package_participates(pk, version) for l in WP.package_lines(pk, version) if is_labour_line(l)), ZERO)
    est_hours_total = sum((r["estimate_hours"] for r in rows), ZERO)
    if rate <= 0 and est_hours_total > 0:
        rate = est_labour_total / est_hours_total  # the estimate's own labour-line rate: a frozen comparison, not an actual
    # Approved time on work that belongs to no package shown above (no package at all, a stage that no longer exists, or a
    # package that is not part of the approved estimate) is unallocated. It is counted exactly once, in the job's totals.
    unl = {"hours": ZERO, "cost": ZERO, "gap_hours": ZERO}
    stale_hours = ZERO
    for key, bucket in actuals["by_package"].items():
        if key in shown_ids:
            continue
        for k in unl:
            unl[k] += bucket[k]
        if key is not None:
            stale_hours += bucket["hours"]
    unl_committed = sum((v for k, v in committed.items() if k not in shown_ids), ZERO)
    unl_change = sum((v for k, v in changes.items() if k not in shown_ids), ZERO)
    gap_hours = sum((r["gap_hours"] for r in rows), ZERO) + unl["gap_hours"]
    complete = gap_hours == 0
    totals = {k: _q(sum((r[k] for r in rows), ZERO)) for k in
              ("estimate_direct", "estimate_sell", "estimate_hours")}
    totals["change"] = _q(sum((r["change"] for r in rows), ZERO) + unl_change)
    totals["committed"] = _q(sum((r["committed"] for r in rows), ZERO) + unl_committed)
    totals["actual_hours"] = _q(sum((r["actual_hours"] for r in rows), ZERO) + unl["hours"])
    totals["revenue"] = _q(sum((r["revenue"] for r in rows), ZERO) + unl_change)  # billed change work with no package still earns
    # A total is shown only when every hour could be priced; it is the exact sum, rounded once, so it ties to the monitor.
    totals["actual_labour"] = _q(exact["actual_labour"] + unl["cost"]) if complete else None
    # Posted costs: the monitor's figure, once (recorded actuals + approved receipts before HST). They are not tied to a
    # package. Commitments are promises, not spend: they feed only the forecast, never the actual cost or margin to date.
    from app.services.monitor import posted_direct_costs

    from app.services.direct_cost_actuals import actual_cost_by_class
    from app.models.direct_cost_actual import COST_CLASS_MATERIAL, COST_CLASS_SUBCONTRACT

    posted_classes = actual_cost_by_class(project.organization_id, project.id) or {}
    posted = posted_direct_costs(project.organization_id, project.id, posted_classes)
    posted_total = posted["posted_total"]
    # Project-level estimates by class. No individual receipt-to-order link is implied.
    materials = posted["receipt_cost"] + posted_classes.get(COST_CLASS_MATERIAL, ZERO)
    committed_unposted = (max(orders - materials, ZERO)
                          + max(subcontracts - posted_classes.get(COST_CLASS_SUBCONTRACT, ZERO), ZERO))
    # Forecast at completion: each package's larger-of estimate and commitment, the actual labour so far on unallocated work,
    # and never less than posted costs plus open commitments.
    non_labour_forecast = exact["non_labour"] + unl_committed
    posted_over = max(posted_total + committed_unposted - non_labour_forecast, ZERO)
    totals["forecast"] = _q(exact["forecast"] + unl["cost"] + unl_committed + posted_over) if complete else None
    totals["margin"] = _q(totals["revenue"] - totals["forecast"]) if complete else None
    totals["forecast_margin"] = totals["margin"]
    totals["posted_direct"] = _q(posted_total)
    totals["committed_not_posted"] = _q(committed_unposted)
    totals["actual_cost_to_date"] = _q(totals["actual_labour"] + posted_total) if complete else None
    totals["actual_margin"] = _q(totals["revenue"] - totals["actual_cost_to_date"]) if complete else None
    rounding = None
    if complete:
        rounding = _q(totals["actual_labour"] - sum((r["actual_labour"] for r in rows), ZERO) - _q(unl["cost"]))
    unlinked = {"actual_hours": _q(unl["hours"]), "inactive_hours": _q(stale_hours), "committed": _q(unl_committed),
                "change": _q(unl_change), "gap_hours": _q(unl["gap_hours"]),
                "actual_labour": None if unl["gap_hours"] > 0 else _q(unl["cost"])}
    notes = []
    if not posted["any"]:
        notes.append("No direct costs have been posted yet, so cost and margin to date count approved labour only.")
    if committed_unposted > 0:
        notes.append(f"${committed_unposted:,.2f} is committed (approved subcontracts and placed orders) but not yet posted as cost. "
                     "The forecast includes this estimate. Receipts count against orders and subcontract costs against subcontracts.")
    return {"version": version, "rows": rows, "totals": totals, "unlinked": unlinked, "rounding": rounding,
            "posted": posted, "coverage_notes": notes,
            "labour_rate": _q(rate),
            "state": "OK" if complete else "INCOMPLETE", "gap_hours": _q(gap_hours),
            "gaps": [{"reason": r, "hours": _q(h)} for r, h in sorted(actuals["gap_reasons"].items())],
            "message": None}



# ---------------------------------------------------------------------------------------------- closeout
def _working_days(start, end) -> int:
    from app.services.governed_schedule import is_working_day
    from datetime import timedelta

    if start is None or end is None:
        return 0
    days, current = 0, start
    while current <= end:
        if is_working_day(current):
            days += 1
        current += timedelta(days=1)
    return days


def closeout_report(project) -> dict:
    """Estimated against actual, by work package, with calibration factors proposed for the next estimate."""
    from app.models import WorkScheduleItem
    from app.models import ProjectWorkElement

    report = package_cost_report(project)
    _hours, dates = _actual_hours_by_package(project)
    planned: dict = {}
    for element in ProjectWorkElement.query.filter_by(project_id=project.id, organization_id=project.organization_id):
        if element.guided_stage_id is None:
            continue
        items = WorkScheduleItem.query.filter_by(project_work_element_id=element.id, status="ACTIVE").all()
        if items:
            planned[element.guided_stage_id] = _working_days(min(i.scheduled_start for i in items),
                                                             max(i.scheduled_end for i in items))
    rows = []
    for row in report["rows"]:
        package = row["package"]
        worked = sorted(dates.get(package.id, []))
        actual_days = _working_days(worked[0], worked[-1]) if worked else 0
        factor = (row["actual_hours"] / row["estimate_hours"]).quantize(Decimal("0.001")) \
            if row["estimate_hours"] and row["actual_hours"] else None
        rows.append({**row, "planned_days": planned.get(package.id, 0), "actual_days": actual_days,
                     "productivity_factor": factor})
    return {**report, "rows": rows}


def record_closeout(project, *, actor: str, note: str = "") -> "ProjectCloseoutRecord":
    """A person records the closeout. The calibration factors are kept as proposals for future estimates."""
    from app.models.closeout import ProjectCloseoutRecord

    name = " ".join((actor or "").split())[:160]
    if not name or name.lower() in {"system", "ai", "automatic", "calibraytai"}:
        raise ValueError("A person must record the closeout.")
    from app.services.company_claim import claim_company

    claim_company(project.organization_id)  # one writer: two presses cannot both see "nothing recorded yet"
    report = closeout_report(project)
    if report["version"] is None:
        raise ValueError(report["message"])
    payload = {
        "version_id": report["version"].id,
        "labour_rate": str(report["labour_rate"]),
        "totals": {k: (str(v) if v is not None else None) for k, v in report["totals"].items()},
        "cost_state": report["state"], "gap_hours": str(report["gap_hours"]),
        "unallocated": {k: (str(v) if v is not None else None) for k, v in report["unlinked"].items()},
        "posted": {k: (str(v) if not isinstance(v, bool) else v) for k, v in report["posted"].items()},
        "coverage_notes": report["coverage_notes"],
        "packages": [{"package_id": r["package"].id, "name": r["package"].display_name,
                      "estimate_hours": str(r["estimate_hours"]), "actual_hours": str(r["actual_hours"]),
                      "planned_days": r["planned_days"], "actual_days": r["actual_days"],
                      "productivity_factor": str(r["productivity_factor"]) if r["productivity_factor"] else None,
                      "estimate_direct": str(r["estimate_direct"]),
                      "forecast": str(r["forecast"]) if r["forecast"] is not None else None,
                      "margin": str(r["margin"]) if r["margin"] is not None else None,
                      "forecast_margin": str(r["forecast_margin"]) if r["forecast_margin"] is not None else None,
                                            "gap_hours": str(r["gap_hours"])} for r in report["rows"]],
    }
    import json as _json

    latest = (ProjectCloseoutRecord.query.filter_by(organization_id=project.organization_id, project_id=project.id)
              .order_by(ProjectCloseoutRecord.id.desc()).first())
    if latest is not None and _json.loads(latest.report_json) == _json.loads(_json.dumps(payload, sort_keys=True)):
        raise ValueError("The closeout is already recorded and nothing has changed since. "
                         "Record it again after new hours, costs or changes.")
    record = ProjectCloseoutRecord(organization_id=project.organization_id, project_id=project.id,
                                   recorded_by_name=name, recorded_at=datetime.utcnow(),
                                   note=(note or "").strip() or None, report_json=json.dumps(payload, sort_keys=True))
    db.session.add(record)
    db.session.commit()
    return record


def calibration_proposals(organization_id: str, *, name: Optional[str] = None) -> list:
    """Productivity factors from recorded closeouts, by work-package name: a proposal to review, never applied."""
    from app.models.closeout import ProjectCloseoutRecord

    seen: dict = {}
    latest: dict = {}
    for record in ProjectCloseoutRecord.query.filter_by(organization_id=organization_id).order_by(ProjectCloseoutRecord.id):
        latest[record.project_id] = record  # a project counts once: its latest closeout replaces the earlier ones
    for record in latest.values():
        for row in json.loads(record.report_json).get("packages", []):
            if row.get("productivity_factor") and (name is None or row["name"] == name):
                seen.setdefault(row["name"], []).append(Decimal(row["productivity_factor"]))
    return [{"name": key, "projects": len(values),
             "average_factor": (sum(values) / len(values)).quantize(Decimal("0.001"))}
            for key, values in sorted(seen.items())]
