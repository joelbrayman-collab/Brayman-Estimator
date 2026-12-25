"""V2 M2-A: record customer payments against invoices and plan a structured payment schedule (V2-083, V2-050, V2-085).

Rules: every query is scoped to one company; a payment is never edited or deleted (it is reversed with a reason);
a payment can never push an invoice over its total; draft and void invoices take no payment; the invoice's paid amount
and status always equal the sum of its unreversed payments, so the books can be re-derived at any time.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import List, Optional

from app import db
from app.models.accounting import (INVOICE_DRAFT, INVOICE_PAID, INVOICE_PARTLY_PAID, INVOICE_SENT, INVOICE_VOID,
                                   CustomerInvoice)
from app.models.customer_payment import CustomerPayment, PaymentMilestone, PAYMENT_METHODS
from app.services.accounting import AccountingError, _actor, _event, _money, create_invoice, EVENT_INVOICE
from app.services.local_time import local_today

CENT = Decimal("0.01")


DUPLICATE_WINDOW = timedelta(minutes=2)


def _invoice(org: str, invoice_id, *, lock: bool = False) -> CustomerInvoice:
    """Load one company's invoice. lock=True takes a row lock (FOR UPDATE on PostgreSQL) and refreshes it, so two
    simultaneous payments or reversals on the same invoice are applied one after the other, each seeing the other."""
    invoice = None
    if str(invoice_id or "").isdigit():
        if lock:
            invoice = (db.session.query(CustomerInvoice).filter_by(id=int(invoice_id))
                       .with_for_update().populate_existing().first())
        else:
            invoice = db.session.get(CustomerInvoice, int(invoice_id))
    if invoice is None or invoice.organization_id != org:
        raise AccountingError("Not found.")
    return invoice


def payments_for(org: str, invoice: CustomerInvoice, *, include_reversed=True) -> List[CustomerPayment]:
    q = CustomerPayment.query.filter_by(organization_id=org, invoice_id=invoice.id)
    if not include_reversed:
        q = q.filter(CustomerPayment.reversed_at.is_(None))
    return q.order_by(CustomerPayment.received_on, CustomerPayment.id).all()


def _check_local_balance(org: str, invoice: CustomerInvoice) -> None:
    # Older QuickBooks-only balances have no corresponding local payment rows.
    # Do not let a local edit silently replace that history.
    rows = payments_for(org, invoice, include_reversed=False)
    if sum((row.amount for row in rows), Decimal("0")) != invoice.amount_paid:
        raise AccountingError("The paid balance differs from local payments. Reconcile it in QuickBooks first.")


def _resync(org: str, invoice: CustomerInvoice) -> None:
    paid = sum((_money(p.amount) for p in payments_for(org, invoice, include_reversed=False)), Decimal("0"))
    invoice.amount_paid = paid
    if invoice.status == INVOICE_VOID:
        return
    total = _money(invoice.total)
    if paid >= total and total > 0:
        invoice.status = INVOICE_PAID
    elif paid > 0:
        invoice.status = INVOICE_PARTLY_PAID
    elif invoice.status in (INVOICE_PAID, INVOICE_PARTLY_PAID):
        invoice.status = INVOICE_SENT


def set_bill_to(org: str, invoice: CustomerInvoice, *, user, contact_id) -> CustomerInvoice:
    """Choose which saved contact of the customer a DRAFT invoice is billed to (V2-016). Blank clears it. Once the invoice is
    sent it keeps who it was billed to: later contact edits never rewrite an issued invoice."""
    from app.services.recipients import RecipientError, resolve_contact

    _actor(user)
    if invoice.organization_id != org:
        raise AccountingError("Not found.")
    if invoice.status != INVOICE_DRAFT:
        raise AccountingError("This invoice has been sent, so who it is billed to can no longer change.")
    try:
        found = resolve_contact(org, invoice.client_id, contact_id)
    except RecipientError as exc:
        raise AccountingError(str(exc))
    invoice.billed_to_name, invoice.billed_to_email = (found if found else (None, None))
    _event(org, EVENT_INVOICE, "bill-to " + ("set" if found else "cleared"), user, record_key=invoice.number)
    db.session.commit()
    return invoice


def mark_sent(org: str, invoice: CustomerInvoice, *, user) -> CustomerInvoice:
    _actor(user)
    if invoice.organization_id != org:
        raise AccountingError("Not found.")
    if invoice.status != INVOICE_DRAFT:
        raise AccountingError("Only a draft invoice can be marked as sent.")
    invoice.status = INVOICE_SENT
    _event(org, EVENT_INVOICE, "marked sent", user, record_key=invoice.number)
    db.session.commit()
    return invoice


def record_payment(org: str, invoice_id, *, user, amount, method, received_on=None, reference="", note="",
                   confirm_duplicate: bool = False) -> CustomerPayment:
    actor = _actor(user)
    invoice = _invoice(org, invoice_id, lock=True)
    if invoice.status == INVOICE_VOID:
        raise AccountingError("This invoice is void and cannot take a payment.")
    if invoice.status == INVOICE_DRAFT:
        raise AccountingError("Send the invoice before recording a payment against it.")
    try:
        value = _money(str(amount).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, ValueError):
        raise AccountingError("The amount must be a number.")
    if value <= 0:
        raise AccountingError("The payment must be more than zero.")
    if method not in PAYMENT_METHODS:
        raise AccountingError("Choose how the customer paid.")
    if value > invoice.balance_due:
        raise AccountingError(f"That is more than the balance due (${invoice.balance_due:,.2f}).")
    day = received_on or local_today()
    if day > local_today():
        raise AccountingError("The payment date cannot be in the future.")
    _check_local_balance(org, invoice)
    ref = " ".join((reference or "").split())[:120]
    if not confirm_duplicate:
        recent = datetime.utcnow() - DUPLICATE_WINDOW
        twin = CustomerPayment.query.filter(
            CustomerPayment.organization_id == org, CustomerPayment.invoice_id == invoice.id,
            CustomerPayment.reversed_at.is_(None), CustomerPayment.amount == value,
            CustomerPayment.method == method, CustomerPayment.received_on == day,
            CustomerPayment.reference == ref, CustomerPayment.created_at >= recent).first()
        if twin is not None:
            raise AccountingError("This exact payment was just recorded. If the customer really paid twice, "
                                  "confirm it is a second payment.")
    row = CustomerPayment(organization_id=org, invoice_id=invoice.id, amount=value, method=method, received_on=day,
                          reference=" ".join((reference or "").split())[:120], note=(note or "").strip()[:2000],
                          recorded_by_user_id=getattr(user, "id", None), recorded_by_name=actor)
    db.session.add(row)
    db.session.flush()
    _resync(org, invoice)
    _event(org, EVENT_INVOICE, "payment recorded", user, record_key=invoice.number,
           detail={"amount": str(value), "method": method, "reference": row.reference})
    db.session.commit()
    return row


def reverse_payment(org: str, payment_id, *, user, reason) -> CustomerPayment:
    actor = _actor(user)
    reason = " ".join((reason or "").split())
    if not reason:
        raise AccountingError("Say why the payment is being reversed.")
    row = db.session.get(CustomerPayment, int(payment_id)) if str(payment_id or "").isdigit() else None
    if row is None or row.organization_id != org:
        raise AccountingError("Not found.")
    if row.is_reversed:
        raise AccountingError("That payment is already reversed.")
    invoice = _invoice(org, row.invoice_id, lock=True)
    db.session.refresh(row)
    if row.is_reversed:
        raise AccountingError("That payment is already reversed.")
    _check_local_balance(org, invoice)
    row.reversed_at, row.reversed_by_name, row.reversal_reason = datetime.utcnow(), actor, reason[:500]
    _resync(org, invoice)
    _event(org, EVENT_INVOICE, "payment reversed", user, record_key=invoice.number,
           detail={"amount": str(row.amount)}, note=reason)
    db.session.commit()
    return row


# ---- structured payment schedule ----------------------------------------------------------------------------------

def milestones(org: str, proposal_id) -> List[PaymentMilestone]:
    return (PaymentMilestone.query.filter_by(organization_id=org, proposal_id=int(proposal_id))
            .order_by(PaymentMilestone.position).all())


def plan_schedule(org: str, project, proposal_id, steps, *, user) -> List[PaymentMilestone]:
    """Replace the unstarted schedule. steps: [{label, basis PERCENT|FIXED, value, holdback_percent}]. Percent steps
    must total at most 100; fixed steps may not exceed the contract subtotal; invoiced steps are kept as they are."""
    _actor(user)
    from app.services.accounting import accepted_proposals, _proposal_subtotal_and_tax
    proposal = next((p for p in accepted_proposals(org, project.id) if p.id == int(proposal_id or 0)), None)
    if proposal is None:
        raise AccountingError("Choose an accepted proposal on this project.")
    kept = [m for m in milestones(org, proposal.id) if m.state == "INVOICED"]
    contract, _tax = _proposal_subtotal_and_tax(proposal)
    parsed = []
    for i, step in enumerate(steps or [], 1):
        label = " ".join(str(step.get("label") or "").split())
        basis = step.get("basis")
        try:
            value = Decimal(str(step.get("value")))
            hold = Decimal(str(step.get("holdback_percent") or 0))
        except InvalidOperation:
            raise AccountingError(f"Step {i}: the amount and holdback must be numbers.")
        if not label:
            raise AccountingError(f"Step {i}: give it a name.")
        if basis not in ("PERCENT", "FIXED") or value <= 0:
            raise AccountingError(f"Step {i}: enter a percent or a dollar amount above zero.")
        if not Decimal("0") <= hold <= Decimal("100"):
            raise AccountingError(f"Step {i}: holdback must be between 0 and 100 percent.")
        parsed.append((label[:160], basis, value, hold))
    def share(basis, value):
        return (contract * value / 100) if basis == "PERCENT" else value
    total = sum((share(m.basis, Decimal(m.value)) for m in kept), Decimal("0")) + \
        sum((share(b, v) for _l, b, v, _h in parsed), Decimal("0"))
    if total.quantize(CENT) > contract:
        raise AccountingError(f"The steps add up to ${total:,.2f}, more than the contract (${contract:,.2f} before HST).")
    for m in milestones(org, proposal.id):
        if m.state != "INVOICED":
            db.session.delete(m)
    db.session.flush()
    pos = max((m.position for m in kept), default=0)
    out = list(kept)
    for label, basis, value, hold in parsed:
        pos += 1
        row = PaymentMilestone(organization_id=org, proposal_id=proposal.id, position=pos, label=label, basis=basis,
                               value=value, holdback_percent=hold)
        db.session.add(row)
        out.append(row)
    db.session.commit()
    return out


def invoice_milestone(org: str, project, milestone_id, *, user) -> CustomerInvoice:
    row = db.session.get(PaymentMilestone, int(milestone_id)) if str(milestone_id or "").isdigit() else None
    if row is None or row.organization_id != org:
        raise AccountingError("Not found.")
    if row.state != "PLANNED":
        raise AccountingError("That step is already invoiced or cancelled.")
    earlier = [m for m in milestones(org, row.proposal_id) if m.position < row.position and m.state == "PLANNED"]
    if earlier:
        raise AccountingError(f"Invoice “{earlier[0].label}” first; steps are invoiced in order.")
    kind = "DEPOSIT" if row.position == 1 else "PROGRESS"
    kwargs = {"percent": row.value} if row.basis == "PERCENT" else {"amount": row.value}
    invoice = create_invoice(org, project, user=user, proposal_id=row.proposal_id, kind=kind,
                             description=row.label, **kwargs)
    row.state, row.invoice_id = "INVOICED", invoice.id
    db.session.commit()
    return invoice


def holdback_amount(org: str, invoice: CustomerInvoice) -> Decimal:
    """Holdback retained on a milestone invoice: its percent of the invoice before tax (zero when none)."""
    m = PaymentMilestone.query.filter_by(organization_id=org, invoice_id=invoice.id).first()
    if m is None:
        return Decimal("0.00")
    return (_money(invoice.subtotal) * Decimal(m.holdback_percent) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def due_now(org: str, invoice: CustomerInvoice) -> Decimal:
    """What the customer owes today: the balance less any holdback not yet paid (never below zero)."""
    return max(Decimal("0.00"), invoice.balance_due - holdback_amount(org, invoice)).quantize(CENT)


# ---- receivables aging (V2-083) -----------------------------------------------------------------------------------

AGING_BUCKETS = (("CURRENT", "Not yet due"), ("D1_30", "1–30 days late"), ("D31_60", "31–60 days late"),
                 ("D61_90", "61–90 days late"), ("D90_PLUS", "Over 90 days late"))


def _bucket(days_late: int) -> str:
    if days_late <= 0:
        return "CURRENT"
    return "D1_30" if days_late <= 30 else "D31_60" if days_late <= 60 else "D61_90" if days_late <= 90 else "D90_PLUS"


def aging(org: str, *, today=None, project_id=None) -> dict:
    """Unpaid receivables by how late they are, one company only. Draft and void invoices are excluded; an invoice's
    holdback is not counted as owing until it is released. Returns {"buckets": {key: Decimal}, "rows": [...],
    "total": Decimal}; every row carries its invoice, days late and amount owing so the screen can show the same
    figures it sums."""
    today = today or local_today()
    q = CustomerInvoice.query.filter(CustomerInvoice.organization_id == org,
                                     CustomerInvoice.status.in_((INVOICE_SENT, INVOICE_PARTLY_PAID)))
    if project_id:
        q = q.filter(CustomerInvoice.project_id == int(project_id))
    buckets = {key: Decimal("0.00") for key, _l in AGING_BUCKETS}
    rows = []
    for inv in q.order_by(CustomerInvoice.due_date, CustomerInvoice.id).all():
        owing = due_now(org, inv)
        if owing <= 0:
            continue
        late = (today - inv.due_date).days
        key = _bucket(late)
        buckets[key] += owing
        rows.append({"invoice": inv, "days_late": max(late, 0), "bucket": key, "owing": owing})
    return {"buckets": buckets, "rows": rows, "total": sum(buckets.values(), Decimal("0.00"))}
