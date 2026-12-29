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

import functools
import hashlib
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import text as sa_text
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
from app.services.local_time import local_today
from app.services.service_work_orders import ServiceError, _actor, _event

CENT = Decimal("0.01")
MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_TYPES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))


def _money(value, what="That amount") -> Decimal:
    """Round to cents, but only a figure the stored column can keep: bounds are judged before anything is quantized."""
    from app.services.money_input import fit

    return fit(value, what)


def _num(raw, label, *, minimum=Decimal("0"), maximum=None, allow_zero=False, currency=False) -> Decimal:
    """Every typed number goes through the strict reader (see money_input): no guessing, no silent rounding to zero. A dollar sign
    is read only where a money amount is typed (currency=True), never in hours, quantity or a percent."""
    from app.services.money_input import parse_decimal

    return parse_decimal(raw, label, minimum=minimum, maximum=maximum, allow_zero=allow_zero, currency=currency)


def claim_invoicing(org) -> None:
    """The company claim (see company_claim): service and project money share it."""
    from app.services.company_claim import claim_company

    claim_company(org)


def invoicing(fn):
    """Run an invoice action under the company claim; any refusal or failure rolls back so the claim is released."""
    from app.services.company_claim import serialised

    return serialised(fn)


def _token(raw) -> Optional[str]:
    return ((raw or "").strip()[:64]) or None


def _order_open_for_work(org, order_id, user, *, field: bool) -> ServiceWorkOrder:
    order = sw.get(org, order_id)
    if order.status != SWO_IN_PROGRESS:
        raise ServiceError("Time, parts and photos go on a call that is in progress.")
    if field and (order.assigned_user_id is None or int(order.assigned_user_id) != int(getattr(user, "id", 0) or 0)):
        raise ServiceError("This call is no longer assigned to you.")
    return order


USED_ELSEWHERE = "That form was already used for something else, so nothing was added. Open the page again and enter it again."


def _existing(org, token, order_id=None, kind=None):
    """The entry this served form already made. A form's token belongs to one call and one kind of entry: the same token
    arriving for another call or another kind is never a retry, so it is refused instead of reporting a Saved that added nothing."""
    row = ServiceJobEntry.query.filter_by(organization_id=org, submission_token=token).first() if token else None
    if row is not None and order_id is not None and (int(row.work_order_id) != int(order_id) or (kind and row.kind != kind)):
        raise ServiceError(USED_ELSEWHERE)
    return row


def _add(org, order, user, **fields) -> ServiceJobEntry:
    token = fields.get("submission_token")
    row = ServiceJobEntry(organization_id=org, work_order_id=order.id, entered_by_user_id=getattr(user, "id", None),
                          entered_by_name=_actor(user), **fields)
    db.session.add(row)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        earlier = _existing(org, token, order.id, fields['kind'])
        if earlier is None:
            raise
        earlier.replayed = True
        return earlier
    return row


# ------------------------------------------------------------------------------------------------ Field entries
def add_time(org, order_id, *, user, hours, work_date=None, note="", field=True, submission_token=None, seen_cycle=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token, order_id, KIND_TIME)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    sw.check_cycle(org, order.id, seen_cycle)  # a page served before the call moved on cannot add to the revised work
    h = _num(hours, "Hours", maximum=Decimal("24"))
    day = work_date or local_today()  # the company's day, not the server's: a 9 pm entry belongs to today
    if day > local_today():
        raise ServiceError("The work date cannot be in the future.")
    row = _add(org, order, user, kind=KIND_TIME, work_date=day, hours=h.quantize(CENT), description=(note or "").strip()[:300],
               status=ENTRY_SUBMITTED, submission_token=token)
    if not getattr(row, "replayed", False):
        _event(org, order, "time entered", user, note=f"{h} h")
    db.session.commit()
    return row


def add_part(org, order_id, *, user, description, quantity, field=True, submission_token=None, seen_cycle=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token, order_id, KIND_PART)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    sw.check_cycle(org, order.id, seen_cycle)  # a page served before the call moved on cannot add to the revised work
    text = " ".join((description or "").split())
    if not text:
        raise ServiceError("Say what the part is.")
    q = _num(quantity, "Quantity", maximum=Decimal("100000"))
    row = _add(org, order, user, kind=KIND_PART, work_date=local_today(), description=text[:300], quantity=q.quantize(CENT),
               status=ENTRY_SUBMITTED, submission_token=token)
    if not getattr(row, "replayed", False):
        _event(org, order, "part used", user, note=f"{q} x {text[:80]}")
    db.session.commit()
    return row


def add_photo(org, order_id, *, user, data: bytes, caption="", field=True, submission_token=None, seen_cycle=None) -> ServiceJobEntry:
    token = _token(submission_token)
    earlier = _existing(org, token, order_id, KIND_PHOTO)
    if earlier is not None:
        earlier.replayed = True
        return earlier
    order = _order_open_for_work(org, order_id, user, field=field)
    sw.check_cycle(org, order.id, seen_cycle)  # a page served before the call moved on cannot add to the revised work
    if not data:
        raise ServiceError("Choose a photo.")
    if len(data) > MAX_PHOTO_BYTES:
        raise ServiceError("That photo is too large. Keep it under 8 MB.")
    mime = next((m for sig, m in PHOTO_TYPES if data.startswith(sig)), None)
    if mime == "image/webp" and data[8:12] != b"WEBP":
        mime = None
    if mime is None:
        raise ServiceError("Add a JPEG, PNG or WebP photo.")
    row = _add(org, order, user, kind=KIND_PHOTO, work_date=local_today(), description=(caption or "").strip()[:300],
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


@invoicing
def withdraw_entry(org, order_id, entry_id, *, user, seen_cycle=None) -> ServiceJobEntry:
    """A technician takes back their own time or part entry that the office has not reviewed yet (a mistyped 15 for 1.5).
    The entry stays in the history as sent back and bills nothing; they can enter it again correctly."""
    actor = _actor(user)
    order = sw.get(org, order_id)
    row = entry_or_error(org, order_id, entry_id)
    if row.entered_by_user_id is None or int(row.entered_by_user_id) != int(getattr(user, "id", 0) or 0):
        raise ServiceError("You can only take back your own entries.")
    sw.check_cycle(org, order.id, seen_cycle)
    if row.kind == KIND_PHOTO:
        raise ServiceError("Photos stay on the call. Ask the office if one must go.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call is already invoiced. Ask the office.")
    if order.status != SWO_IN_PROGRESS:
        raise ServiceError("The call is no longer in progress. Ask the office to send it back.")
    if row.status != ENTRY_SUBMITTED:
        raise ServiceError("The office has already answered that entry.")
    row.status = ENTRY_REJECTED
    row.reviewed_by_name, row.reviewed_at, row.review_note = actor, datetime.utcnow(), f"Taken back by {actor}"
    _event(org, order, "entry withdrawn", user, note=f"{row.kind.lower()} {row.description[:80]}")
    db.session.commit()
    return row


# ------------------------------------------------------------------------------------------------ office review
@invoicing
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
        if row.status == (ENTRY_APPROVED if approve else ENTRY_REJECTED) and row.reviewed_by_name:
            return row  # the same decision pressed twice: it stands, nothing is recorded again
        raise ServiceError("That entry has already been reviewed.")
    if approve and row.kind == KIND_PART:
        cost = _num(unit_cost, "Cost each", allow_zero=True, currency=True).quantize(CENT)
        price = _num(unit_price, "Price each", allow_zero=True, currency=True).quantize(CENT)
        _money(Decimal(row.quantity) * cost, "That part's cost")      # the line must fit what is stored, before anything is changed
        _money(Decimal(row.quantity) * price, "That part's price")
        row.unit_cost, row.unit_price = cost, price
    elif not approve and not (note or "").strip():
        raise ServiceError("Say why it was rejected.")
    row.status = ENTRY_APPROVED if approve else ENTRY_REJECTED
    row.reviewed_by_name, row.reviewed_at, row.review_note = _actor(user), datetime.utcnow(), (note or "").strip()[:300] or None
    _event(org, order, "entry approved" if approve else "entry rejected", user, note=f"{row.kind.lower()} {row.description[:80]}")
    db.session.commit()
    return row


@invoicing
def confirm_with_customer(org, order_id, *, user, approved_by_name, seen_cycle=None, seen_pricing=None) -> ServiceWorkOrder:
    """Record the customer's approval by name, then move the call to Customer confirmed. A page served before the technician
    corrected the work and pressed Work done again cannot confirm the revised work."""
    if seen_cycle in (None, "") or seen_pricing in (None, ""):
        raise ServiceError("Open the call again and record the customer's approval from its page, so it is tied to the work and the "
                           "price you checked. Nothing was recorded.")
    sw.check_cycle(org, order_id, seen_cycle)
    sw.check_pricing(org, order_id, seen_pricing)
    who = " ".join((approved_by_name or "").split())
    if not who:
        raise ServiceError("Say who at the customer approved the work.")
    return sw.advance(org, order_id, SWO_CONFIRMED, user=user, note=f"Approved by {who[:120]}", via_control=True)


# ------------------------------------------------------------------------------------------------ invoice
def live_invoice(org, order_id, *, lock: bool = False) -> Optional[ServiceJobInvoice]:
    """The call's live invoice. lock=True takes a row lock (FOR UPDATE on PostgreSQL) and refreshes the row, so two
    simultaneous payments or reversals on one invoice are applied one after the other, each seeing the other."""
    q = ServiceJobInvoice.query.filter(ServiceJobInvoice.organization_id == org,
                                       ServiceJobInvoice.work_order_id == int(order_id),
                                       ServiceJobInvoice.status != INV_VOID)
    return (q.with_for_update().populate_existing().first()) if lock else q.first()


STALE_INVOICE = ("This invoice was changed, paid, voided or replaced after you opened this page, or the form was incomplete, "
                 "so nothing was recorded. Reload the call, check the invoice, and do it again on purpose.")


def invoice_basis(org, invoice) -> str:
    """What a served payment or void form was shown: this invoice, its status, amounts, recipient and received payments."""
    received = "|".join(f"{p.id}:{p.amount}" for p in payments(org, invoice.id) if p.status == PAY_RECEIVED)
    raw = (f"invoice|{org}|{invoice.id}|{invoice.number}|{invoice.status}|{invoice.subtotal}|{invoice.tax_amount}|{invoice.total}|"
           f"{invoice.amount_paid}|{invoice.billed_to_name}|{invoice.billed_to_email}|{received}")
    return hashlib.sha256(raw.encode()).hexdigest()


def send_basis(org, invoice) -> str:
    """A send form also covers how many times it was already delivered, so an old form replayed sends nothing twice."""
    return hashlib.sha256(f"send|{invoice_basis(org, invoice)}|{len(invoice_deliveries(invoice))}".encode()).hexdigest()


def _bound_invoice(org, order_id, expect_invoice_id, expect_basis, basis_fn=None):
    """The call's live invoice, refused unless it is the one the form was served for (id and state). Both references absent =
    a direct service call (a test or an import); the Office screens always pass both, and a missing one is refused."""
    invoice = live_invoice(org, order_id)
    if expect_invoice_id is None and expect_basis is None:
        return invoice
    try:
        wanted = int(expect_invoice_id)
    except (TypeError, ValueError):
        raise ServiceError(STALE_INVOICE)
    if invoice is None or invoice.id != wanted or not expect_basis or expect_basis != (basis_fn or invoice_basis)(org, invoice):
        raise ServiceError(STALE_INVOICE)
    return invoice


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
    parts_total = _money(sum((_money(Decimal(e.quantity) * Decimal(e.unit_price), "A part line") for e in parts), Decimal("0")), "The parts total")
    waiting = [e for e in entries(org, order.id) if e.status == ENTRY_SUBMITTED and e.kind != KIND_PHOTO]
    changes = [c for c in changes_for(org, order.id) if c.status == CH_APPROVED]
    change_total = _money(sum((_money(c.amount) for c in changes), Decimal("0")), "The changes total")
    if order.pricing_mode == PRICING_FLAT:
        subtotal, lines = _money(order.flat_rate_amount or 0), [f"Flat rate: {order.summary}"]
    else:
        rate = _num(bill_rate, "Hourly billing rate", currency=True) if bill_rate not in (None, "") else None
        labour = _money(hours * rate, "The labour") if rate is not None else None
        subtotal = _money(labour + parts_total, "The invoice subtotal") if labour is not None else None
        lines = ([f"Labour {hours} h x ${rate}"] if rate is not None else []) + [f"{p.quantity} x {p.description}" for p in parts]
    if subtotal is not None:
        subtotal = _money(subtotal + change_total, "The invoice subtotal")
    lines += [f"Change {c.number}: {c.description} (${c.amount})" for c in changes]
    waiting_changes = [c for c in changes_for(org, order.id) if c.status == CH_PROPOSED]
    return {"hours": hours, "parts_total": parts_total, "subtotal": subtotal, "lines": lines, "waiting": waiting,
            "changes_total": change_total, "waiting_changes": waiting_changes}


def invoice_creation_basis(org, order_id):
    """Include voided invoices so forms opened before a void cannot reissue the original charge."""
    latest = (ServiceJobInvoice.query.filter_by(organization_id=org, work_order_id=order_id)
              .order_by(ServiceJobInvoice.id.desc()).first())
    return str(latest.id) if latest else "0"


def billing_basis(org, order_id) -> str:
    """Everything an invoice would be built from, as a page saw it: the call's state and price, each time and part entry and its
    decision, and each change and its answer. An invoice form served before any of it moved cannot create an invoice."""
    order = sw.get(org, order_id)
    rows = [f"{e.id}:{e.kind}:{e.status}:{e.hours}:{e.quantity}:{e.unit_price}:{e.unit_cost}" for e in entries(org, order.id)]
    changes = [f"{c.id}:{c.status}:{c.amount}" for c in changes_for(org, order.id)]
    live = live_invoice(org, order.id)
    raw = f"billing|{order.id}|{order.status}|{order.pricing_mode}|{order.flat_rate_amount}|{sw.pricing_version(org, order.id)}|{'|'.join(rows)}|{'|'.join(changes)}|{live.id if live else ''}"
    return hashlib.sha256(raw.encode()).hexdigest()


def closeout_basis(org, order_id) -> str:
    """What a closeout form was shown: the call, its invoice and exactly what was owing, and what still blocked it."""
    check = closeout_check(org, order_id)
    inv = check["invoice"]
    raw = f"closeout|{billing_basis(org, order_id)}|{invoice_basis(org, inv) if inv else ''}|{check['owing']}|{'|'.join(check['blockers'])}"
    return hashlib.sha256(raw.encode()).hexdigest()


STALE_BILLING = ("The work, the changes or the price on this call moved after you opened this page, so nothing was recorded. "
                 "Reload the call, check what it bills now, and do it again on purpose.")


@invoicing
def create_invoice(org, order_id, *, user, bill_rate=None, tax_percent=None, billed_to_name=None, billed_to_email=None, expect_basis=None, expect_creation_basis=None):
    _actor(user)
    order = sw.get(org, order_id)
    if expect_basis is not None and expect_basis != billing_basis(org, order.id):
        raise ServiceError(STALE_BILLING)
    if order.status not in (SWO_CONFIRMED, SWO_COMPLETED):
        raise ServiceError("Get the customer's approval first: move the call to Customer confirmed.")
    if order.pricing_mode is None:
        raise ServiceError("Choose flat rate or time and materials first.")
    if live_invoice(org, order.id) is not None:
        raise ServiceError("This call already has an invoice.")
    if expect_creation_basis is not None and expect_creation_basis != invoice_creation_basis(org, order.id):
        raise ServiceError(STALE_INVOICE)
    if order.pricing_mode == PRICING_TM and bill_rate in (None, ""):
        raise ServiceError("Enter the hourly billing rate.")
    if order.pricing_mode == PRICING_TM:
        bill_rate = _num(bill_rate, "Hourly billing rate", currency=True)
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
    tax = _money(subtotal * pct / Decimal("100"), "The tax")
    _money(subtotal + tax, "The invoice total")      # everything must fit the stored precision before a number is used or a row is added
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


@invoicing
def void_invoice(org, order_id, *, user, reason, expect_invoice_id=None, expect_basis=None) -> ServiceJobInvoice:
    _actor(user)
    if expect_invoice_id is not None or expect_basis is not None:
        try:
            wanted = int(expect_invoice_id)
        except (TypeError, ValueError):
            raise ServiceError(STALE_INVOICE)
        shown = db.session.get(ServiceJobInvoice, wanted)
        if shown is not None and shown.organization_id == org and shown.work_order_id == int(order_id) and shown.status == INV_VOID:
            return shown        # an exact retry of a void that already happened: nothing else (a replacement invoice) is touched
    invoice = _bound_invoice(org, order_id, expect_invoice_id, expect_basis)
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


def _same_payment_or_refuse(earlier, order_id, amount, method, received_on=None, note="", expect_invoice_id=None) -> None:
    """A repeated press carries the same id AND the same payment. The same id with a different call, amount or method is a
    changed retry: it must not quietly report the earlier payment as the one just typed."""
    try:
        same_amount = _num(amount, "Amount", currency=True).quantize(CENT) == Decimal(earlier.amount)
    except ServiceError:
        same_amount = False
    same_day = received_on is None or received_on == earlier.received_on
    same_note = ((note or "").strip()[:300] or None) == (earlier.note or None)
    same_invoice = expect_invoice_id is None or str(expect_invoice_id).strip() == str(earlier.invoice_id)
    if not (same_amount and same_day and same_note and same_invoice and method == earlier.method
            and int(db.session.get(ServiceJobInvoice, earlier.invoice_id).work_order_id) == int(order_id)):
        raise ServiceError("That payment id was already used for a different payment. Nothing was recorded. "
                           "Reload the page and enter the payment again.")


@invoicing
def record_payment(org, order_id, *, user, amount, method, received_on=None, note="", submission_token=None,
                   expect_invoice_id=None, expect_basis=None, confirm_duplicate=False) -> ServiceJobPayment:
    _actor(user)
    token = _token(submission_token)
    if token:
        earlier = ServiceJobPayment.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            _same_payment_or_refuse(earlier, order_id, amount, method, received_on, note, expect_invoice_id)
            earlier.replayed = True
            return earlier
    invoice = _bound_invoice(org, order_id, expect_invoice_id, expect_basis)
    if invoice is None:
        raise ServiceError("Invoice the call first.")
    if method not in PAY_METHODS:
        raise ServiceError("Choose how it was paid.")
    value = _num(amount, "Amount", currency=True).quantize(CENT)
    owing = Decimal(invoice.total) - Decimal(invoice.amount_paid)
    if value > owing:
        raise ServiceError(f"That is more than is owing (${owing}).")
    if received_on is not None and received_on > local_today():
        raise ServiceError("The date received cannot be in the future.")
    if not confirm_duplicate:
        # The same payment, entered again within moments by a reload or a second tab (a new page id each time), is much more
        # likely a mistake than a second payment: say so and let the office confirm a real second one (as for project invoices).
        from datetime import datetime, timedelta

        twin = ServiceJobPayment.query.filter(
            ServiceJobPayment.organization_id == org, ServiceJobPayment.invoice_id == invoice.id,
            ServiceJobPayment.status == PAY_RECEIVED, ServiceJobPayment.amount == value, ServiceJobPayment.method == method,
            ServiceJobPayment.received_on == (received_on or local_today()),
            ServiceJobPayment.created_at >= datetime.utcnow() - timedelta(minutes=2)).first()
        if twin is not None:
            raise ServiceError("This exact payment was just recorded. If the customer really paid twice, tick that it is "
                               "a second payment. Nothing was recorded.")
    pay = ServiceJobPayment(organization_id=org, invoice_id=invoice.id, amount=value, method=method,
                            received_on=received_on or local_today(), note=(note or "").strip()[:300] or None,
                            submission_token=token, recorded_by_name=_actor(user))
    db.session.add(pay)
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        earlier = ServiceJobPayment.query.filter_by(organization_id=org, submission_token=token).first() if token else None
        if earlier is None:
            raise
        _same_payment_or_refuse(earlier, order_id, amount, method, received_on, note, expect_invoice_id)
        earlier.replayed = True
        return earlier
    invoice.amount_paid = Decimal(invoice.amount_paid) + value
    if invoice.amount_paid >= invoice.total:
        invoice.status = INV_PAID
    _event(org, sw.get(org, order_id), "payment received", user, note=f"${value} {method}")
    db.session.commit()
    return pay


@invoicing
def reverse_payment(org, order_id, payment_id, *, user, reason, expect_invoice_id=None) -> ServiceJobPayment:
    _actor(user)
    invoice = live_invoice(org, order_id)
    if expect_invoice_id is not None and (invoice is None or str(invoice.id) != str(expect_invoice_id)):
        raise ServiceError(STALE_INVOICE)
    pay = (db.session.query(ServiceJobPayment).filter_by(id=int(payment_id)).with_for_update().populate_existing().first()
           if str(payment_id or "").isdigit() else None)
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
    result = {**out, "state": "OK", "labour_cost": labour, "total_cost": cost, "profit": out["revenue"] - cost,
              "margin": (out["revenue"] - cost) / out["revenue"] if out["revenue"] else None}
    return _with_receipts(org, order.id, result)


def _with_receipts(org, order_id, result) -> dict:
    """Where the isolated purchasing and part-source revisions are applied, a material received on a purchase order is costed by its
    posted receipt and a profit is only definitive once it is covered. Everywhere else (and before the revisions), unchanged."""
    from app.services import service_receipt_profit as rp

    return rp.apply_receipts(org, order_id, result)


# ------------------------------------------------------------------------------------------------ change orders
def changes_for(org, order_id):
    return ServiceJobChange.query.filter_by(organization_id=org, work_order_id=int(order_id)).order_by(ServiceJobChange.number).all()


@invoicing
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
    from app.services.money_input import parse_decimal

    try:
        value = parse_decimal(amount, "Change amount", minimum=Decimal("-1000000"), maximum=Decimal("1000000"), allow_negative=True, currency=True)
    except ServiceError:
        raise ServiceError("Enter the change amount as a number, with a point for decimals (a credit is negative, for example -50.00). Nothing was saved.")
    last = ServiceJobChange.query.filter_by(organization_id=org, work_order_id=order.id).order_by(ServiceJobChange.number.desc()).first()
    row = ServiceJobChange(organization_id=org, work_order_id=order.id, number=(last.number + 1) if last else 1,
                           description=text[:300], amount=value, status=CH_PROPOSED, submission_token=token,
                           created_by_name=_actor(user))
    db.session.add(row)
    _event(org, order, "change proposed", user, note=f"{text[:80]} ${value}")
    db.session.commit()
    return row


@invoicing
def decide_change(org, order_id, change_id, *, user, approve, decided_by, note="") -> ServiceJobChange:
    _actor(user)
    order = sw.get(org, order_id)
    if order.status in (SWO_COMPLETED, SWO_CANCELLED):
        raise ServiceError("This call is closed, so a change on it cannot be answered.")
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
    from app.services import service_deficiencies as sd

    open_defs = sd.open_count(org, order.id)
    if open_defs:
        blockers.append(f"{open_defs} deficienc{'y is' if open_defs == 1 else 'ies are'} still open. Mark each fixed, or leave it as it is with a reason.")
    if invoice is None:
        blockers.append("Invoice the call.")
    owing = (Decimal(invoice.total) - Decimal(invoice.amount_paid)) if invoice is not None else None
    return {"blockers": blockers, "owing": owing, "invoice": invoice}


@invoicing
def close_out(org, order_id, *, user, accept_balance_owing=False, expect_basis=None) -> dict:
    """Complete the call. Refused while anything is unreviewed, unanswered or uninvoiced; a balance still owing needs
    an explicit acknowledgement (it stays on the invoice and can still be paid after closeout)."""
    _actor(user)
    if sw.get(org, order_id).status == SWO_COMPLETED:
        return summary(org, order_id)  # closed out already (a second press or a second tab): no second event
    if expect_basis is not None and expect_basis != closeout_basis(org, order_id):
        raise ServiceError("The invoice, the balance owing or what was waiting changed after you opened this page, so nothing was "
                           "recorded. Reload the call, check the balance, and close it out again on purpose.")
    check = closeout_check(org, order_id)
    if check["blockers"]:
        raise ServiceError(check["blockers"][0])
    if check["owing"] and check["owing"] > 0 and not accept_balance_owing:
        raise ServiceError(f"${check['owing']} is still owing. Close it anyway only if that is intended.")
    sw.advance(org, order_id, SWO_COMPLETED, user=user, via_control=True,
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


@invoicing
def send_invoice(org, order_id, *, user, expect_invoice_id=None, expect_basis=None) -> object:
    """Hand the invoice and its PDF to the billed-to email through the one email pipeline. With the local/test transport or
    an allow-list this is CAPTURED, never sent: the returned message status says which. Recorded on the call."""
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_SERVICE_INVOICE
    from app.services import transactional_email as tx

    _actor(user)
    order = sw.get(org, order_id)
    invoice = _bound_invoice(org, order.id, expect_invoice_id, expect_basis, send_basis)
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
