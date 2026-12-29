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

from app.services.company_claim import serialised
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


def _fit_rows(rows, pct) -> None:
    """Every line, the subtotal, the HST and the total must fit the stored precision, judged on exact values before anything is saved."""
    sub = Decimal("0")
    for r in rows:
        sub += _money(Decimal(r["quantity"]) * Decimal(r["unit_price"]), f"The line '{r['description'][:40]}'")
    sub = _money(sub, "The quote subtotal")
    tax = _money(sub * Decimal(pct) / Decimal("100"), "The HST")
    _money(sub + tax, "The quote total")


def menu_price(item) -> Decimal:
    """The flat-rate price of a pricebook item: its cost plus its markup, to the cent."""
    return (Decimal(item.unit_cost) * (Decimal("1") + Decimal(item.default_markup_percent or 0) / Decimal("100"))).quantize(Decimal("0.01"))


def menu(org) -> List[dict]:
    """The company's own flat-rate menu: its pricebook, Service items first, each with price, internal cost and margin.
    OFFICE ONLY: it carries cost. The Field never sees a quote screen."""
    from app.models.cost_item import CostItem

    rows = []
    for it in CostItem.query.filter_by(organization_id=org).order_by(CostItem.name).all():
        price = menu_price(it)
        margin = ((price - Decimal(it.unit_cost)) / price) if price else None
        rows.append({"code": it.code, "name": it.name, "service": (it.category or "").strip().lower() == "service",
                     "price": price, "cost": Decimal(it.unit_cost), "margin": margin})
    return sorted(rows, key=lambda r: (not r["service"], r["name"].lower()))


def _menu_fill(org, item, code) -> None:
    from app.models.cost_item import CostItem

    found = CostItem.query.filter_by(organization_id=org, code=code).first() if org else None
    if found is None:
        raise ServiceError(f"'{code[:40]}' is not in this company's pricebook. Pick it again from the menu.")
    if not " ".join((item.get("description") or "").split()):
        item["description"] = found.name
    if not str(item.get("unit_price") or "").strip():
        item["unit_price"] = str(menu_price(found))


def _lines(raw, org=None) -> List[dict]:
    out = []
    for item in raw or []:
        item = dict(item)
        code = (item.get("item") or "").strip()
        if code:
            _menu_fill(org, item, code)
        text = " ".join((item.get("description") or "").split())
        if not text and not str(item.get("unit_price") or "").strip():
            continue  # a blank row on the form
        if not text:
            raise ServiceError("Each line needs a description.")
        from app.services.money_input import parse_decimal

        try:
            q = parse_decimal(item.get("quantity") or "1", "Quantity", maximum=Decimal("100000"))
            p = parse_decimal(item.get("unit_price"), "Price", maximum=Decimal("10000000"), allow_zero=True, currency=True)
        except ServiceError as exc:
            raise ServiceError(f"Line '{text[:40]}': {exc}")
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
    rows = _lines(lines, org)
    try:
        from app.services.money_input import parse_decimal

        pct = company_tax_percent(org) if tax_percent in (None, "") else parse_decimal(
            tax_percent, "HST percent", places=3, maximum=Decimal("30"), allow_zero=True)
    except ServiceError:
        raise ServiceError("HST percent: enter a number between 0 and 30, with a point for decimals.")
    _fit_rows(rows, pct)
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


STALE_REVIEW = ("This quote was changed or answered after you opened this page, so nothing was recorded. "
                "Reload the quote, check it, and do it again on purpose.")


def terms_basis(quote) -> str:
    """What an Office decision form was shown: the quote's exact contents (wording, scope, price, HST, customer, place,
    contact) and its state. A form carries this; Accept, Decline, Mark as sent and Change act only if it still matches."""
    from app.services import service_documents as docs

    content = json.dumps(docs.quote_snapshot(quote, totals(quote)), sort_keys=True)
    return hashlib.sha256(f"terms|{quote.id}|{quote.status}|{content}".encode()).hexdigest()


def _reviewed(org, quote_id, expect_basis) -> QuickQuote:
    """The quote under one durable claim, refused if it is no longer what the form showed. expect_basis None = no form involved
    (a service call, e.g. a test or an import); the Office screens always pass the form's value, and blank is refused."""
    quote = _claim(org, quote_id)                         # every decision re-reads under the write lock, form or no form
    if expect_basis is None:
        return quote
    if not expect_basis or expect_basis != terms_basis(quote):
        db.session.rollback()
        raise ServiceError(STALE_REVIEW)
    return quote


def edit(org, quote_id, *, user, lines, summary=None, details=None, expect_basis=None) -> QuickQuote:
    _actor(user)
    quote = _reviewed(org, quote_id, expect_basis)
    if quote.status not in (QQ_DRAFT, QQ_SENT):
        db.session.rollback()
        raise ServiceError("Only a quote that is not yet accepted or declined can be changed.")
    try:
        rows = _lines(lines, org)
        _fit_rows(rows, quote.tax_percent)
    except ServiceError:
        db.session.rollback()
        raise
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


def mark_sent(org, quote_id, *, user, commit=True, expect_basis=None) -> QuickQuote:
    """Freeze the quote as the customer will see it (page, PDF and acceptance all cover this exact record)."""
    _actor(user)
    quote = _reviewed(org, quote_id, expect_basis)
    if quote.status != QQ_DRAFT:
        db.session.rollback()
        raise ServiceError("Only a draft can be marked as sent.")
    from app.services import service_documents as docs

    snap = json.dumps(docs.quote_snapshot(quote, totals(quote)), sort_keys=True)
    quote.issued_json, quote.issued_sha256 = snap, hashlib.sha256(snap.encode()).hexdigest()
    quote.issued_at = _now()
    quote.status = QQ_SENT
    if commit:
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


def create_link(org, quote_id, *, user, days=LINK_DAYS, commit=True) -> str:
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
    if commit:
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
    """The customer's one answer. The link and the quote are re-read under one durable claim (the same write lock the Office
    actions take), so a parallel Office edit that revoked the link, or a parallel answer, is seen before anything is recorded;
    the status check and the write share one transaction. Nothing is recorded unless the link is still current and the quote
    is still SENT with the terms the customer was shown."""
    first = resolve_link(credential, record_view=False)
    quote = _claim(first.quote.organization_id, first.quote_id)       # takes the lock and re-reads from the database
    try:
        link = resolve_link(credential, record_view=False)             # revoked, expired or replaced while we waited?
        if link.quote_id != quote.id:
            raise ServiceError("This quotation link is not valid.")
        who = " ".join((name or "").split())[:160]
        if quote.status != QQ_SENT:
            raise ServiceError("This quotation has already been answered.")
        if not who:
            raise ServiceError("Type your full name to answer.")
    except ServiceError:
        db.session.rollback()
        raise
    if accepted:
        quote.status, quote.accepted_by_name, quote.accepted_how = QQ_ACCEPTED, who, "Customer link"
        quote.accepted_at, quote.accepted_method, quote.accepted_sha256 = _now(), "LINK", quote.issued_sha256
    else:
        quote.status, quote.decline_reason = QQ_DECLINED, ((reason or "").strip() or f"Declined by {who}")[:300]
    db.session.commit()
    return quote


def resolve_recipient(org, quote) -> dict:
    """The ONE answer to "who would this quote go to?", used by the quote page (to show it) and by Send (to act on it).
    {email, name, source: 'contact' | 'customer' | None, reason}. A selected contact is never silently replaced by the customer:
    with no email of its own it means NO recipient (link only). Inactive, changed-customer and foreign contacts are refused."""
    contact = quote.contact
    if contact is not None:
        if contact.organization_id != org or (quote.client_id is not None and contact.client_id != quote.client_id):
            return {"email": None, "name": None, "source": None, "reason": "The contact on this quote does not belong to this customer. Choose the contact again."}
        if not contact.is_active:
            return {"email": None, "name": contact.name, "source": None, "reason": f"{contact.name} is no longer an active contact. Choose another contact."}
        email = (contact.email or "").strip()
        if email:
            return {"email": email, "name": contact.name, "source": "contact", "reason": ""}
        return {"email": None, "name": contact.name, "source": None,
                "reason": f"{contact.name} has no email address. Add one, or share the link another way."}
    client = quote.client
    email = (client.email or "").strip() if client is not None and client.organization_id == org else ""
    if email:
        return {"email": email, "name": client.name, "source": "customer", "reason": ""}
    return {"email": None, "name": None, "source": None, "reason": "This quote has no contact and the customer has no email address. Share the link another way."}


def delivery_count(quote) -> int:
    return len(deliveries(quote))


def send_basis(org, quote) -> str:
    """What a Send form was shown: the quote's exact contents, its recipient and the live link generation. The form carries this;
    Send acts only if it still matches, so a price edited, a recipient changed or a send already made makes an old form refuse."""
    from app.services import service_documents as docs

    content = json.dumps(docs.quote_snapshot(quote, totals(quote)), sort_keys=True)
    live = (QuickQuoteLink.query.filter_by(quote_id=quote.id, revoked_at=None).order_by(QuickQuoteLink.id.desc()).first())
    who = resolve_recipient(org, quote)
    return hashlib.sha256(f"{quote.id}|{quote.status}|{content}|{live.id if live else 0}|{who['email'] or ''}".encode()).hexdigest()


def _claim(org, quote_id) -> QuickQuote:
    """One durable claim on this quote before anything is made or sent: a no-op write that takes the database write lock
    (SQLite) or the row lock (PostgreSQL), held until the commit that records the new link. A second session or worker waits
    here, then re-reads what the first one saved, so both can never act on the same reviewed form."""
    from sqlalchemy import text

    get(org, quote_id)                                    # company scope first: a foreign quote is not found
    db.session.execute(text("UPDATE quick_quotes SET status = status WHERE id = :i AND organization_id = :o"), {"i": int(quote_id), "o": org})
    db.session.expire_all()
    return get(org, quote_id)


def send_to_customer(org, quote_id, *, user, base_url, expect_email=None, expect_basis=None, link_only=False) -> dict:
    """Make the link and, unless link_only, hand the quote and its PDF to the recipient resolve_recipient names. Delivery goes
    through the company's one email pipeline: with the local/test transport or an allow-list it is only CAPTURED, never sent.
    The page's form states the destination it showed (expect_email) and the basis it was shown (expect_basis). Under one claim
    the basis, recipient, freeze and new link are checked and saved together; only then is anything captured, so two sessions
    posting the same form produce one link and one message. link_only is allowed only when there is no recipient."""
    from app.services import transactional_email as tx
    from app.models.transactional_message import TEMPLATE_QUICK_QUOTE

    _actor(user)
    try:
        quote = _claim(org, quote_id)
        who = resolve_recipient(org, quote)
        email = who["email"]
        if link_only:
            if email:
                raise ServiceError(f"This quote has a recipient ({email}). Use Send, or change the contact first.")
            if expect_email not in (None, ""):
                raise ServiceError("The recipient changed since this page was opened. Reload the quote and check who it goes to.")
        else:
            if not email:
                raise ServiceError(who["reason"] or "The customer's contact has no email address. Add one, or share the link another way.")
            if expect_email is not None and expect_email.strip().lower() != email.lower():
                raise ServiceError(f"The recipient changed since this page was opened (it now goes to {email}). Nothing was sent. Reload the quote and check.")
        if expect_basis is not None and expect_basis != send_basis(org, quote):
            raise ServiceError("This quote was already sent from that page, or it was changed after you opened it, so nothing was sent twice. "
                               "Reload the quote, check it, and send again on purpose if you want to.")
        if quote.status == QQ_DRAFT:
            mark_sent(org, quote.id, user=user, commit=False)
        credential = create_link(org, quote.id, user=user, commit=False)
        number, qid = quote.number, quote.id
        db.session.commit()                               # the claim is now durable: the link exists, any earlier form is stale
    except Exception:
        db.session.rollback()
        raise
    quote = get(org, qid)
    link = f"{base_url.rstrip('/')}/service-quote/{credential}"
    if link_only:
        return {"link": link, "message": None}
    snap = snapshot(quote)
    message = tx.send_transactional_message(
        TEMPLATE_QUICK_QUOTE, email,
        {"company_name": snap["company"], "quote_number": number, "total": snap["total"], "link": link,
         "organization_id": org},
        related_type="QUICK_QUOTE", related_id=qid,
        attachments=(tx.EmailAttachment(filename=f"{number}.pdf", content=quote_pdf(quote)),))
    return {"link": link, "message": message}


def deliveries(quote) -> list:
    from app.models.transactional_message import TransactionalMessage

    return (TransactionalMessage.query.filter_by(related_type="QUICK_QUOTE", related_id=str(quote.id))
            .order_by(TransactionalMessage.id.desc()).all())


def record_acceptance(org, quote_id, *, user, accepted_by, how, expect_basis=None) -> QuickQuote:
    """Office phone/in-person acceptance. A draft is frozen and accepted in ONE transaction under one claim: nothing is
    committed between the freeze and the acceptance, so no other session can see or answer the half-way state."""
    _actor(user)
    quote = _reviewed(org, quote_id, expect_basis)
    who, how = " ".join((accepted_by or "").split()), " ".join((how or "").split())
    try:
        if quote.status not in (QQ_DRAFT, QQ_SENT):
            raise ServiceError("This quote has already been answered.")
        if not who or not how:
            raise ServiceError("Say who accepted it and how (phone, email, in person).")
        if quote.status == QQ_DRAFT:
            mark_sent(org, quote.id, user=user, commit=False)  # what was accepted is the quote as it stood
    except ServiceError:
        db.session.rollback()
        raise
    quote.status, quote.accepted_by_name, quote.accepted_how, quote.accepted_at = QQ_ACCEPTED, who[:160], how[:300], _now()
    quote.accepted_method, quote.accepted_sha256 = "OFFICE", quote.issued_sha256
    db.session.commit()
    return quote


def record_decline(org, quote_id, *, user, reason, expect_basis=None) -> QuickQuote:
    _actor(user)
    quote = _reviewed(org, quote_id, expect_basis)
    if quote.status not in (QQ_DRAFT, QQ_SENT) or not (reason or "").strip():
        db.session.rollback()
        raise ServiceError("This quote has already been answered." if quote.status not in (QQ_DRAFT, QQ_SENT)
                           else "Say why it was declined.")
    quote.status, quote.decline_reason = QQ_DECLINED, reason.strip()[:300]
    db.session.commit()
    return quote


def quote_again(org, quote_id, *, user, submission_token=None) -> QuickQuote:
    """A declined quote becomes a new draft with the same customer, place, contact, lines, HST and notes, so the office
    does not retype it. The declined quote and its history stay as they were. Safe to repeat with the same token."""
    _actor(user)
    old = get(org, quote_id)
    if old.status != QQ_DECLINED:
        raise ServiceError("Only a declined quote can be quoted again.")
    token = (submission_token or "").strip()[:64] or f"again-{old.id}"
    new = create(org, user=user, client_id=old.client_id, location_id=old.location_id, contact_id=old.contact_id,
                 summary=old.summary, details=old.details, tax_percent=old.tax_percent, submission_token=token,
                 lines=[{"description": l.description, "quantity": l.quantity, "unit_price": l.unit_price}
                        for l in sorted(old.lines, key=lambda x: x.position)])
    return new


def recovery_issues(org, quote) -> list:
    """What stops an ACCEPTED quote becoming a call because a saved reference was removed or changed since it was quoted.
    Each: {kind: 'site'|'contact', id, label, why}. Nothing here changes the accepted terms."""
    out = []
    loc = quote.location
    if loc is not None and loc.organization_id == org:
        if not loc.is_active:
            out.append({"kind": "site", "id": loc.id, "label": loc.label, "why": f"The address {loc.label} was removed after this was quoted."})
        elif not loc.is_service:
            out.append({"kind": "site", "id": loc.id, "label": loc.label, "why": f"{loc.label} is now a billing address only."})
    contact = quote.contact
    if contact is not None and contact.organization_id == org and not contact.is_active:
        out.append({"kind": "contact", "id": contact.id, "label": contact.name, "why": f"{contact.name} was removed as a contact after this was quoted."})
    return out


def restore_reference(org, quote_id, kind, *, user) -> str:
    """Bring back the removed site or contact this accepted quote names (never a different one). Returns its label."""
    from app.services import company_admin as CA
    _actor(user)
    quote = get(org, quote_id)
    if quote.status != QQ_ACCEPTED:
        raise ServiceError("Only an accepted quote waiting to become a call can have its address or contact brought back.")
    wanted = [i for i in recovery_issues(org, quote) if i["kind"] == kind]
    if not wanted:
        raise ServiceError("Nothing needs bringing back for this quote.")
    issue = wanted[0]
    try:
        if kind == "contact":
            CA.reactivate_contact(org, issue["id"])
        else:
            loc = CA.reactivate_location(org, issue["id"])
            if not loc.is_service:
                CA.set_location_use(org, loc.id, "both" if loc.is_billing else "service")
    except CA.CompanyAdminError:
        db.session.rollback()
        raise ServiceError("That could not be brought back.") from None
    db.session.commit()
    return issue["label"]


@serialised
def convert_to_call(org, quote_id, *, user, assign_to=None, start=None, without_contact=False,
                    confirm_conflict=False) -> ServiceWorkOrder:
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
    issues = recovery_issues(org, quote)
    contact_id, dropped = quote.contact_id, None
    if any(i["kind"] == "site" for i in issues):
        raise ServiceError(next(i for i in issues if i["kind"] == "site")["why"] +
                           " Nothing was made. Bring the address back on this page, then make the call.")
    if any(i["kind"] == "contact" for i in issues):
        if not without_contact:
            raise ServiceError(next(i for i in issues if i["kind"] == "contact")["why"] +
                               " Nothing was made. Bring the contact back, or choose to make the call without a contact.")
        contact_id, dropped = None, next(i for i in issues if i["kind"] == "contact")["label"]
    try:
        order = sw.create(org, user=user, client_id=quote.client_id, location_id=quote.location_id,
                          contact_id=contact_id, summary=quote.summary,
                          details=(quote.details + ("\n\n" if quote.details else "") +
                                   f"From quote {quote.number}, accepted by {quote.accepted_by_name} ({quote.accepted_how})."),
                          assign_to=assign_to, start=start, confirm_conflict=confirm_conflict,
                          submission_token=f"quote-{quote.id}")
        if order.pricing_mode is None:  # also finishes a conversion that stopped half way
            sw.set_pricing(org, order.id, user=user, mode=PRICING_FLAT, flat_rate=t["subtotal"])
    except ServiceError:
        db.session.rollback()
        raise
    replayed = bool(getattr(order, "replayed", False))
    # Making the call commits, which lets go of the company claim. Take it again before the quote is marked and the history
    # line is written, so a simultaneous press sees what this one saved instead of writing it a second time.
    from app.services.company_claim import claim_company

    claim_company(org)
    quote = get(org, quote_id)
    if quote.status == QQ_CONVERTED and quote.work_order_id == order.id:
        order = db.session.get(ServiceWorkOrder, order.id)
        order.replayed = True
        db.session.rollback()
        return order
    order = db.session.get(ServiceWorkOrder, order.id)
    order.replayed = replayed
    quote.status, quote.work_order_id = QQ_CONVERTED, order.id
    # Log where the call came from once, even when this run only finished a conversion that stopped half way (the call was
    # already made, so ``replayed`` is set, but its history never got the line).
    from app.models.service_work_order import ServiceWorkOrderEvent

    if (not getattr(order, "replayed", False)
            or ServiceWorkOrderEvent.query.filter_by(work_order_id=order.id, action="from quote").count() == 0):
        sw._event(org, order, "from quote", user, note=quote.number + (f"; {dropped} was removed as a contact, so the call has no contact" if dropped else ""))
    db.session.commit()
    return order


def quote_for_call(org, order_id) -> Optional[QuickQuote]:
    return QuickQuote.query.filter_by(organization_id=org, work_order_id=int(order_id)).first()
