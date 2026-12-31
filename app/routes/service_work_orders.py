"""Service calls (V2-056 quick job, V2-058 work orders, V2-059 urgent dispatch).

/service                       every call, urgent first; filter by status
/service/new                   log a call; add who and when to dispatch it in the same step
/service/<id>                  one call: assign or reschedule, move it forward, set pricing, cancel with a reason
Office members only (the Field wall keeps field-only members out of this blueprint)."""
from __future__ import annotations

import secrets
from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app import db
from app.models import Client
from app.models.company_admin import ClientContact, ClientLocation
from app.models.service_work_order import SWO_STATUS_LABELS, URGENCIES
from app.models.user import User, UserMembership
from app.services import service_work_orders as sw
from app.services.organizations import get_current_organization_id

service_bp = Blueprint("service_work_orders", __name__, url_prefix="/service")


def _org():
    return get_current_organization_id()


def _order_or_404(order_id):
    try:
        return sw.get(_org(), order_id)
    except sw.ServiceError:
        abort(404)


def _people(org):
    return (User.query.join(UserMembership, UserMembership.user_id == User.id)
            .filter(UserMembership.organization_id == org, UserMembership.is_active.is_(True), User.is_active.is_(True))
            .order_by(User.display_name).all())


def _when(raw):
    """The time typed in the office is the company's clock; it is stored as UTC like every other time."""
    from app.services.local_time import local_input_to_utc
    value = local_input_to_utc(raw)
    if value is not None and not isinstance(value, datetime):
        raise sw.ServiceError("Enter the time as year-month-day and hour:minute.")
    return value


@service_bp.route("")
def index():
    status = request.args.get("status") or None
    orders = sw.list_orders(_org(), status=status if status in SWO_STATUS_LABELS else None)
    orders.sort(key=lambda o: (o.urgency != "URGENT", -o.id))
    return render_template("service_work_orders/index.html", orders=orders, labels=SWO_STATUS_LABELS, status=status)


@service_bp.route("/new", methods=["GET", "POST"])
def new():
    org = _org()
    form = request.form
    if request.method == "POST":
        try:
            start = _when(form.get("start"))
            order = sw.create(org, user=current_user, client_id=form.get("client_id"), location_id=form.get("location_id"),
                              contact_id=form.get("contact_id"), summary=form.get("summary", ""),
                              details=form.get("details", ""), urgency=form.get("urgency") or "NORMAL",
                              assign_to=form.get("assign_to") or None, start=start,
                              confirm_conflict=form.get("confirm_conflict") == "1",
                              submission_token=form.get("submission_token"))
        except sw.ServiceError as exc:
            flash(str(exc), "error")
        else:
            if getattr(order, "replayed", False):
                flash(f"Call {order.number} was already logged from this form. Nothing was added twice. "
                      "To log another call, open a new one.", "success")
            else:
                flash(f"Call {order.number} logged." + (" Dispatched." if order.status == "SCHEDULED" else ""), "success")
            return redirect(url_for("service_work_orders.detail", order_id=order.id))
    clients = Client.query.filter_by(organization_id=org).order_by(Client.name).all()
    return render_template("service_work_orders/new.html", clients=clients, people=_people(org), urgencies=URGENCIES,
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True, is_service=True).order_by(ClientLocation.label).all(),
                           contacts=ClientContact.query.filter_by(organization_id=org, is_active=True).order_by(ClientContact.name).all(),
                           form=form, submission_token=(form.get("submission_token") or secrets.token_urlsafe(18)))


@service_bp.route("/<int:order_id>")
def detail(order_id):
    return _render_detail(order_id, {})


def _render_detail(order_id, form):
    """Rebuild the full scoped detail on a rejected assignment, keeping the draft."""
    order = _order_or_404(order_id)
    org = _org()
    from app.services.service_work_orders import TRANSITIONS
    from app.services import service_job as sj, service_deficiencies as sd
    invoice = sj.live_invoice(org, order.id)
    from app.services import service_receipt_profit as rp
    receipts_on = rp.available()                      # only on a database that has the isolated purchasing and part-source revisions
    return render_template("service_work_orders/detail.html", order=order, receipts_on=receipts_on,
                           po_choices=rp.po_choices(org, order.id) if receipts_on else [], part_sources=rp.part_sources(org, order.id), events=sw.history(org, order),
                           people=_people(org), next_steps=TRANSITIONS.get(order.status, ()), labels=SWO_STATUS_LABELS,
                           form=form, entries=[e for e in sj.entries(org, order.id)],
                           preview=sj.invoice_preview(org, order), invoice=invoice,
                           creation_basis=sj.invoice_creation_basis(org, order.id) if not invoice else None,
                           payments=sj.payments(org, invoice.id) if invoice else [],
                           money=sj.profit(org, order.id) if invoice else None,
                           receipt_rows=rp.deliveries(org, order.id) if receipts_on else [], tax_default=sj.company_tax_percent(org),
                           changes=sj.changes_for(org, order.id), closeout=sj.closeout_check(org, order.id),
                           deficiencies=sd.deficiencies(org, order.id), billing_basis=sj.billing_basis(org, order.id), closeout_basis=sj.closeout_basis(org, order.id), cycle=sw.cycle(org, order.id), pricing_version=sw.pricing_version(org, order.id),
                           deliveries=sj.invoice_deliveries(invoice) if invoice else [],
                           invoice_email_label=_invoice_email_label, history_action=_history_action, history_note=_history_note,
                           invoice_ref={"id": invoice.id, "basis": sj.invoice_basis(org, invoice),
                                        "send_basis": sj.send_basis(org, invoice)} if invoice else None)


def _act(order_id, fn, ok):
    order = _order_or_404(order_id)
    try:
        fn(order)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(ok, "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


@service_bp.route("/<int:order_id>/assign", methods=["POST"])
def assign(order_id):
    order = _order_or_404(order_id)
    org = _org()
    try:
        sw.assign(org, order.id, user=current_user, assign_to=request.form.get("assign_to"),
                  start=_when(request.form.get("start")), confirm_conflict=request.form.get("confirm_conflict") == "1",
                  seen_assignee=request.form.get("seen_assignee"), seen_cycle=request.form.get("seen_cycle"))
    except sw.ServiceError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        # Show the page again with what was typed (who, when) so a double-booking can be confirmed in one click.
        return _render_detail(order_id, request.form)
    flash("Dispatched.", "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


def _require_fresh(*names):
    """An Office action on a call comes from the page that was served, and says which state of the call that page showed."""
    if any(not (request.form.get(n) or "").strip() for n in names):
        raise sw.ServiceError("Open the call again and use its page, so what you press is tied to what you are looking at. Nothing was recorded.")


@service_bp.route("/<int:order_id>/move", methods=["POST"])
def move(order_id):
    return _act(order_id, lambda o: (_require_fresh("seen_status", "seen_cycle"), sw.advance(_org(), o.id, request.form.get("to", ""), user=current_user,
                                               note=request.form.get("note", ""), seen_status=request.form.get("seen_status"),
                                               seen_cycle=request.form.get("seen_cycle")))[1], "Updated.")


@service_bp.route("/<int:order_id>/send-back", methods=["POST"])
def send_back(order_id):
    def go(o):
        if getattr(sw.send_back(_org(), o.id, user=current_user, reason=request.form.get("reason", ""), seen_cycle=request.form.get("seen_cycle")), "replayed", False):
            return
    return _act(order_id, go, "Sent back to the technician.")


@service_bp.route("/<int:order_id>/pricing", methods=["POST"])
def pricing(order_id):
    return _act(order_id, lambda o: (_require_fresh("seen_status"), sw.set_pricing(_org(), o.id, user=current_user, mode=request.form.get("mode", ""),
                                                   flat_rate=request.form.get("flat_rate"),
                                                   seen_pricing=request.form.get("seen_pricing", ""),
                                                   seen_status=request.form.get("seen_status")))[1], "Pricing saved.")


@service_bp.route("/<int:order_id>/cancel", methods=["POST"])
def cancel(order_id):
    return _act(order_id, lambda o: (_require_fresh("seen_status", "seen_cycle"),
                                     sw.cancel(_org(), o.id, user=current_user, reason=request.form.get("reason", ""),
                                               seen_status=request.form.get("seen_status"), seen_cycle=request.form.get("seen_cycle"))),
                "Call cancelled.")


# ---- the job ledger: review field entries, customer approval, invoice, payment, profit (no Project involved) -------
def _job(order_id, fn, ok):
    from app.services import service_job as sj
    order = _order_or_404(order_id)
    try:
        fn(sj, order)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash(ok, "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


def _approve_with_source(org, order, entry_id, f):
    """Where the isolated part-source revision is applied, approving a part also says where it came from, in one transaction.
    Every field is read once and strictly; anything malformed, repeated or blank where a value is needed refuses the whole press."""
    import re
    from app.services import service_purchasing as sp
    from app.services import service_receipt_profit as rp

    for name in ("part_source", "purchase_order_ref", "unit_cost", "unit_price", "decision"):
        if len(f.getlist(name)) > 1:
            raise sw.ServiceError(f"Send the {name.replace('_', ' ')} once. Nothing was recorded.")
    if f.getlist("part_source") not in (["STOCK"], ["PURCHASE_ORDER"]):
        raise sw.ServiceError("Say where this part came from: from stock, or bought on a purchase order. Nothing was recorded.")
    source = f.get("part_source")
    po = line = None
    if source == "PURCHASE_ORDER":
        match = re.fullmatch(r"([0-9]{1,12}):([0-9]{1,6})", (f.get("purchase_order_ref") or "").strip())
        if match is None:
            raise sw.ServiceError("Choose the purchase order and line this part was bought on. Nothing was recorded.")
        po, line = match.group(1), match.group(2)
    elif f.get("purchase_order_ref"):
        raise sw.ServiceError("A part from stock has no purchase order. Nothing was recorded.")
    try:
        rp.approve_part(org, order.id, entry_id, user=current_user, unit_price=f.get("unit_price"), source=source,
                        purchase_order_id=po, purchase_order_line=line, unit_cost=f.get("unit_cost"))
    except sp.ServicePurchasingError as exc:
        raise sw.ServiceError(str(exc))


@service_bp.route("/<int:order_id>/deliveries/<int:confirmation_id>/post", methods=["POST"])
def post_delivery(order_id, confirmation_id):
    """The office posts what one confirmed delivery cost to this call (once; a second press changes nothing)."""
    from app.services import service_purchasing as sp
    from app.services import service_receipt_profit as rp

    org = _org()
    order = _order_or_404(order_id)
    if not rp.available():
        abort(404)
    try:
        _, made = sp.post_received_cost(sp.one_target(organization_id=org, service_work_order_id=order.id), user=current_user,
                                        confirmation_id=confirmation_id)
    except (sp.ServicePurchasingError, ValueError, sw.ServiceError) as exc:
        flash(str(exc), "error")
    else:
        flash("Cost posted." if made else "That delivery was already posted. Nothing was added twice.", "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


@service_bp.route("/<int:order_id>/entries/<int:entry_id>/review", methods=["POST"])
def review_entry(order_id, entry_id):
    approve = request.form.get("decision") == "approve"
    from app.services import service_receipt_profit as rp
    from app.models.service_job import ServiceJobEntry
    row = ServiceJobEntry.query.filter_by(id=entry_id, work_order_id=order_id, organization_id=_org()).first()
    if approve and row is not None and row.kind == "PART" and rp.available():
        _order_or_404(order_id)
        return _job(order_id, lambda sj, o: _approve_with_source(_org(), o, entry_id, request.form), "Approved.")
    return _job(order_id, lambda sj, o: sj.review_entry(_org(), o.id, entry_id, user=current_user, approve=approve,
                unit_cost=request.form.get("unit_cost"), unit_price=request.form.get("unit_price"),
                note=request.form.get("note", "")), "Approved." if approve else "Rejected.")


@service_bp.route("/<int:order_id>/customer-approval", methods=["POST"])
def customer_approval(order_id):
    return _job(order_id, lambda sj, o: sj.confirm_with_customer(_org(), o.id, user=current_user,
                approved_by_name=request.form.get("approved_by"), seen_cycle=request.form.get("seen_cycle"),
                seen_pricing=request.form.get("seen_pricing")), "Customer approval recorded.")


@service_bp.route("/<int:order_id>/invoice", methods=["POST"])
def invoice(order_id):
    f = request.form
    return _job(order_id, lambda sj, o: sj.create_invoice(_org(), o.id, user=current_user, bill_rate=f.get("bill_rate"),
                tax_percent=f.get("tax_percent"), billed_to_name=f.get("billed_to_name"),
                billed_to_email=f.get("billed_to_email"), expect_basis=(f.get("billing_basis") or "-"), expect_creation_basis=f.get("basis", "0")), "Invoice created.")


def _invoice_ref(*, basis=True):
    """The invoice (and, for most actions, its state) the served form was built for. A form without them is refused: the
    action then has nothing to be checked against."""
    f = request.form
    ref = {"expect_invoice_id": (f.get("invoice_id") or "").strip() or "0"}
    if basis:
        ref["expect_basis"] = (f.get("basis") or "").strip() or "-"
    return ref


@service_bp.route("/<int:order_id>/invoice/void", methods=["POST"])
def void_invoice(order_id):
    return _job(order_id, lambda sj, o: sj.void_invoice(_org(), o.id, user=current_user, reason=request.form.get("reason"),
                **_invoice_ref()), "Invoice voided.")


@service_bp.route("/<int:order_id>/payments", methods=["POST"])
def payment(order_id):
    from datetime import date
    f = request.form
    try:
        received = date.fromisoformat(f.get("received_on") or "") if f.get("received_on") else None
    except ValueError:
        flash("Enter the date received as year-month-day.", "error")
        return redirect(url_for("service_work_orders.detail", order_id=order_id))
    def _record(sj, o):
        pay = sj.record_payment(_org(), o.id, user=current_user, amount=f.get("amount"), method=f.get("method"),
                                received_on=received, note=f.get("note", ""), submission_token=f.get("submission_token"),
                                confirm_duplicate=f.get("confirm_duplicate") == "1", **_invoice_ref())
        if getattr(pay, "replayed", False) and pay.status == sj.PAY_REVERSED:
            # A repeated press of a payment that was entered and then reversed: nothing was posted, so never say it was.
            raise sw.ServiceError("That payment was already entered and has since been reversed. Nothing new was recorded. "
                                  "To record it again, reload the page and enter it as a new payment.")

    return _job(order_id, _record, "Payment recorded.")


@service_bp.route("/<int:order_id>/payments/<int:payment_id>/reverse", methods=["POST"])
def reverse_payment(order_id, payment_id):
    return _job(order_id, lambda sj, o: sj.reverse_payment(_org(), o.id, payment_id, user=current_user,
                reason=request.form.get("reason"), **_invoice_ref(basis=False)), "Payment reversed.")


@service_bp.route("/<int:order_id>/photos/<int:entry_id>")
def photo(order_id, entry_id):
    from flask import Response
    from app.services import service_job as sj
    _order_or_404(order_id)
    try:
        row = sj.entry_or_error(_org(), order_id, entry_id)
    except sw.ServiceError:
        abort(404)
    if row.kind != "PHOTO" or not row.photo_data:
        abort(404)
    return Response(row.photo_data, mimetype=row.photo_mime, headers={"X-Content-Type-Options": "nosniff",
                                                                     "Cache-Control": "private, no-store"})


# ---- V2-027 quick quotes: a short priced quote that becomes exactly one service call -------------------------------
def _quote_lines(form):
    d, q, p = form.getlist("line_description"), form.getlist("line_quantity"), form.getlist("line_price")
    m = form.getlist("line_item")
    return [{"description": d[i], "quantity": q[i] if i < len(q) else "1", "unit_price": p[i] if i < len(p) else "",
             "item": m[i] if i < len(m) else ""}
            for i in range(len(d))]


def _quote_or_404(quote_id):
    from app.services import quick_quotes as qq
    try:
        return qq.get(_org(), quote_id)
    except sw.ServiceError:
        abort(404)


@service_bp.route("/quotes")
def quotes():
    from app.services import quick_quotes as qq
    rows = qq.list_quotes(_org())
    return render_template("service_work_orders/quotes.html", quotes=rows, totals=qq.totals)


@service_bp.route("/quotes/new", methods=["GET", "POST"])
def quote_new():
    from app.services import quick_quotes as qq
    org, form = _org(), request.form
    if request.method == "POST":
        try:
            quote = qq.create(org, user=current_user, client_id=form.get("client_id"), location_id=form.get("location_id"),
                              contact_id=form.get("contact_id"), summary=form.get("summary", ""),
                              details=form.get("details", ""), lines=_quote_lines(form), tax_percent=form.get("tax_percent"),
                              submission_token=form.get("submission_token"))
        except sw.ServiceError as exc:
            flash(str(exc), "error")
        else:
            flash(("Quote %s was already saved from this form. Nothing was added twice." if getattr(quote, "replayed", False)
                   else "Quote %s saved.") % quote.number, "success")
            return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
    return _new_quote_form(org, form)


def _new_quote_form(org, form):
    from app.services import quick_quotes as qq, service_job as sj

    return render_template("service_work_orders/quote_new.html",
                           clients=Client.query.filter_by(organization_id=org).order_by(Client.name).all(),
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True, is_service=True).order_by(ClientLocation.label).all(),
                           contacts=ClientContact.query.filter_by(organization_id=org, is_active=True).order_by(ClientContact.name).all(),
                           form=form, tax_default=sj.company_tax_percent(org), menu=qq.menu(org),
                           submission_token=(form.get("submission_token") or secrets.token_urlsafe(18)),
                           rows=max(4, len(form.getlist("line_description"))))


@service_bp.route("/quotes/<int:quote_id>")
def quote_detail(quote_id):
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    return render_template("service_work_orders/quote_detail.html", quote=quote, totals=qq.totals(quote),
                           people=_people(_org()), deliveries=qq.deliveries(quote),
                           recipient=qq.resolve_recipient(_org(), quote), delivery_count=qq.delivery_count(quote),
                           send_basis=qq.send_basis(_org(), quote), terms_basis=qq.terms_basis(quote),
                           recovery=qq.recovery_issues(_org(), quote) if quote.status == 'ACCEPTED' else [])


def _basis():
    """The review state the Office form was shown. A form without it (an old page, a hand-made post) is refused, never guessed."""
    return (request.form.get("basis") or "").strip()


def _quote_act(quote_id, fn, ok):
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    try:
        result = fn(qq, quote)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
    flash(ok(result) if callable(ok) else ok, "success")
    if getattr(result, "number", "").startswith("SC-"):
        return redirect(url_for("service_work_orders.detail", order_id=result.id))
    return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))


@service_bp.route("/quotes/<int:quote_id>/edit", methods=["GET", "POST"])
def quote_edit(quote_id):
    """Change the summary, notes and price lines of a quote that has not been answered. A sent quote becomes a draft again
    and its old customer link stops working (the service rule); customer, address and HST stay as quoted."""
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    form = request.form
    if request.method == "POST":
        try:
            qq.edit(_org(), quote.id, user=current_user, lines=_quote_lines(form), summary=form.get("summary"),
                    details=form.get("details", ""), expect_basis=_basis())
        except sw.ServiceError as exc:
            flash(str(exc), "error")
        else:
            flash("Quote changed. If it was already sent, send it again: the old customer link no longer works.", "success")
            return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
        lines = [{"description": d, "quantity": q, "unit_price": p} for d, q, p in
                 zip(form.getlist("line_description"), form.getlist("line_quantity"), form.getlist("line_price"))]
        summary, details = form.get("summary", ""), form.get("details", "")
    else:
        lines = [{"description": l.description, "quantity": l.quantity, "unit_price": l.unit_price}
                 for l in sorted(quote.lines, key=lambda x: x.position)]
        summary, details = quote.summary, quote.details
    return render_template("service_work_orders/quote_edit.html", quote=quote, lines=lines, summary=summary, details=details,
                           rows=max(4, len(lines) + 1), menu=qq.menu(_org()),
                           basis=(_basis() if request.method == "POST" else qq.terms_basis(quote)))


@service_bp.route("/quotes/<int:quote_id>/sent", methods=["POST"])
def quote_sent(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.mark_sent(_org(), q.id, user=current_user, expect_basis=_basis()), "Marked as sent.")


@service_bp.route("/quotes/<int:quote_id>/accept", methods=["POST"])
def quote_accept(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.record_acceptance(_org(), q.id, user=current_user,
                      accepted_by=request.form.get("accepted_by"), how=request.form.get("how"),
                      expect_basis=_basis()), "Acceptance recorded.")


@service_bp.route("/quotes/<int:quote_id>/decline", methods=["POST"])
def quote_decline(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.record_decline(_org(), q.id, user=current_user,
                      reason=request.form.get("reason"), expect_basis=_basis()), "Decline recorded.")


@service_bp.route("/quotes/<int:quote_id>/again", methods=["POST"])
def quote_again(quote_id):
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    try:
        new = qq.quote_again(_org(), quote.id, user=current_user)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
    flash(f"Quote {new.number} made from {quote.number}. Change what is different, then send it.", "success")
    return redirect(url_for("service_work_orders.quote_detail", quote_id=new.id))


@service_bp.route("/quotes/<int:quote_id>/convert", methods=["POST"])
def quote_convert(quote_id):
    def go(qq, q):
        return qq.convert_to_call(_org(), q.id, user=current_user, assign_to=request.form.get("assign_to") or None,
                                  start=_when(request.form.get("start")),
                                  without_contact=request.form.get("without_contact") == "yes",
                                  confirm_conflict=request.form.get("confirm_conflict") == "1")
    return _quote_act(quote_id, go, lambda o: (f"This quote already became call {o.number}. Nothing was made twice."
                                               if getattr(o, "replayed", False) else f"Call {o.number} made from the quote."))


@service_bp.route("/quotes/<int:quote_id>/restore", methods=["POST"])
def quote_restore(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.restore_reference(_org(), q.id, request.form.get("kind", ""), user=current_user),
                      lambda label: f"{label} is back. Now make the call.")


@service_bp.route("/<int:order_id>/changes", methods=["POST"])
def change_new(order_id):
    f = request.form
    try:
        for once in ("description", "amount"):
            _exactly_one(f, once)
    except sw.ServiceError as exc:
        _order_or_404(order_id)
        flash(str(exc), "error")
        return redirect(url_for("service_work_orders.detail", order_id=order_id))
    return _job(order_id, lambda sj, o: sj.propose_change(_org(), o.id, user=current_user, description=f.get("description"),
                amount=f.get("amount"), submission_token=f.get("submission_token")), "Change recorded.")


def _exactly_one(f, field, allowed=None):
    """The one value a form field must carry. A missing, blank, repeated or unknown value is refused (nothing is recorded): a form
    that says "approve" and "decline" together, or neither, is not an answer."""
    got = f.getlist(field)
    if len(got) != 1 or (allowed is not None and got[0] not in allowed):
        raise sw.ServiceError("Choose Approved or Declined once. Nothing was recorded." if field == "decision"
                              else f"Send the {field.replace('_', ' ')} once. Nothing was recorded.")
    return got[0]


@service_bp.route("/<int:order_id>/changes/<int:change_id>/decide", methods=["POST"])
def change_decide(order_id, change_id):
    f = request.form
    try:
        approve = _exactly_one(f, "decision", ("approve", "decline")) == "approve"
        for once in ("decided_by", "note"):
            if len(f.getlist(once)) > 1:
                _exactly_one(f, once)
    except sw.ServiceError as exc:
        _order_or_404(order_id)
        flash(str(exc), "error")
        return redirect(url_for("service_work_orders.detail", order_id=order_id))
    return _job(order_id, lambda sj, o: sj.decide_change(_org(), o.id, change_id, user=current_user, approve=approve,
                decided_by=f.get("decided_by"), note=f.get("note", "")), "Change approved." if approve else "Change declined.")


@service_bp.route("/<int:order_id>/closeout", methods=["POST"])
def closeout(order_id):
    return _job(order_id, lambda sj, o: sj.close_out(_org(), o.id, user=current_user,
                accept_balance_owing=request.form.get("accept_owing") == "1",
                expect_basis=(request.form.get("closeout_basis") or "-")), "Call closed out.")


@service_bp.route("/quotes/<int:quote_id>/send", methods=["POST"])
def quote_send(quote_id):
    from flask import current_app
    from app.services import quick_quotes as qq
    from app.services.transactional_email import link_base_url

    quote = _quote_or_404(quote_id)
    link_only = request.form.get("mode") == "link"
    if "recipient" not in request.form or "basis" not in request.form:
        flash("Reload the quote and use its Send button, so the destination you see is the one used. Nothing was sent.", "error")
        return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
    try:
        sent = qq.send_to_customer(_org(), quote.id, user=current_user, base_url=link_base_url() or request.url_root,
                                   expect_email=request.form.get("recipient", ""), expect_basis=request.form.get("basis"),
                                   link_only=link_only)
    except (sw.ServiceError, ValueError) as exc:
        flash(str(exc) if isinstance(exc, sw.ServiceError) else "Reload the quote and try again. Nothing was sent.", "error")
    else:
        if sent["message"] is None:
            flash("Link made, nothing emailed. Share it yourself. Link: " + sent["link"], "success")
            return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
        status = sent["message"].status
        flash(("Handed to the customer's email." if status in ("ACCEPTED", "SENT") else
               "Captured, not sent: this site is not set to deliver email. The customer link is below.")
              + " Link: " + sent["link"], "success")
    return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))


@service_bp.route("/quotes/<int:quote_id>/quotation.pdf")
def quote_pdf(quote_id):
    from flask import Response
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    try:
        data = qq.quote_pdf(quote)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
        return redirect(url_for("service_work_orders.quote_detail", quote_id=quote.id))
    return Response(data, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{quote.number}.pdf"',
                                                                "Cache-Control": "no-store"})


@service_bp.route("/<int:order_id>/invoice.pdf")
def invoice_pdf(order_id):
    from flask import Response
    from app.services import service_job as sj
    order = _order_or_404(order_id)
    try:
        data = sj.invoice_pdf(_org(), order.id)
    except sw.ServiceError:
        abort(404)
    return Response(data, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="invoice-{order.number}.pdf"',
                                                                "Cache-Control": "no-store"})


# Keep the recorded transport outcome unchanged. Acceptance is not proof of delivery.
_INVOICE_EMAIL = {
    "ACCEPTED": ("Accepted by email provider", "The email provider accepted the invoice email.", "success"),
    "LOCAL_CAPTURED": ("Captured, not sent", "Captured, not sent. This is a test email.", "success"),
    "SKIPPED_ALLOWLIST": ("Recipient blocked", "Invoice not sent. Check the recipient with your administrator.", "error"),
    "FAILED_CONFIG": ("Email setup incomplete", "Invoice not sent. Check email settings with your administrator.", "error"),
    "SENDING": ("Sending", "The invoice email is being sent. Refresh to check its status.", "info"),
}
_UNCONFIRMED = ("Delivery unconfirmed", "Invoice delivery is uncertain. Check with the customer before sending again.", "error")


def _invoice_email_label(status):
    return _INVOICE_EMAIL.get(status, _UNCONFIRMED)[0]


def _history_action(action):
    for prefix, title in (("invoice delivery ", "Invoice email"), ("payment reminder ", "Payment reminder")):
        if action and action.startswith(prefix):
            return title + " — " + _invoice_email_label(action[len(prefix):].upper().replace(" ", "_"))
    return action


@service_bp.route("/<int:order_id>/invoice/send", methods=["POST"])
def invoice_send(order_id):
    from app.services import service_job as sj
    order = _order_or_404(order_id)
    try:
        message = sj.send_invoice(_org(), order.id, user=current_user, **_invoice_ref())
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        _, notice, category = _INVOICE_EMAIL.get(message.status, _UNCONFIRMED)
        flash(notice, category)
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


# ---- V2-083 service-call receivables and V2-033 starter pricebooks (office screens; the Field has no route here) ----
@service_bp.route("/receivables")
def receivables():
    from app.services import service_receivables as sr
    return render_template("service_work_orders/receivables.html", aging=sr.aging(_org()),
                           buckets=sr.AGING_BUCKETS, auto_days=sr.automatic_days(),
                           reminder_label=_invoice_email_label)


@service_bp.route("/receivables/<int:invoice_id>/remind", methods=["POST"])
def receivable_remind(invoice_id):
    from app.services import service_receivables as sr
    try:
        message = sr.remind(_org(), invoice_id, user=current_user)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        from app.models.transactional_message import STATUS_ACCEPTED, STATUS_FAILED_CONFIG, STATUS_LOCAL_CAPTURED, STATUS_SKIPPED_ALLOWLIST
        if message.status == STATUS_ACCEPTED:
            flash("The email provider accepted the reminder.", "success")
        elif message.status == STATUS_LOCAL_CAPTURED:
            flash("Reminder captured locally. No email was sent.", "success")
        elif message.status == STATUS_SKIPPED_ALLOWLIST:
            flash("Reminder not sent. Check the recipient with your administrator.", "error")
        elif message.status == STATUS_FAILED_CONFIG:
            flash("Reminder not sent. Check email settings with your administrator.", "error")
        else:
            flash("Reminder delivery is uncertain. Check with the customer before sending again.", "error")
    return redirect(url_for("service_work_orders.receivables"))


@service_bp.route("/pricebook/starter", methods=["POST"])
def pricebook_starter():
    from app.services import trade_pricebooks as tpb
    from app.services import trade_profiles as tp
    org = _org()
    done = tpb.install_for_company(org)
    added = sum(v["added"] for v in done.values())
    names = {p.key: p.name for p in tp.enabled_profiles(org)}
    without = [n for k, n in names.items() if k not in done]
    if not names:
        flash("The platform administrator has not set a trade for this company yet, so there is nothing to add. Nothing was added.", "error")
    elif not done:
        flash(f"There is no starter price list for {', '.join(without)}. Add your own prices under Costs & pricing → What we pay. Nothing was added.", "error")
    else:
        text = (f"Added {added} starter price(s) for {', '.join(names[k] for k in done)}." if added
                else f"The starter prices for {', '.join(names[k] for k in done)} are already there. Nothing was added.")
        if without:
            text += f" There is no starter list for {', '.join(without)}: add those prices under Costs & pricing → What we pay."
        flash(text + " Edit them under Costs & pricing → What we pay. Your existing prices are unchanged.", "success")
    # Rebuild the menu without losing draft lines or creating a quote.
    if request.form.get("submission_token"):
        return _new_quote_form(_org(), request.form)
    return redirect(url_for("service_work_orders.quote_new"))


# ---- V2-060 recurring maintenance plans (office only; the generated visits are ordinary calls the Field runs) ----------
@service_bp.route("/maintenance")
def maintenance():
    from app.services import maintenance_plans as mp
    org = _org()
    return render_template("service_work_orders/maintenance.html", plans=mp.list_plans(org), intervals=mp.INTERVALS,
                           clients={c.id: c.name for c in Client.query.filter_by(organization_id=org).all()},
                           customers=Client.query.filter_by(organization_id=org).order_by(Client.name).all(),
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True, is_service=True).order_by(ClientLocation.label).all(),
                           people=_people(org), form=request.args, token=secrets.token_urlsafe(18))


@service_bp.route("/maintenance/new", methods=["POST"])
def maintenance_new():
    from app.services import maintenance_plans as mp
    f = request.form
    try:
        plan = mp.create_plan(_org(), user=current_user, client_id=f.get("client_id"), location_id=f.get("location_id"),
                              summary=f.get("summary"), flat_rate=f.get("flat_rate"), interval_months=f.get("interval_months"),
                              first_due=f.get("first_due"), details=f.get("details", ""), assign_to=f.get("assign_to"),
                              submission_token=f.get("submission_token"))
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
        flash("This plan was already saved from that form. Nothing was added twice." if plan.get("replayed") else "Maintenance plan saved.", "success")
    return redirect(url_for("service_work_orders.maintenance"))


@service_bp.route("/maintenance/<plan_id>/<action>", methods=["POST"])
def maintenance_act(plan_id, action):
    from app.services import maintenance_plans as mp
    f = request.form
    try:
        if action in ("pause", "resume", "end"):
            mp.set_status(_org(), plan_id, {"pause": mp.PAUSED, "resume": mp.ACTIVE, "end": mp.ENDED}[action],
                          user=current_user, expect_status=f.get("seen_status") or None)
        elif action == "change":
            mp.change(_org(), plan_id, user=current_user, flat_rate=f.get("flat_rate"), interval_months=f.get("interval_months"),
                      summary=f.get("summary"), expect_next_due=f.get("seen_next_due") or None)
        else:
            abort(404)
    except sw.ServiceError as exc:
        if str(exc) == "Not found.":
            abort(404)
        flash(str(exc), "error")
    else:
        flash("Plan updated.", "success")
    return redirect(url_for("service_work_orders.maintenance"))


@service_bp.route("/maintenance/generate", methods=["POST"])
def maintenance_generate():
    from app.services import maintenance_plans as mp
    result = mp.generate_due(_org(), user=current_user)
    flash(f"Made {len(result['made'])} maintenance call(s)." + (f" {len(result['found'])} already existed." if result["found"] else ""), "success")
    return redirect(url_for("service_work_orders.maintenance"))


# ---- V2-064 deficiencies on a service call (office) ----------------------------------------------------------------
@service_bp.route("/<int:order_id>/deficiency", methods=["POST"])
def deficiency_note(order_id):
    from app.services import service_deficiencies as sd
    return _act(order_id, lambda o: sd.note(_org(), o.id, user=current_user, text=request.form.get("text")), "Deficiency noted.")


@service_bp.route("/<int:order_id>/deficiency/<int:deficiency_id>/<outcome>", methods=["POST"])
def deficiency_resolve(order_id, deficiency_id, outcome):
    from app.services import service_deficiencies as sd
    if outcome not in ("fixed", "dismissed"):
        abort(404)
    return _act(order_id, lambda o: sd.resolve(_org(), o.id, deficiency_id, user=current_user, outcome=outcome,
                                               note_text=request.form.get("note", "")),
                "Marked fixed." if outcome == "fixed" else "Left as it is, and the reason is on the history.")


@service_bp.route("/customers/<int:client_id>/sites/<int:site_id>/history")
def site_history(client_id, site_id):
    """Only show calls and events for this company's selected customer and site."""
    from app.models.service_work_order import ServiceWorkOrder, ServiceWorkOrderEvent

    org = _org()
    customer = Client.query.filter_by(organization_id=org, id=client_id).first_or_404()
    site = ClientLocation.query.filter_by(organization_id=org, client_id=client_id, id=site_id).first_or_404()
    query = ServiceWorkOrder.query.filter_by(organization_id=org, client_id=client_id, location_id=site_id)
    calls = query.order_by(ServiceWorkOrder.created_at.desc(), ServiceWorkOrder.id.desc()).paginate(
        page=max(1, request.args.get("page", 1, type=int)), per_page=20, error_out=False)
    events = {call.id: [] for call in calls.items}
    if events:
        rows = ServiceWorkOrderEvent.query.filter_by(organization_id=org).filter(
            ServiceWorkOrderEvent.work_order_id.in_(list(events))).order_by(ServiceWorkOrderEvent.id.desc())
        for event in rows:
            events[event.work_order_id].append(event)
    return render_template("service_work_orders/site_history.html", customer=customer, site=site,
                           calls=calls, events=events, history_action=_history_action, history_note=_history_note)


def _history_note(event):
    """Translate stored pricing and payment codes without altering typed notes."""
    note = event.note or ""
    if event.action == "pricing set":
        if note == "TIME_MATERIALS":
            return "Time and materials"
        if note.startswith("FLAT_RATE "):
            return "Flat rate $" + note.split(" ", 1)[1]
    if event.action == "payment received":
        amount, _, method = note.rpartition(" ")
        labels = {"E_TRANSFER": "e-transfer", "CHEQUE": "cheque", "CARD": "card",
                  "CASH": "cash", "OTHER": "other"}
        if method in labels:
            return amount + " by " + labels[method]
    return note
