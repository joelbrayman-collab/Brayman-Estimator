"""Project home progress bars (Joel, 9 Dec 2026). Read only; owns no data and writes nothing.

Four bars from data the app already keeps. Each has a state so the page can tell "0% (measured)" from
"not available" (the number cannot be worked out, so no percent is shown):

budget    direct cost used of the budget      (project_health, already on the page)
completion not yet recorded: the app keeps no completion data
labour    approved hours used of allowed      (assemble_project_performance)
billing   billed before tax of the contract   (customer invoices, project_overview.money)

Completion is shown as "Not yet recorded" until a real completion record exists; nothing is inferred.
"""

from __future__ import annotations

from decimal import Decimal

MEASURED = "measured"
UNAVAILABLE = "unavailable"
RESTRICTED = "restricted"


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


def completion_bar(project, organization_id):
    """Project completion. The app keeps no task or project completion record (checked 9 Dec 2026: work elements and
    activities, schedule items, time entries and work packages carry none), so this is "Not yet recorded". It is
    never worked out from dates or hours. When a completion record is added, read it here."""
    return _bar("completion", "Project completion", None, "", "Not yet recorded.")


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


def restricted_budget_bar():
    """Budget and direct cost are project economics: people without that access see that it exists, not the figures."""
    return {"key": "budget", "label": "Budget used", "state": RESTRICTED, "pct": None, "bar_pct": 0,
            "detail": "Shown to people with project financial access."}


def assemble_progress(project, organization_id, health, overview, today=None, economics_visible=True):
    return [budget_bar(health) if economics_visible else restricted_budget_bar(), completion_bar(project, organization_id), labour_bar(project, organization_id),
            billing_bar(overview)]
