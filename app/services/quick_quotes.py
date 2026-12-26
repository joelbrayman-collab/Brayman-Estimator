"""V2-027 contractor quick quote -> exactly one service call, with nothing retyped.

Draft (lines, HST) -> sent to the customer -> accepted (by whom, how) -> converted. Conversion makes ONE service call that
carries the customer, site, contact, wording and the quoted flat rate; the quote then says "Now a service call" and points
at it. Converting again returns the same call (nothing duplicated, even from two tabs at once). A quote that is not
accepted cannot be converted, and an accepted quote cannot be edited."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.quick_quote import (
    QQ_ACCEPTED, QQ_CONVERTED, QQ_DECLINED, QQ_DRAFT, QQ_SENT, QuickQuote, QuickQuoteLine,
)
from app.models.service_work_order import PRICING_FLAT, ServiceWorkOrder
from app.services import service_work_orders as sw
from app.services.service_job import _money, company_tax_percent
from app.services.service_work_orders import ServiceError, _actor, _now


def get(org, quote_id) -> QuickQuote:
    q = db.session.get(QuickQuote, int(quote_id)) if str(quote_id or "").isdigit() else None
    if q is None or q.organization_id != org:
        raise ServiceError("Not found.")
    return q


def list_quotes(org) -> List[QuickQuote]:
    return QuickQuote.query.filter_by(organization_id=org).order_by(QuickQuote.id.desc()).all()


def totals(quote) -> dict:
    sub = sum((_money(Decimal(l.quantity) * Decimal(l.unit_price)) for l in quote.lines), Decimal("0"))
    tax = _money(sub * Decimal(quote.tax_percent) / Decimal("100"))
    return {"subtotal": sub, "tax": tax, "total": sub + tax}


def _lines(raw) -> List[dict]:
    out = []
    for item in raw or []:
        text = " ".join((item.get("description") or "").split())
        if not text and not str(item.get("unit_price") or "").strip():
            continue  # a blank row on the form
        if not text:
            raise ServiceError("Each line needs a description.")
        try:
            q = Decimal(str(item.get("quantity") or "1").replace(",", ""))
            p = Decimal(str(item.get("unit_price")).replace(",", "").replace("$", ""))
        except (InvalidOperation, ValueError):
            raise ServiceError(f"Line '{text[:40]}': enter the quantity and price as numbers.")
        if q <= 0 or p < 0:
            raise ServiceError(f"Line '{text[:40]}': quantity must be above zero and the price cannot be negative.")
        out.append({"description": text[:300], "quantity": q.quantize(Decimal("0.01")), "unit_price": p.quantize(Decimal("0.01"))})
    if not out:
        raise ServiceError("Add at least one priced line.")
    return out


def _next_number(org) -> str:
    last = QuickQuote.query.filter_by(organization_id=org).order_by(QuickQuote.id.desc()).first()
    return f"QQ-{(int(last.number.rsplit('-', 1)[-1]) if last else 0) + 1:04d}"


def create(org, *, user, client_id, location_id, summary, lines, contact_id=None, details="", tax_percent=None,
           submission_token=None) -> QuickQuote:
    _actor(user)
    token = ((submission_token or "").strip()[:64]) or None
    if token:
        earlier = QuickQuote.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    client, location, contact = sw._parties(org, client_id, location_id, contact_id)
    summary = " ".join((summary or "").split())
    if not summary:
        raise ServiceError("Say what the quote is for.")
    rows = _lines(lines)
    try:
        pct = company_tax_percent(org) if tax_percent in (None, "") else Decimal(str(tax_percent))
    except InvalidOperation:
        raise ServiceError("HST percent: enter a number.")
    if pct < 0 or pct > 30:
        raise ServiceError("HST percent: enter a number between 0 and 30.")
    for _ in range(5):
        quote = QuickQuote(organization_id=org, number=_next_number(org), client_id=client.id, location_id=location.id,
                           contact_id=contact.id if contact else None, summary=summary[:300],
                           details=(details or "").strip()[:4000], status=QQ_DRAFT, tax_percent=pct,
                           submission_token=token, created_by_name=_actor(user))
        quote.lines = [QuickQuoteLine(position=i, **r) for i, r in enumerate(rows)]
        db.session.add(quote)
        try:
            db.session.flush()
            break
        except IntegrityError:
            db.session.rollback()
            earlier = QuickQuote.query.filter_by(organization_id=org, submission_token=token).first() if token else None
            if earlier is not None:
                earlier.replayed = True
                return earlier
    else:
        raise ServiceError("Could not number the quote. Try again.")
    db.session.commit()
    return quote


def edit(org, quote_id, *, user, lines, summary=None, details=None) -> QuickQuote:
    _actor(user)
    quote = get(org, quote_id)
    if quote.status not in (QQ_DRAFT, QQ_SENT):
        raise ServiceError("Only a quote that is not yet accepted or declined can be changed.")
    rows = _lines(lines)
    if summary is not None and " ".join(summary.split()):
        quote.summary = " ".join(summary.split())[:300]
    if details is not None:
        quote.details = details.strip()[:4000]
    quote.lines = [QuickQuoteLine(position=i, **r) for i, r in enumerate(rows)]
    quote.status = QQ_DRAFT  # a changed quote must be sent again
    db.session.commit()
    return quote


def mark_sent(org, quote_id, *, user) -> QuickQuote:
    _actor(user)
    quote = get(org, quote_id)
    if quote.status != QQ_DRAFT:
        raise ServiceError("Only a draft can be marked as sent.")
    quote.status = QQ_SENT
    db.session.commit()
    return quote


def record_acceptance(org, quote_id, *, user, accepted_by, how) -> QuickQuote:
    _actor(user)
    quote = get(org, quote_id)
    who, how = " ".join((accepted_by or "").split()), " ".join((how or "").split())
    if quote.status not in (QQ_DRAFT, QQ_SENT):
        raise ServiceError("This quote has already been answered.")
    if not who or not how:
        raise ServiceError("Say who accepted it and how (phone, email, in person).")
    quote.status, quote.accepted_by_name, quote.accepted_how, quote.accepted_at = QQ_ACCEPTED, who[:160], how[:300], _now()
    db.session.commit()
    return quote


def record_decline(org, quote_id, *, user, reason) -> QuickQuote:
    _actor(user)
    quote = get(org, quote_id)
    if quote.status not in (QQ_DRAFT, QQ_SENT):
        raise ServiceError("This quote has already been answered.")
    if not (reason or "").strip():
        raise ServiceError("Say why it was declined.")
    quote.status, quote.decline_reason = QQ_DECLINED, reason.strip()[:300]
    db.session.commit()
    return quote


def convert_to_call(org, quote_id, *, user, assign_to=None, start=None) -> ServiceWorkOrder:
    """Make the one service call for an accepted quote. Safe to repeat: the second time returns the same call
    (``call.replayed``). The call is made with a token derived from the quote and the quote's work_order_id is
    unique per company, so two simultaneous conversions still end with exactly one call."""
    _actor(user)
    quote = get(org, quote_id)
    if quote.status == QQ_CONVERTED:
        order = db.session.get(ServiceWorkOrder, quote.work_order_id)
        order.replayed = True
        return order
    if quote.status != QQ_ACCEPTED:
        raise ServiceError("Only an accepted quote can become a service call.")
    t = totals(quote)
    try:
        order = sw.create(org, user=user, client_id=quote.client_id, location_id=quote.location_id,
                          contact_id=quote.contact_id, summary=quote.summary,
                          details=(quote.details + ("\n\n" if quote.details else "") +
                                   f"From quote {quote.number}, accepted by {quote.accepted_by_name} ({quote.accepted_how})."),
                          assign_to=assign_to, start=start, submission_token=f"quote-{quote.id}")
        if order.pricing_mode is None:  # also finishes a conversion that stopped half way
            sw.set_pricing(org, order.id, user=user, mode=PRICING_FLAT, flat_rate=t["subtotal"])
    except ServiceError:
        db.session.rollback()
        raise
    quote = get(org, quote_id)
    quote.status, quote.work_order_id = QQ_CONVERTED, order.id
    if not getattr(order, "replayed", False):
        sw._event(org, order, "from quote", user, note=quote.number)
    db.session.commit()
    return order


def quote_for_call(org, order_id) -> Optional[QuickQuote]:
    return QuickQuote.query.filter_by(organization_id=org, work_order_id=int(order_id)).first()
