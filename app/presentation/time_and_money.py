"""Read-only review queue. Leave approvals, payments and transfers in their own workflows."""
from flask import url_for

from app.models.accounting import CustomerInvoice, INVOICE_DRAFT
from app.navigation import TIME_AND_MONEY_LINKS
from app.services import customer_payments
from app.services.access_domains import has_office_financial_access


def _invoices(org: str) -> list:
    rows = []
    # Use exactly the same receivables and holdbacks as Accounting. A draft is
    # actionable but has not been sent, so its date cannot make it overdue.
    for record in customer_payments.aging(org)["rows"]:
        invoice = record["invoice"]
        rows.append(_invoice_item(invoice, record["owing"], record["days_late"] > 0))
    for invoice in CustomerInvoice.query.filter_by(organization_id=org, status=INVOICE_DRAFT):
        rows.append(_invoice_item(invoice, None, False))
    return rows


def _invoice_item(invoice, owing, overdue: bool) -> dict:
    draft = owing is None
    return dict(kind="invoices", what=f"Invoice {invoice.number}", who=f"{invoice.client.name} · {invoice.project.name}",
                status="Draft" if draft else "Outstanding", amount=owing,
                when="" if draft else invoice.due_date.strftime("Due %b %d, %Y"),
                href=url_for("accounting.invoice", invoice_id=invoice.id),
                sort_date=invoice.invoice_date if draft else invoice.due_date,
                urgency="overdue" if overdue else "")


def workspace(org: str, viewer, attention: list, selected: str) -> dict:
    financial = has_office_financial_access(viewer, org)
    labels = {"all": "All open", "time": "Time"}
    if financial:
        labels.update(receipts="Receipts", invoices="Invoices")
    if selected not in labels:
        selected = "all"
    queue = [item for item in attention if item["kind"] in labels]
    if financial:
        queue.extend(_invoices(org))
    queue.sort(key=lambda row: (row["urgency"] != "overdue", row["sort_date"], row["what"]))
    counts = {key: sum(key == "all" or row["kind"] == key for row in queue) for key in labels}
    return dict(filters=labels, selected=selected, counts=counts,
                overdue=sum(row["urgency"] == "overdue" for row in queue),
                rows=[row for row in queue if selected == "all" or row["kind"] == selected],
                alerts=[i for i in attention if i["kind"] == "quickbooks"] if financial else [],
                financial=financial, links={link["endpoint"]: link for link in TIME_AND_MONEY_LINKS})
