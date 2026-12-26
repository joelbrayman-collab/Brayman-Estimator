"""V2-027 contractor quick quote -> exactly one service call, with nothing retyped.

Draft (lines, HST) -> sent to the customer -> accepted (by whom, how) -> converted. Conversion makes ONE service call that
carries the customer, site, contact, wording and the quoted flat rate; the quote then says "Now a service call" and points
at it. Converting again returns the same call (nothing duplicated, even from two tabs at once). A quote that is not
accepted cannot be converted, and an accepted quote cannot be edited."""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.quick_quote import (
    QQ_ACCEPTED, QQ_CONVERTED, QQ_DECLINED, QQ_DRAFT, QQ_SENT, QuickQuote, QuickQuoteLine, QuickQuoteLink,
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
    quote.status = QQ_DRAFT  # a changed quote must be sent again, and the customer's old link stops working
    quote.issued_json = quote.issued_sha256 = quote.issued_at = None
    for old in QuickQuoteLink.query.filter_by(quote_id=quote.id, revoked_at=None).all():
        old.revoked_at = _now()
    db.session.commit()
    return quote


def mark_sent(org, quote_id, *, user) -> QuickQuote:
    """Freeze the quote as the customer will see it (page, PDF and acceptance all cover this exact record)."""
    _actor(user)
    quote = get(org, quote_id)
    if quote.status != QQ_DRAFT:
        raise ServiceError("Only a draft can be marked as sent.")
    from app.services import service_documents as docs

    snap = json.dumps(docs.quote_snapshot(quote, totals(quote)), sort_keys=True)
    quote.issued_json, quote.issued_sha256 = snap, hashlib.sha256(snap.encode()).hexdigest()
    quote.issued_at = _now()
    quote.status = QQ_SENT
    db.session.commit()
    return quote


def snapshot(quote) -> dict:
    if not quote.issued_json:
        raise ServiceError("Send the quote first.")
    return json.loads(quote.issued_json)


def quote_pdf(quote) -> bytes:
    from app.services import service_documents as docs

    note = ""
    if quote.status in (QQ_ACCEPTED, QQ_CONVERTED) and quote.accepted_by_name:
        note = f"Accepted by {quote.accepted_by_name} on {quote.accepted_at:%Y-%m-%d} ({quote.accepted_how})."
    return docs.render_quote_pdf(snapshot(quote), approval_note=note, sha256=quote.issued_sha256 or "")


# ---- the customer's review link (like the proposal and material-quotation links: the secret is the credential) ------
LINK_DAYS = 30


def _hash(secret) -> str:
    return hashlib.sha256((secret or "").encode()).hexdigest()


def create_link(org, quote_id, *, user, days=LINK_DAYS) -> str:
    """Make the review link; any earlier link stops working. The credential is returned once; only its hash is kept."""
    actor = _actor(user)
    quote = get(org, quote_id)
    if quote.status != QQ_SENT:
        raise ServiceError("Send the quote before making a link for the customer.")
    now = _now()
    for old in QuickQuoteLink.query.filter_by(quote_id=quote.id, revoked_at=None).all():
        old.revoked_at = now
    lookup = secrets.token_urlsafe(16)
    while QuickQuoteLink.query.filter_by(lookup_key=lookup).first() is not None:
        lookup = secrets.token_urlsafe(16)
    secret = secrets.token_urlsafe(32)
    db.session.add(QuickQuoteLink(quote_id=quote.id, lookup_key=lookup, secret_sha256=_hash(secret), created_by_name=actor,
                                  created_at=now, expires_at=now + timedelta(days=days)))
    db.session.commit()
    return f"{lookup}.{secret}"


def resolve_link(credential, *, record_view=True) -> QuickQuoteLink:
    lookup, _, secret = (credential or "").partition(".")
    link = QuickQuoteLink.query.filter_by(lookup_key=lookup).first() if lookup and secret else None
    if link is None or not secrets.compare_digest(link.secret_sha256, _hash(secret)):
        raise ServiceError("This quotation link is not valid.")
    if link.revoked_at is not None:
        raise ServiceError("This quotation link has been replaced. Ask the contractor for the current one.")
    if link.expires_at < _now():
        raise ServiceError("This quotation link has expired. Ask the contractor for a new quotation.")
    if not link.quote.issued_json:
        raise ServiceError("This quotation is no longer available.")
    if record_view:
        link.last_viewed_at = _now()
        db.session.commit()
    return link


def answer_via_link(credential, *, name, accepted, reason="") -> QuickQuote:
    link = resolve_link(credential, record_view=False)
    quote = link.quote
    who = " ".join((name or "").split())[:160]
    if quote.status != QQ_SENT:
        raise ServiceError("This quotation has already been answered.")
    if not who:
        raise ServiceError("Type your full name to answer.")
    if accepted:
        quote.status, quote.accepted_by_name, quote.accepted_how = QQ_ACCEPTED, who, "Customer link"
        quote.accepted_at, quote.accepted_method, quote.accepted_sha256 = _now(), "LINK", quote.issued_sha256
    else:
        quote.status, quote.decline_reason = QQ_DECLINED, ((reason or "").strip() or f"Declined by {who}")[:300]
    db.session.commit()
    return quote


def send_to_customer(org, quote_id, *, user, base_url) -> dict:
    """Make the link and hand the quote and its PDF to the customer's email. Delivery goes through the company's one
    email pipeline: with the local/test transport or an allow-list it is only CAPTURED, never sent (the status says so)."""
    from app.services import transactional_email as tx
    from app.models.transactional_message import TEMPLATE_QUICK_QUOTE

    quote = get(org, quote_id)
    email = (quote.contact.email if quote.contact and quote.contact.email else "").strip()
    if not email:
        raise ServiceError("The customer's contact has no email address. Add one, or share the link another way.")
    if quote.status == QQ_DRAFT:
        mark_sent(org, quote.id, user=user)
    credential = create_link(org, quote.id, user=user)
    link = f"{base_url.rstrip('/')}/service-quote/{credential}"
    snap = snapshot(quote)
    message = tx.send_transactional_message(
        TEMPLATE_QUICK_QUOTE, email,
        {"company_name": snap["company"], "quote_number": quote.number, "total": snap["total"], "link": link,
         "organization_id": org},
        related_type="QUICK_QUOTE", related_id=quote.id,
        attachments=(tx.EmailAttachment(filename=f"{quote.number}.pdf", content=quote_pdf(quote)),))
    return {"link": link, "message": message}


def deliveries(quote) -> list:
    from app.models.transactional_message import TransactionalMessage

    return (TransactionalMessage.query.filter_by(related_type="QUICK_QUOTE", related_id=str(quote.id))
            .order_by(TransactionalMessage.id.desc()).all())


def record_acceptance(org, quote_id, *, user, accepted_by, how) -> QuickQuote:
    _actor(user)
    quote = get(org, quote_id)
    who, how = " ".join((accepted_by or "").split()), " ".join((how or "").split())
    if quote.status not in (QQ_DRAFT, QQ_SENT):
        raise ServiceError("This quote has already been answered.")
    if not who or not how:
        raise ServiceError("Say who accepted it and how (phone, email, in person).")
    if quote.status == QQ_DRAFT:
        mark_sent(org, quote.id, user=user)  # what was accepted is the quote as it stood
    quote.status, quote.accepted_by_name, quote.accepted_how, quote.accepted_at = QQ_ACCEPTED, who[:160], how[:300], _now()
    quote.accepted_method, quote.accepted_sha256 = "OFFICE", quote.issued_sha256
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
