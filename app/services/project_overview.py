"""Project home 'at a glance' facts (Joel, 9 Dec 2026). Read-only; owns no data and writes nothing.

money      billed, paid, outstanding and left to bill from the project's customer invoices
uncovered  spending beyond the authorized budget that no approved change order covers
changes    open and approved change orders
week       scheduled work and supplier deliveries in the next 7 days
items      the job's work items with their estimated hours
Spend is not tagged by work item in the database, so work items show estimated hours only.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from app.models.accounting import INVOICE_DRAFT, INVOICE_VOID, CustomerInvoice
from app.models.schedule import SCHEDULE_STATUS_ACTIVE, WorkScheduleItem
from app.models.supplier_portal import SupplierPurchaseOrder
from app.models.work_structure import ProjectWorkElement
from app.project_controls.models import ChangeOrder

OPEN_CO = ("Draft", "Pending Approval")
APPROVED_CO = ("Approved", "Invoiced")


def _d(value):
    return Decimal(value or 0)


def money(project, organization_id, contract_pre_tax):
    rows = [i for i in CustomerInvoice.query.filter_by(organization_id=organization_id, project_id=project.id).all()
            if i.status not in (INVOICE_DRAFT, INVOICE_VOID)]
    billed = sum((_d(i.total) for i in rows), Decimal("0"))
    paid = sum((_d(i.amount_paid) for i in rows), Decimal("0"))
    billed_pre_tax = sum((_d(i.subtotal) for i in rows), Decimal("0"))
    left = None if contract_pre_tax is None else max(Decimal("0"), _d(contract_pre_tax) - billed_pre_tax)
    return {"billed": billed, "paid": paid, "outstanding": billed - paid, "left_to_bill": left, "count": len(rows),
            "billed_pre_tax": billed_pre_tax, "contract_pre_tax": None if contract_pre_tax is None else _d(contract_pre_tax)}


def uncovered_spend(health):
    """Actual cost beyond the authorized budget (the budget already includes approved change orders)."""
    if not health or health.get("budget") is None or health.get("actual") is None:
        return None
    over = _d(health["actual"]) - _d(health["budget"])
    return over if over > 0 else Decimal("0")


def changes(project, organization_id):
    rows = ChangeOrder.query.filter_by(organization_id=organization_id, project_id=project.id).all()
    open_rows = [c for c in rows if c.status in OPEN_CO]
    approved = [c for c in rows if c.status in APPROVED_CO]
    return {"open_count": len(open_rows), "open_total": sum((_d(c.subtotal) for c in open_rows), Decimal("0")),
            "approved_count": len(approved), "approved_total": sum((_d(c.subtotal) for c in approved), Decimal("0"))}


def week(project, organization_id, today=None):
    today = today or date.today()
    end = today + timedelta(days=7)
    names = {e.id: e.display_name for e in ProjectWorkElement.query.filter_by(
        organization_id=organization_id, project_id=project.id).all()}
    entries = []
    for item in WorkScheduleItem.query.filter(
            WorkScheduleItem.organization_id == organization_id, WorkScheduleItem.project_id == project.id,
            WorkScheduleItem.status == SCHEDULE_STATUS_ACTIVE, WorkScheduleItem.scheduled_end >= today,
            WorkScheduleItem.scheduled_start <= end).all():
        entries.append({"date": max(item.scheduled_start, today), "kind": "Work",
                        "label": names.get(item.project_work_element_id, "Scheduled work")})
    for po in SupplierPurchaseOrder.query.filter(
            SupplierPurchaseOrder.organization_id == organization_id, SupplierPurchaseOrder.project_id == project.id,
            SupplierPurchaseOrder.delivery_date >= today, SupplierPurchaseOrder.delivery_date <= end,
            SupplierPurchaseOrder.status.in_(("PLACED", "CONFIRMED", "PROBLEM"))).all():
        entries.append({"date": po.delivery_date, "kind": "Delivery", "label": f"Order {po.number}"})
    return sorted(entries, key=lambda e: (e["date"], e["kind"]))


def work_items(project, organization_id):
    rows = ProjectWorkElement.query.filter_by(organization_id=organization_id, project_id=project.id,
                                              status="ACTIVE").order_by(ProjectWorkElement.sort_order).all()
    return [{"name": r.display_name, "hours": r.estimated_hours} for r in rows]


def assemble_project_overview(project, organization_id, health, contract_pre_tax=None):
    today = date.today()
    return {"money": money(project, organization_id, contract_pre_tax), "uncovered": uncovered_spend(health),
            "changes": changes(project, organization_id), "week": week(project, organization_id, today=today),
            "today": today, "items": work_items(project, organization_id)}
