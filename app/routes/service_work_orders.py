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
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True).order_by(ClientLocation.label).all(),
                           contacts=ClientContact.query.filter_by(organization_id=org, is_active=True).order_by(ClientContact.name).all(),
                           form=form, submission_token=(form.get("submission_token") or secrets.token_urlsafe(18)))


@service_bp.route("/<int:order_id>")
def detail(order_id):
    order = _order_or_404(order_id)
    org = _org()
    from app.services.service_work_orders import TRANSITIONS
    from app.services import service_job as sj
    invoice = sj.live_invoice(org, order.id)
    return render_template("service_work_orders/detail.html", order=order, events=sw.history(org, order),
                           people=_people(org), next_steps=TRANSITIONS.get(order.status, ()), labels=SWO_STATUS_LABELS,
                           form={}, entries=[e for e in sj.entries(org, order.id)],
                           preview=sj.invoice_preview(org, order), invoice=invoice,
                           payments=sj.payments(org, invoice.id) if invoice else [],
                           money=sj.profit(org, order.id) if invoice else None, tax_default=sj.company_tax_percent(org),
                           changes=sj.changes_for(org, order.id), closeout=sj.closeout_check(org, order.id),
                           deliveries=sj.invoice_deliveries(invoice) if invoice else [])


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
                  seen_assignee=request.form.get("seen_assignee"))
    except sw.ServiceError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        # Show the page again with what was typed (who, when) so a double-booking can be confirmed in one click.
        return render_template("service_work_orders/detail.html", order=sw.get(org, order_id), events=sw.history(org, order),
                               people=_people(org), next_steps=sw.TRANSITIONS.get(order.status, ()), labels=SWO_STATUS_LABELS,
                               form=request.form)
    flash("Dispatched.", "success")
    return redirect(url_for("service_work_orders.detail", order_id=order.id))


@service_bp.route("/<int:order_id>/move", methods=["POST"])
def move(order_id):
    return _act(order_id, lambda o: sw.advance(_org(), o.id, request.form.get("to", ""), user=current_user,
                                               note=request.form.get("note", "")), "Updated.")


@service_bp.route("/<int:order_id>/pricing", methods=["POST"])
def pricing(order_id):
    return _act(order_id, lambda o: sw.set_pricing(_org(), o.id, user=current_user, mode=request.form.get("mode", ""),
                                                   flat_rate=request.form.get("flat_rate")), "Pricing saved.")


@service_bp.route("/<int:order_id>/cancel", methods=["POST"])
def cancel(order_id):
    return _act(order_id, lambda o: sw.cancel(_org(), o.id, user=current_user, reason=request.form.get("reason", "")),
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


@service_bp.route("/<int:order_id>/entries/<int:entry_id>/review", methods=["POST"])
def review_entry(order_id, entry_id):
    approve = request.form.get("decision") == "approve"
    return _job(order_id, lambda sj, o: sj.review_entry(_org(), o.id, entry_id, user=current_user, approve=approve,
                unit_cost=request.form.get("unit_cost"), unit_price=request.form.get("unit_price"),
                note=request.form.get("note", "")), "Approved." if approve else "Rejected.")


@service_bp.route("/<int:order_id>/customer-approval", methods=["POST"])
def customer_approval(order_id):
    return _job(order_id, lambda sj, o: sj.confirm_with_customer(_org(), o.id, user=current_user,
                approved_by_name=request.form.get("approved_by")), "Customer approval recorded.")


@service_bp.route("/<int:order_id>/invoice", methods=["POST"])
def invoice(order_id):
    f = request.form
    return _job(order_id, lambda sj, o: sj.create_invoice(_org(), o.id, user=current_user, bill_rate=f.get("bill_rate"),
                tax_percent=f.get("tax_percent"), billed_to_name=f.get("billed_to_name"),
                billed_to_email=f.get("billed_to_email")), "Invoice created.")


@service_bp.route("/<int:order_id>/invoice/void", methods=["POST"])
def void_invoice(order_id):
    return _job(order_id, lambda sj, o: sj.void_invoice(_org(), o.id, user=current_user, reason=request.form.get("reason")),
                "Invoice voided.")


@service_bp.route("/<int:order_id>/payments", methods=["POST"])
def payment(order_id):
    from datetime import date
    f = request.form
    try:
        received = date.fromisoformat(f.get("received_on") or "") if f.get("received_on") else None
    except ValueError:
        flash("Enter the date received as year-month-day.", "error")
        return redirect(url_for("service_work_orders.detail", order_id=order_id))
    return _job(order_id, lambda sj, o: sj.record_payment(_org(), o.id, user=current_user, amount=f.get("amount"),
                method=f.get("method"), received_on=received, note=f.get("note", ""),
                submission_token=f.get("submission_token")), "Payment recorded.")


@service_bp.route("/<int:order_id>/payments/<int:payment_id>/reverse", methods=["POST"])
def reverse_payment(order_id, payment_id):
    return _job(order_id, lambda sj, o: sj.reverse_payment(_org(), o.id, payment_id, user=current_user,
                reason=request.form.get("reason")), "Payment reversed.")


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
                                                                     "Cache-Control": "private, max-age=300"})


# ---- V2-027 quick quotes: a short priced quote that becomes exactly one service call -------------------------------
def _quote_lines(form):
    d, q, p = form.getlist("line_description"), form.getlist("line_quantity"), form.getlist("line_price")
    return [{"description": d[i], "quantity": q[i] if i < len(q) else "1", "unit_price": p[i] if i < len(p) else ""}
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
    from app.services import quick_quotes as qq, service_job as sj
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
    return render_template("service_work_orders/quote_new.html",
                           clients=Client.query.filter_by(organization_id=org).order_by(Client.name).all(),
                           locations=ClientLocation.query.filter_by(organization_id=org, is_active=True).order_by(ClientLocation.label).all(),
                           contacts=ClientContact.query.filter_by(organization_id=org, is_active=True).order_by(ClientContact.name).all(),
                           form=form, tax_default=sj.company_tax_percent(org),
                           submission_token=(form.get("submission_token") or secrets.token_urlsafe(18)),
                           rows=max(4, len(form.getlist("line_description"))))


@service_bp.route("/quotes/<int:quote_id>")
def quote_detail(quote_id):
    from app.services import quick_quotes as qq
    quote = _quote_or_404(quote_id)
    return render_template("service_work_orders/quote_detail.html", quote=quote, totals=qq.totals(quote),
                           people=_people(_org()), deliveries=qq.deliveries(quote))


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


@service_bp.route("/quotes/<int:quote_id>/sent", methods=["POST"])
def quote_sent(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.mark_sent(_org(), q.id, user=current_user), "Marked as sent.")


@service_bp.route("/quotes/<int:quote_id>/accept", methods=["POST"])
def quote_accept(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.record_acceptance(_org(), q.id, user=current_user,
                      accepted_by=request.form.get("accepted_by"), how=request.form.get("how")), "Acceptance recorded.")


@service_bp.route("/quotes/<int:quote_id>/decline", methods=["POST"])
def quote_decline(quote_id):
    return _quote_act(quote_id, lambda qq, q: qq.record_decline(_org(), q.id, user=current_user,
                      reason=request.form.get("reason")), "Decline recorded.")


@service_bp.route("/quotes/<int:quote_id>/convert", methods=["POST"])
def quote_convert(quote_id):
    def go(qq, q):
        return qq.convert_to_call(_org(), q.id, user=current_user, assign_to=request.form.get("assign_to") or None,
                                  start=_when(request.form.get("start")))
    return _quote_act(quote_id, go, lambda o: (f"This quote already became call {o.number}. Nothing was made twice."
                                               if getattr(o, "replayed", False) else f"Call {o.number} made from the quote."))


@service_bp.route("/<int:order_id>/changes", methods=["POST"])
def change_new(order_id):
    f = request.form
    return _job(order_id, lambda sj, o: sj.propose_change(_org(), o.id, user=current_user, description=f.get("description"),
                amount=f.get("amount"), submission_token=f.get("submission_token")), "Change recorded.")


@service_bp.route("/<int:order_id>/changes/<int:change_id>/decide", methods=["POST"])
def change_decide(order_id, change_id):
    f = request.form
    approve = f.get("decision") == "approve"
    return _job(order_id, lambda sj, o: sj.decide_change(_org(), o.id, change_id, user=current_user, approve=approve,
                decided_by=f.get("decided_by"), note=f.get("note", "")), "Change approved." if approve else "Change declined.")


@service_bp.route("/<int:order_id>/closeout", methods=["POST"])
def closeout(order_id):
    return _job(order_id, lambda sj, o: sj.close_out(_org(), o.id, user=current_user,
                accept_balance_owing=request.form.get("accept_owing") == "1"), "Call closed out.")


@service_bp.route("/quotes/<int:quote_id>/send", methods=["POST"])
def quote_send(quote_id):
    from flask import current_app
    from app.services import quick_quotes as qq
    from app.services.transactional_email import link_base_url

    quote = _quote_or_404(quote_id)
    try:
        sent = qq.send_to_customer(_org(), quote.id, user=current_user, base_url=link_base_url() or request.url_root)
    except sw.ServiceError as exc:
        flash(str(exc), "error")
    else:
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


@service_bp.route("/<int:order_id>/invoice/send", methods=["POST"])
def invoice_send(order_id):
    def go(sj, o):
        message = sj.send_invoice(_org(), o.id, user=current_user)
        if message.status not in ("ACCEPTED", "SENT"):
            flash("Captured, not sent: this site is not set to deliver email.", "success")
    return _job(order_id, go, "Invoice delivery recorded.")
