"""V2-083 for service calls: what customers still owe, how late it is, and a payment reminder that goes out once.

No schema change. A service invoice has no due-date column, so it is due DEFAULT_TERMS_DAYS (30, the same terms project
invoices use) after it was issued. Owing = total less payments received (a reversed payment is owing again). Void and paid
invoices are never listed. One company only.

Reminders ride the one email pipeline (captured locally, or held by the allow-list, exactly like the invoice itself). A
reminder is refused while one went out within REMINDER_GAP_DAYS (a double press, or the office and the automatic run
meeting), but a reminder that FAILED is retried. The automatic run is OFF unless SERVICE_INVOICE_REMINDER_DAYS is a positive
number of days late."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from decimal import Decimal

from flask import current_app

from app import db
from app.models.service_job import INV_SENT, ServiceJobInvoice
from app.services import service_work_orders as sw
from app.services.company_claim import serialised
from app.services.accounting import DEFAULT_TERMS_DAYS
from app.services.customer_payments import AGING_BUCKETS, _bucket
from app.services.local_time import local_today
from app.services.service_work_orders import ServiceError, _actor

REMINDER_TYPE = "SERVICE_INVOICE_REMINDER"
REMINDER_GAP_DAYS = 7
CENT = Decimal("0.01")


def owing(invoice) -> Decimal:
    return max(Decimal("0.00"), Decimal(invoice.total) - Decimal(invoice.amount_paid)).quantize(CENT)


def due_on(invoice):
    return invoice.created_at.date() + timedelta(days=DEFAULT_TERMS_DAYS)


def aging(org, *, today=None) -> dict:
    today = today or local_today()
    buckets = {key: Decimal("0.00") for key, _l in AGING_BUCKETS}
    rows = []
    for inv in (ServiceJobInvoice.query.filter_by(organization_id=org, status=INV_SENT)
                .order_by(ServiceJobInvoice.id).all()):
        left = owing(inv)
        if left <= 0:
            continue
        late = (today - due_on(inv)).days
        key = _bucket(late)
        buckets[key] += left
        rows.append({"invoice": inv, "due": due_on(inv), "days_late": max(late, 0), "bucket": key, "owing": left,
                     "reminders": reminders(inv)})
    return {"buckets": buckets, "rows": rows, "total": sum(buckets.values(), Decimal("0.00"))}


def reminders(invoice):
    from app.models.transactional_message import TransactionalMessage

    return (TransactionalMessage.query.filter_by(related_type=REMINDER_TYPE, related_id=str(invoice.id))
            .order_by(TransactionalMessage.id.desc()).all())


def _recent_ok(invoice, *, now):
    from app.models.transactional_message import STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED

    cut = now - timedelta(days=REMINDER_GAP_DAYS)
    return next((m for m in reminders(invoice) if m.created_at >= cut and m.status in (STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED)), None)


@serialised
def remind(org, invoice_id, *, user, now=None):
    """Email one payment reminder for an invoice that is still owing. Refused if one already went out this week."""
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_SERVICE_INVOICE
    from app.services import service_job as sj, transactional_email as tx

    _actor(user)
    now = now or datetime.utcnow()
    inv = db.session.get(ServiceJobInvoice, int(invoice_id)) if str(invoice_id or "").isdigit() else None
    if inv is None or inv.organization_id != org:
        raise ServiceError("Not found.")
    if inv.status != INV_SENT or owing(inv) <= 0:
        raise ServiceError("That invoice is paid or voided, so there is nothing to remind the customer about.")
    email = (inv.billed_to_email or "").strip()
    if not email:
        raise ServiceError("There is no email address on that invoice. Add one, or phone the customer.")
    earlier = _recent_ok(inv, now=now)
    if earlier is not None:
        if earlier.status == "LOCAL_CAPTURED":
            raise ServiceError("A reminder was already captured locally this week. No email was sent.")
        raise ServiceError(f"A reminder already went out {max((now - earlier.created_at).days, 0)} day(s) ago, so nothing more was sent.")
    order = sw.get(org, inv.work_order_id)
    company = db.session.get(Organization, org)
    message = tx.send_transactional_message(
        TEMPLATE_SERVICE_INVOICE, email,
        {"company_name": (company.display_name or company.legal_name or "").strip(), "invoice_number": inv.number,
         "total": str(inv.total), "balance_due": str(owing(inv)), "reminder": True, "organization_id": org},
        related_type=REMINDER_TYPE, related_id=inv.id,
        attachments=(tx.EmailAttachment(filename=f"{inv.number}.pdf", content=sj.invoice_pdf(org, order.id, invoice=inv)),))
    sj._event(org, order, "payment reminder " + message.status.lower().replace("_", " "), user, note=f"{inv.number} to {email}")
    db.session.commit()
    return message


def automatic_days() -> int:
    try:
        raw = current_app.config.get("SERVICE_INVOICE_REMINDER_DAYS")
        if raw in (None, ""):
            raw = os.environ.get("SERVICE_INVOICE_REMINDER_DAYS", 0)
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


def run_automatic(org, *, user, today=None, now=None) -> dict:
    """Remind every invoice that is at least SERVICE_INVOICE_REMINDER_DAYS late and has had no reminder this week."""
    days = automatic_days()
    if days <= 0:
        return {"enabled": False, "sent": 0, "skipped": 0}
    sent = skipped = 0
    for row in aging(org, today=today)["rows"]:
        if row["days_late"] < days or not (row["invoice"].billed_to_email or "").strip():
            continue
        try:
            result = remind(org, row["invoice"].id, user=user, now=now)
            if result.status in ("ACCEPTED", "LOCAL_CAPTURED"):
                sent += 1
            else:
                skipped += 1
        except ServiceError:
            skipped += 1
    return {"enabled": True, "sent": sent, "skipped": skipped}
