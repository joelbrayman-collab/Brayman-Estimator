"""Public customer page for a contractor quick quote (V2-027). Like /proposal/* and /quote/*: no account, no office chrome;
the secret in the address is the only credential. The customer reads the quote, downloads the PDF, and accepts or declines
by typing their name. Built for a phone first. Accepting makes no contract and starts no job: the contractor does that."""
from __future__ import annotations

from flask import Blueprint, Response, render_template, request

from app.services import quick_quotes as qq
from app.services.service_work_orders import ServiceError

quick_quote_link_bp = Blueprint("quick_quote_link", __name__, url_prefix="/service-quote")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff"}


def _page(link, credential, status=200, **extra):
    quote = link.quote
    return render_template("service_work_orders/customer_quote.html", q=quote, snap=qq.snapshot(quote),
                           credential=credential, **extra), status, HEADERS


def _gone(message):
    return render_template("service_work_orders/customer_quote_gone.html", message=message), 410, HEADERS


@quick_quote_link_bp.route("/<credential>")
def view(credential):
    try:
        link = qq.resolve_link(credential)
    except ServiceError as exc:
        return _gone(str(exc))
    return _page(link, credential)


@quick_quote_link_bp.route("/<credential>/quotation.pdf")
def pdf(credential):
    try:
        link = qq.resolve_link(credential, record_view=False)
    except ServiceError as exc:
        return _gone(str(exc))
    return Response(qq.quote_pdf(link.quote), mimetype="application/pdf",
                    headers={**HEADERS, "Content-Disposition": f'inline; filename="{link.quote.number}.pdf"'})


@quick_quote_link_bp.route("/<credential>/answer", methods=["POST"])
def answer(credential):
    try:
        link = qq.resolve_link(credential, record_view=False)
    except ServiceError as exc:
        return _gone(str(exc))
    accepted = request.form.get("answer") == "accept"
    name = request.form.get("customer_name", "")
    if accepted and request.form.get("agree") != "yes":
        return _page(link, credential, 400, error="Tick the box to confirm you accept this quotation.", typed_name=name)
    try:
        qq.answer_via_link(credential, name=name, accepted=accepted, reason=request.form.get("reason", ""))
    except ServiceError as exc:
        return _page(link, credential, 400, error=str(exc), typed_name=name)
    return _page(link, credential, answered=True)
