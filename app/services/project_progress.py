"""Project home progress bars (Joel, 9 Dec 2026). Read only; owns no data and writes nothing.

Four bars from data the app already keeps. Each has a state so the page can tell "0% (measured)" from
"not available" (the number cannot be worked out, so no percent is shown):

budget    direct cost used of the budget      (project_health, already on the page)
schedule  scheduled work items finished       (active schedule items whose scheduled end has passed)
labour    approved hours used of allowed      (assemble_project_performance)
billing   billed before tax of the contract   (customer invoices, project_overview.money)

Schedule completion is the schedule's own measure: the app keeps no percent-complete field, and this does not
invent one.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

MEASURED = "measured"
UNAVAILABLE = "unavailable"


def _bar(key, label, pct, detail, reason=""):
    if pct is None:
        return {"key": key, "label": label, "state": UNAVAILABLE, "pct": None, "bar_pct": 0,
                "detail": reason or detail}
    pct = max(Decimal("0"), Decimal(pct))
    return {"key": key, "label": label, "state": MEASURED, "pct": int(pct.quantize(Decimal("1"))),
            "bar_pct": int(min(Decimal("100"), pct)), "detail": detail}


def budget_bar(health):
    if not health or health.get("used_pct") is None:
        return _bar("budget", "Budget used", None, "", (health or {}).get("reason") or "No budget to measure against yet.")
    d = f"${Decimal(health['actual'] or 0):,.2f} of ${Decimal(health['budget']):,.2f} direct cost"
    return _bar("budget", "Budget used", health["used_pct"], d)


def schedule_bar(project, organization_id, today=None):
    from app.models.schedule import SCHEDULE_STATUS_ACTIVE, WorkScheduleItem

    today = today or date.today()
    rows = WorkScheduleItem.query.filter_by(organization_id=organization_id, project_id=project.id,
                                            status=SCHEDULE_STATUS_ACTIVE).all()
    if not rows:
        return _bar("completion", "Schedule completion", None, "", "Nothing is scheduled yet.")
    done = sum(1 for r in rows if r.scheduled_end < today)
    return _bar("completion", "Schedule completion", Decimal(done) * 100 / len(rows),
                f"{done} of {len(rows)} scheduled items past their end date")


def labour_bar(project, organization_id):
    try:
        from app.services.project_performance import assemble_project_performance

        lab = assemble_project_performance(organization_id, project.id)["project"]
    except Exception:  # noqa: BLE001 - a bar never stops the project home from opening
        return _bar("labour", "Labour hours used", None, "", "Labour hours could not be read.")
    if not lab["allowance_known"] or not lab["allowed_hours"]:
        return _bar("labour", "Labour hours used", None, "", "No labour hours are allowed for this job yet.")
    allowed, used = Decimal(lab["allowed_hours"]), Decimal(lab["used_hours"])
    waiting = Decimal(lab["waiting_hours"] or 0)
    d = f"{used:,.1f} of {allowed:,.1f} h approved" + (f" · {waiting:,.1f} h waiting approval" if waiting else "")
    return _bar("labour", "Labour hours used", used * 100 / allowed, d)


def billing_bar(overview):
    m = (overview or {}).get("money") or {}
    contract = m.get("contract_pre_tax")
    if not contract:
        return _bar("billing", "Customer billing", None, "", "No contract amount to measure billing against yet.")
    billed = Decimal(m.get("billed_pre_tax") or 0)
    return _bar("billing", "Customer billing", billed * 100 / Decimal(contract),
                f"${billed:,.2f} of ${Decimal(contract):,.2f} before HST billed")


def assemble_progress(project, organization_id, health, overview, today=None):
    return [budget_bar(health), schedule_bar(project, organization_id, today), labour_bar(project, organization_id),
            billing_bar(overview)]
