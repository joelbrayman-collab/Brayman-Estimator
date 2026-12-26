"""The service call as a whole job (V2): dispatch -> Field time, parts and photo -> customer approval -> invoice ->
payment -> profit, all on the service call itself. No construction Project is created or needed.

Rules (each is tested in tests/test_v2_service_job_end_to_end.py):
* The technician assigned to the call enters time, parts (what and how many; never a price) and photos while it is in
  progress. The office approves or rejects each entry; parts are priced and costed at approval.
* The customer's approval is recorded by name (office, "Customer confirmed") before anything is invoiced.
* One live invoice per call: flat rate = the flat amount; time and materials = approved hours at the billing rate plus
  approved parts at their price. HST from the company's tax setting, shown and confirmed on the form.
* Payments never exceed what is owed, are replay-safe (token), and are reversed by a new record, never deleted.
* Profit = invoice before tax - approved labour (each hour at the employee's dated loaded rate, complete in-force
  coverage required exactly as for projects) - approved parts cost. Missing coverage says so; nothing is guessed."""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.service_job import (
    CH_APPROVED, CH_DECLINED, CH_PROPOSED, ServiceJobChange,
    ENTRY_APPROVED, ENTRY_REJECTED, ENTRY_SUBMITTED, INV_PAID, INV_SENT, INV_VOID, KIND_PART, KIND_PHOTO, KIND_TIME,
    PAY_METHODS, PAY_RECEIVED, PAY_REVERSED, ServiceJobEntry, ServiceJobInvoice, ServiceJobPayment,
)
from app.models.service_work_order import PRICING_FLAT, PRICING_TM, SWO_CANCELLED, SWO_CONFIRMED, SWO_COMPLETED, \
    SWO_IN_PROGRESS, ServiceWorkOrder
from app.services import service_work_orders as sw
from app.services.service_work_orders import ServiceError, _actor, _event

CENT = Decimal("0.01")
MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_TYPES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))


def _money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _num(raw, label, *, minimum=Decimal("0"), maximum=None, allow_zero=False) -> Decimal:
    try:
        value = Decimal(str(raw).strip().replace(",", ""))
    except (InvalidOperation, AttributeError):
        raise ServiceError(f"{label}: enter a number.")
    if value < minimum or (value == 0 and not allow_zero) or (maximum is not None and value > maximum):
        raise ServiceError(f"{label}: enter an amount above zero." if maximum is None else f"{label}: enter an amount between 0 and {maximum}.")
    return value


def _token(raw) -> Optional[str]:
    return ((raw or "").strip()[:64]) or None


def _order_open_for_work(org, order_id, user, *, field: bool) -> ServiceWorkOrder:
    order = sw.get(org, order_id)
    if order.status != SWO_IN_PROGRESS:
        raise ServiceError("Time, parts and photos go on a call that is in progress.")
    if field and (order.assigned_user_id is None or int(order.assigned_user_id) != int(getattr(user, "id", 0) or 0)):
        raise ServiceError("This call is no longer assigned to you.")
    return order


def _existing(org, token):
    return ServiceJobEntry.query.filter_by(organization_id=org, submission_token=token).first() if token else None


def _add(org, order, user, **fields) -> ServiceJobEntry:
    token = fields.get("submission_token")
    row = ServiceJobEntry(organization_id=org, work_order_id=order.id, entered_by_user_id=getattr(user, "id", None),
                          entered_by_name=_actor(user), **fields)
    db.session.add(row)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        earlier = _existing(org, token)
        if earlier is None:
            raise
        earlier.replayed = True
        return earlier
    return row


# ------------------------------------------------------------------------------------------------ Field entries
def add_time(org, order_id, *, user, hours, work_date=None, note="", field=True, submission_token=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    h = _num(hours, "Hours", maximum=Decimal("24"))
    day = work_date or date.today()
    row = _add(org, order, user, kind=KIND_TIME, work_date=day, hours=h.quantize(CENT), description=(note or "").strip()[:300],
               status=ENTRY_SUBMITTED, submission_token=token)
    if not getattr(row, "replayed", False):
        _event(org, order, "time entered", user, note=f"{h} h")
    db.session.commit()
    return row


def add_part(org, order_id, *, user, description, quantity, field=True, submission_token=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    text = " ".join((description or "").split())
    if not text:
        raise ServiceError("Say what the part is.")
    q = _num(quantity, "Quantity", maximum=Decimal("100000"))
    row = _add(org, order, user, kind=KIND_PART, work_date=date.today(), description=text[:300], quantity=q.quantize(CENT),
               status=ENTRY_SUBMITTED, submission_token=token)
    if not getattr(row, "replayed", False):
        _event(org, order, "part used", user, note=f"{q} x {text[:80]}")
    db.session.commit()
    return row


def add_photo(org, order_id, *, user, data: bytes, caption="", field=True, submission_token=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    if not data:
        raise ServiceError("Choose a photo.")
    if len(data) > MAX_PHOTO_BYTES:
        raise ServiceError("That photo is too large. Keep it under 8 MB.")
    mime = next((m for sig, m in PHOTO_TYPES if data.startswith(sig)), None)
    if mime == "image/webp" and data[8:12] != b"WEBP":
        mime = None
    if mime is None:
        raise ServiceError("Add a JPEG, PNG or WebP photo.")
    row = _add(org, order, user, kind=KIND_PHOTO, work_date=date.today(), description=(caption or "").strip()[:300],
               photo_mime=mime, photo_sha256=hashlib.sha256(data).hexdigest(), photo_data=data, status=ENTRY_APPROVED,
               submission_token=token)
    if not getattr(row, "replayed", False):
        _event(org, order, "photo added", user, note=(caption or "")[:100] or None)
    db.session.commit()
    return row


def entry_or_error(org, order_id, entry_id) -> ServiceJobEntry:
    row = db.session.get(ServiceJobEntry, int(entry_id)) if str(entry_id or "").isdigit() else None
    if row is None or row.organization_id != org or row.work_order_id != int(order_id):
        raise ServiceError("Not found.")
    return row


def entries(org, order_id, *, kind=None, mine_user_id=None):
    q = ServiceJobEntry.query.filter_by(organization_id=org, work_order_id=int(order_id))
    if kind:
        q = q.filter_by(kind=kind)
    if mine_user_id is not None:
        q = q.filter(ServiceJobEntry.entered_by_user_id == int(mine_user_id))
    return q.order_by(ServiceJobEntry.id).all()


# ------------------------------------------------------------------------------------------------ office review
def review_entry(org, order_id, entry_id, *, user, approve, unit_cost=None, unit_price=None, note="") -> ServiceJobEntry:
    """Approve or reject a time or part entry. A part is priced and costed when approved. Already-reviewed entries
    cannot be changed, and nothing changes once the call is invoiced."""
    _actor(user)
    order = sw.get(org, order_id)
    row = entry_or_error(org, order_id, entry_id)
    if row.kind == KIND_PHOTO:
        raise ServiceError("Photos need no approval.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call is already invoiced. Void the invoice first to change what it bills.")
    if row.status != ENTRY_SUBMITTED:
        raise ServiceError("That entry has already been reviewed.")
    if approve and row.kind == KIND_PART:
        row.unit_cost = _num(unit_cost, "Cost each", allow_zero=True).quantize(CENT)
        row.unit_price = _num(unit_price, "Price each", allow_zero=True).quantize(CENT)
    elif not approve and not (note or "").strip():
        raise ServiceError("Say why it was rejected.")
    row.status = ENTRY_APPROVED if approve else ENTRY_REJECTED
    row.reviewed_by_name, row.reviewed_at, row.review_note = _actor(user), datetime.utcnow(), (note or "").strip()[:300] or None
    _event(org, order, "entry approved" if approve else "entry rejected", user, note=f"{row.kind.lower()} {row.description[:80]}")
    db.session.commit()
    return row


def confirm_with_customer(org, order_id, *, user, approved_by_name) -> ServiceWorkOrder:
    """Record the customer's approval by name, then move the call to Customer confirmed."""
    who = " ".join((approved_by_name or "").split())
    if not who:
        raise ServiceError("Say who at the customer approved the work.")
    return sw.advance(org, order_id, SWO_CONFIRMED, user=user, note=f"Approved by {who[:120]}")


# ------------------------------------------------------------------------------------------------ invoice
def live_invoice(org, order_id) -> Optional[ServiceJobInvoice]:
    return (ServiceJobInvoice.query.filter(ServiceJobInvoice.organization_id == org,
                                           ServiceJobInvoice.work_order_id == int(order_id),
                                           ServiceJobInvoice.status != INV_VOID).first())


def company_tax_percent(org) -> Decimal:
    from app.models.organization import Organization

    row = db.session.get(Organization, org)
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", (getattr(row, "tax_jurisdiction", "") or ""))
    return Decimal(m.group(1)) if m else Decimal("0")


def _next_invoice_number(org) -> str:
    last = ServiceJobInvoice.query.filter_by(organization_id=org).order_by(ServiceJobInvoice.id.desc()).first()
    n = int(last.number.rsplit("-", 1)[-1]) if last is not None else 0
    return f"SINV-{n + 1:04d}"


def invoice_preview(org, order, *, bill_rate=None) -> dict:
    """What the invoice would bill, line by line, from approved entries only."""
    approved = [e for e in entries(org, order.id) if e.status == ENTRY_APPROVED]
    hours = sum((Decimal(e.hours) for e in approved if e.kind == KIND_TIME), Decimal("0"))
    parts = [e for e in approved if e.kind == KIND_PART]
    parts_total = sum((_money(Decimal(e.quantity) * Decimal(e.unit_price)) for e in parts), Decimal("0"))
    waiting = [e for e in entries(org, order.id) if e.status == ENTRY_SUBMITTED and e.kind != KIND_PHOTO]
    changes = [c for c in changes_for(org, order.id) if c.status == CH_APPROVED]
    change_total = sum((_money(c.amount) for c in changes), Decimal("0"))
    if order.pricing_mode == PRICING_FLAT:
        subtotal, lines = _money(order.flat_rate_amount or 0), [f"Flat rate: {order.summary}"]
    else:
        rate = _money(bill_rate) if bill_rate not in (None, "") else None
        labour = _money(hours * rate) if rate is not None else None
        subtotal = (labour + parts_total) if labour is not None else None
        lines = ([f"Labour {hours} h x ${rate}"] if rate is not None else []) + [f"{p.quantity} x {p.description}" for p in parts]
    if subtotal is not None:
        subtotal += change_total
    lines += [f"Change {c.number}: {c.description} (${c.amount})" for c in changes]
    waiting_changes = [c for c in changes_for(org, order.id) if c.status == CH_PROPOSED]
    return {"hours": hours, "parts_total": parts_total, "subtotal": subtotal, "lines": lines, "waiting": waiting,
            "changes_total": change_total, "waiting_changes": waiting_changes}


def create_invoice(org, order_id, *, user, bill_rate=None, tax_percent=None, billed_to_name=None, billed_to_email=None):
    _actor(user)
    order = sw.get(org, order_id)
    if order.status not in (SWO_CONFIRMED, SWO_COMPLETED):
        raise ServiceError("Get the customer's approval first: move the call to Customer confirmed.")
    if order.pricing_mode is None:
        raise ServiceError("Choose flat rate or time and materials first.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call already has an invoice.")
    if order.pricing_mode == PRICING_TM and bill_rate in (None, ""):
        raise ServiceError("Enter the hourly billing rate.")
    if order.pricing_mode == PRICING_TM:
        bill_rate = _num(bill_rate, "Hourly billing rate")
    preview = invoice_preview(org, order, bill_rate=bill_rate)
    if preview["waiting"]:
        raise ServiceError("Approve or reject the time and parts that are waiting before invoicing.")
    if preview["waiting_changes"]:
        raise ServiceError("A change is still waiting for the customer's answer. Record it before invoicing.")
    subtotal = preview["subtotal"]
    if subtotal is None or subtotal <= 0:
        raise ServiceError("There is nothing to bill yet.")
    if tax_percent in (None, ""):
        from app.models.quick_quote import QuickQuote

        quoted = QuickQuote.query.filter_by(organization_id=org, work_order_id=order.id).first()
        pct = Decimal(quoted.tax_percent) if quoted is not None else company_tax_percent(org)
    else:
        pct = _num(tax_percent, "HST percent", maximum=Decimal("30"), allow_zero=True)
    tax = _money(subtotal * pct / Decimal("100"))
    invoice = ServiceJobInvoice(organization_id=org, work_order_id=order.id, number=_next_invoice_number(org), status=INV_SENT,
                                basis=order.pricing_mode, description="\n".join(preview["lines"]), subtotal=subtotal,
                                tax_percent=pct, tax_amount=tax, total=subtotal + tax, amount_paid=Decimal("0"),
                                billed_to_name=(billed_to_name or (order.contact.name if order.contact else None)) or None,
                                billed_to_email=(billed_to_email or (getattr(order.contact, "email", None) if order.contact else None)) or None,
                                created_by_name=_actor(user))
    db.session.add(invoice)
    db.session.flush()
    _event(org, order, "invoiced", user, note=f"{invoice.number} ${invoice.total}")
    db.session.commit()
    return invoice


def void_invoice(org, order_id, *, user, reason) -> ServiceJobInvoice:
    _actor(user)
    invoice = live_invoice(org, order_id)
    if invoice is None:
        raise ServiceError("There is no invoice to void.")
    if not (reason or "").strip():
        raise ServiceError("Say why the invoice is voided.")
    if any(p.status == PAY_RECEIVED for p in payments(org, invoice.id)):
        raise ServiceError("Reverse the payments first, then void the invoice.")
    invoice.status, invoice.void_reason = INV_VOID, reason.strip()[:300]
    _event(org, sw.get(org, order_id), "invoice voided", user, note=invoice.number)
    db.session.commit()
    return invoice


# ------------------------------------------------------------------------------------------------ payments
def payments(org, invoice_id):
    return ServiceJobPayment.query.filter_by(organization_id=org, invoice_id=int(invoice_id)).order_by(ServiceJobPayment.id).all()


def record_payment(org, order_id, *, user, amount, method, received_on=None, note="", submission_token=None) -> ServiceJobPayment:
    _actor(user)
    token = _token(submission_token)
    if token:
        earlier = ServiceJobPayment.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    invoice = live_invoice(org, order_id)
    if invoice is None:
        raise ServiceError("Invoice the call first.")
    if method not in PAY_METHODS:
        raise ServiceError("Choose how it was paid.")
    value = _num(amount, "Amount").quantize(CENT)
    owing = Decimal(invoice.total) - Decimal(invoice.amount_paid)
    if value > owing:
        raise ServiceError(f"That is more than is owing (${owing}).")
    pay = ServiceJobPayment(organization_id=org, invoice_id=invoice.id, amount=value, method=method,
                            received_on=received_on or date.today(), note=(note or "").strip()[:300] or None,
                            submission_token=token, recorded_by_name=_actor(user))
    db.session.add(pay)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        earlier = ServiceJobPayment.query.filter_by(organization_id=org, submission_token=token).first() if token else None
        if earlier is None:
            raise
        earlier.replayed = True
        return earlier
    invoice.amount_paid = Decimal(invoice.amount_paid) + value
    if invoice.amount_paid >= invoice.total:
        invoice.status = INV_PAID
    _event(org, sw.get(org, order_id), "payment received", user, note=f"${value} {method}")
    db.session.commit()
    return pay


def reverse_payment(org, order_id, payment_id, *, user, reason) -> ServiceJobPayment:
    _actor(user)
    invoice = live_invoice(org, order_id)
    pay = db.session.get(ServiceJobPayment, int(payment_id)) if str(payment_id or "").isdigit() else None
    if invoice is None or pay is None or pay.organization_id != org or pay.invoice_id != invoice.id:
        raise ServiceError("Not found.")
    if pay.status == PAY_REVERSED:
        raise ServiceError("That payment is already reversed.")
    if not (reason or "").strip():
        raise ServiceError("Say why the payment is reversed.")
    pay.status, pay.reversed_by_name, pay.reversed_reason = PAY_REVERSED, _actor(user), reason.strip()[:300]
    invoice.amount_paid = Decimal(invoice.amount_paid) - Decimal(pay.amount)
    if invoice.status == INV_PAID:
        invoice.status = INV_SENT
    _event(org, sw.get(org, order_id), "payment reversed", user, note=f"${pay.amount}")
    db.session.commit()
    return pay


# ------------------------------------------------------------------------------------------------ profit
def profit(org, order_id) -> dict:
    """Source-based profit of the call: invoice before tax less approved labour and approved parts, each once."""
    from app.services.employee_rates import GAP_WORDS, UserRateBook

    order = sw.get(org, order_id)
    invoice = live_invoice(org, order.id)
    approved = [e for e in entries(org, order.id) if e.status == ENTRY_APPROVED]
    book, labour, gaps = UserRateBook(org), Decimal("0"), {}
    for e in (x for x in approved if x.kind == KIND_TIME):
        gap = book.gap(e.entered_by_user_id, e.work_date)
        if gap is not None:
            gaps[gap] = gaps.get(gap, Decimal("0")) + Decimal(e.hours)
        else:
            labour += Decimal(e.hours) * book.on(e.entered_by_user_id, e.work_date).loaded_rate
    parts_cost = sum((_money(Decimal(e.quantity) * Decimal(e.unit_cost)) for e in approved if e.kind == KIND_PART), Decimal("0"))
    out = {"invoice": invoice, "revenue": _money(invoice.subtotal) if invoice is not None else None,
           "parts_cost": _money(parts_cost), "hours": sum((Decimal(e.hours) for e in approved if e.kind == KIND_TIME), Decimal("0"))}
    if invoice is None:
        return {**out, "state": "NO_INVOICE"}
    if gaps:
        return {**out, "state": "INCOMPLETE", "gaps": [{"reason": r, "hours": h, "words": GAP_WORDS[r]} for r, h in sorted(gaps.items())]}
    labour = _money(labour)
    cost = labour + _money(parts_cost)
    return {**out, "state": "OK", "labour_cost": labour, "total_cost": cost, "profit": out["revenue"] - cost,
            "margin": (out["revenue"] - cost) / out["revenue"] if out["revenue"] else None}


# ------------------------------------------------------------------------------------------------ change orders
def changes_for(org, order_id):
    return ServiceJobChange.query.filter_by(organization_id=org, work_order_id=int(order_id)).order_by(ServiceJobChange.number).all()


def propose_change(org, order_id, *, user, description, amount, submission_token=None) -> ServiceJobChange:
    """Extra or credited work after pricing, before invoicing. It bills nothing until the customer approves it by name."""
    _actor(user)
    token = _token(submission_token)
    if token:
        earlier = ServiceJobChange.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    order = sw.get(org, order_id)
    if order.status in (SWO_COMPLETED, SWO_CANCELLED):
        raise ServiceError("This call is closed.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call is already invoiced. Void the invoice first to add a change.")
    text = " ".join((description or "").split())
    if not text:
        raise ServiceError("Say what the change is.")
    try:
        value = _money(Decimal(str(amount).replace(",", "").replace("$", "").strip()))
    except (InvalidOperation, ValueError):
        raise ServiceError("Enter the change amount as a number (a credit is negative).")
    if value == 0 or abs(value) > Decimal("1000000"):
        raise ServiceError("Enter the change amount as a number (a credit is negative).")
    last = ServiceJobChange.query.filter_by(organization_id=org, work_order_id=order.id).order_by(ServiceJobChange.number.desc()).first()
    row = ServiceJobChange(organization_id=org, work_order_id=order.id, number=(last.number + 1) if last else 1,
                           description=text[:300], amount=value, status=CH_PROPOSED, submission_token=token,
                           created_by_name=_actor(user))
    db.session.add(row)
    _event(org, order, "change proposed", user, note=f"{text[:80]} ${value}")
    db.session.commit()
    return row


def decide_change(org, order_id, change_id, *, user, approve, decided_by, note="") -> ServiceJobChange:
    _actor(user)
    order = sw.get(org, order_id)
    row = db.session.get(ServiceJobChange, int(change_id)) if str(change_id or "").isdigit() else None
    if row is None or row.organization_id != org or row.work_order_id != order.id:
        raise ServiceError("Not found.")
    if row.status != CH_PROPOSED:
        raise ServiceError("That change has already been answered.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call is already invoiced. Void the invoice first to change what it bills.")
    who = " ".join((decided_by or "").split())
    if not who:
        raise ServiceError("Say who at the customer answered.")
    if not approve and not (note or "").strip():
        raise ServiceError("Say why it was declined.")
    row.status = CH_APPROVED if approve else CH_DECLINED
    row.decided_by_name, row.decision_note, row.decided_at = who[:160], (note or "").strip()[:300] or None, datetime.utcnow()
    _event(org, order, "change approved" if approve else "change declined", user, note=f"{row.number}: {who[:80]}")
    db.session.commit()
    return row


# ------------------------------------------------------------------------------------------------ closeout
def closeout_check(org, order_id) -> dict:
    """What stands between this call and Completed. ``blockers`` must be empty; ``owing`` is a warning to acknowledge."""
    order = sw.get(org, order_id)
    invoice = live_invoice(org, order.id)
    blockers = []
    if order.status != SWO_CONFIRMED:
        blockers.append("The customer must approve the work first.")
    if any(e.status == ENTRY_SUBMITTED and e.kind != KIND_PHOTO for e in entries(org, order.id)):
        blockers.append("Some time or parts are still waiting for approval.")
    if any(c.status == CH_PROPOSED for c in changes_for(org, order.id)):
        blockers.append("A change is still waiting for the customer's answer.")
    if invoice is None:
        blockers.append("Invoice the call.")
    owing = (Decimal(invoice.total) - Decimal(invoice.amount_paid)) if invoice is not None else None
    return {"blockers": blockers, "owing": owing, "invoice": invoice}


def close_out(org, order_id, *, user, accept_balance_owing=False) -> dict:
    """Complete the call. Refused while anything is unreviewed, unanswered or uninvoiced; a balance still owing needs
    an explicit acknowledgement (it stays on the invoice and can still be paid after closeout)."""
    _actor(user)
    check = closeout_check(org, order_id)
    if check["blockers"]:
        raise ServiceError(check["blockers"][0])
    if check["owing"] and check["owing"] > 0 and not accept_balance_owing:
        raise ServiceError(f"${check['owing']} is still owing. Close it anyway only if that is intended.")
    sw.advance(org, order_id, SWO_COMPLETED, user=user,
               note="Closed out" + (f" with ${check['owing']} still owing" if check["owing"] and check["owing"] > 0 else ", paid in full"))
    return summary(org, order_id)


def summary(org, order_id) -> dict:
    order = sw.get(org, order_id)
    es = entries(org, order.id)
    return {"order": order, "invoice": live_invoice(org, order.id), "money": profit(org, order.id),
            "photos": sum(1 for e in es if e.kind == KIND_PHOTO),
            "changes": [c for c in changes_for(org, order.id) if c.status == CH_APPROVED]}


# ------------------------------------------------------------------------------------------------ invoice PDF and delivery
def invoice_pdf(org, order_id, *, invoice=None) -> bytes:
    from app.models.organization import Organization
    from app.services import service_documents as docs

    order = sw.get(org, order_id)
    invoice = invoice or live_invoice(org, order.id)
    if invoice is None or invoice.work_order_id != order.id:
        raise ServiceError("There is no invoice for this call.")
    company = db.session.get(Organization, org)
    paid = [f"Payment {p.received_on}: ${p.amount} ({p.method.replace('_', ' ').lower()})"
            for p in payments(org, invoice.id) if p.status == PAY_RECEIVED]
    return docs.render_invoice_pdf(invoice, order, company=(company.display_name or company.legal_name or "").strip(),
                                   bill_to=invoice.billed_to_name or order.client.name,
                                   site=order.location.label + (f", {order.location.street_address}" if order.location.street_address else ""),
                                   paid_lines=paid)


def send_invoice(org, order_id, *, user) -> object:
    """Hand the invoice and its PDF to the billed-to email through the one email pipeline. With the local/test transport or
    an allow-list this is CAPTURED, never sent: the returned message status says which. Recorded on the call."""
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_SERVICE_INVOICE
    from app.services import transactional_email as tx

    _actor(user)
    order = sw.get(org, order_id)
    invoice = live_invoice(org, order.id)
    if invoice is None:
        raise ServiceError("Invoice the call first.")
    email = (invoice.billed_to_email or "").strip()
    if not email:
        raise ServiceError("There is no email address to send the invoice to. Add one on the invoice, or download the PDF.")
    company = db.session.get(Organization, org)
    message = tx.send_transactional_message(
        TEMPLATE_SERVICE_INVOICE, email,
        {"company_name": (company.display_name or company.legal_name or "").strip(), "invoice_number": invoice.number,
         "total": str(invoice.total), "balance_due": str(Decimal(invoice.total) - Decimal(invoice.amount_paid)),
         "organization_id": org},
        related_type="SERVICE_INVOICE", related_id=invoice.id,
        attachments=(tx.EmailAttachment(filename=f"{invoice.number}.pdf", content=invoice_pdf(org, order.id, invoice=invoice)),))
    _event(org, order, "invoice delivery " + message.status.lower().replace("_", " "), user, note=f"{invoice.number} to {email}")
    db.session.commit()
    return message


def invoice_deliveries(invoice):
    from app.models.transactional_message import TransactionalMessage

    return (TransactionalMessage.query.filter_by(related_type="SERVICE_INVOICE", related_id=str(invoice.id))
            .order_by(TransactionalMessage.id.desc()).all())
