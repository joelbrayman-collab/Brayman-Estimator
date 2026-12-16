"""Public mobile Change Order review-and-send link for Ben / field reviewer (16 Dec 2026).

Narrow /co-review/* exemption like /sign/* and /proposal/*: no office chrome, no password
needed to view on iPhone. Scoped strictly to one Change Order via signed timed token.
"""

from __future__ import annotations

from flask import Blueprint, abort, render_template, request, send_file

from app.project_controls.pdf import (
    generate_change_order_pdf,
    sanitize_change_order_filename,
)
from app.project_controls.repository import get_change_order
from app.project_controls.routes import _signer_prefill
from app.services.change_order_review import (
    ChangeOrderReviewError,
    approve_and_send_change_order_via_review_link,
    cc_addresses_for_customer_email,
    resolve_review_token,
)
from app.services.calisign import client_signer_prefill
from app.services.signing import overlay_for_change_order

co_review_link_bp = Blueprint("co_review_link", __name__, url_prefix="/co-review")


def _load_or_404(token: str):
    payload = resolve_review_token(token)
    if payload is None:
        abort(404)
    change_order = get_change_order(
        int(payload["co_id"]),
        organization_id=str(payload["org_id"]),
    )
    if change_order is None:
        abort(404)
    return payload, change_order


def _default_signer(change_order, organization_id: str) -> dict:
    prefill = _signer_prefill(change_order, organization_id)
    if prefill:
        return prefill
    fallback = client_signer_prefill(change_order.project)
    if fallback:
        return {"name": fallback.get("name", ""), "email": fallback.get("email", "")}
    client = change_order.project.client if change_order.project else None
    if client is not None:
        return {"name": (client.name or "").strip(), "email": (client.email or "").strip()}
    return {"name": "", "email": ""}


@co_review_link_bp.route("/<token>", methods=["GET"])
def review_change_order(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    overlay = overlay_for_change_order(change_order.id, org_id)
    signer = _default_signer(change_order, org_id)
    cc_list = cc_addresses_for_customer_email(signer.get("email", ""))
    return render_template(
        "project_controls/change_orders/mobile_review.html",
        token=token,
        change_order=change_order,
        overlay=overlay,
        signer=signer,
        cc_addresses=cc_list,
        reviewer_name=payload.get("reviewer_name") or "Ben",
        error=None,
        sent_ok=False,
    )


@co_review_link_bp.route("/<token>/pdf", methods=["GET"])
def download_review_pdf(token):
    _payload, change_order = _load_or_404(token)
    pdf_buffer = generate_change_order_pdf(change_order)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=sanitize_change_order_filename(change_order),
    )


@co_review_link_bp.route("/<token>/send", methods=["POST"])
def send_change_order(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    signer_name = (request.form.get("signer_name") or "").strip()
    signer_email = (request.form.get("signer_email") or "").strip()
    confirmed_ready = (request.form.get("confirm_ready") or "").strip().lower() in {"1", "yes", "on", "true"}
    countersign_required = (request.form.get("countersign_required") or "yes").strip().lower() in {"1", "yes", "on", "true"}
    try:
        expiry_days = int(request.form.get("expiry_days") or 7)
    except (TypeError, ValueError):
        expiry_days = 7

    try:
        approve_and_send_change_order_via_review_link(
            change_order.id,
            organization_id=org_id,
            reviewer_name=payload.get("reviewer_name") or "Ben",
            reviewer_email=payload.get("reviewer_email") or "",
            creator_user_id=payload.get("creator_user_id"),
            signer_name=signer_name,
            signer_email=signer_email,
            confirmed_ready=confirmed_ready,
            countersign_required=countersign_required,
            expiry_days=expiry_days,
        )
    except ChangeOrderReviewError as exc:
        overlay = overlay_for_change_order(change_order.id, org_id)
        cc_list = cc_addresses_for_customer_email(signer_email)
        return (
            render_template(
                "project_controls/change_orders/mobile_review.html",
                token=token,
                change_order=change_order,
                overlay=overlay,
                signer={"name": signer_name, "email": signer_email},
                cc_addresses=cc_list,
                reviewer_name=payload.get("reviewer_name") or "Ben",
                error=str(exc),
                sent_ok=False,
            ),
            400,
        )

    overlay = overlay_for_change_order(change_order.id, org_id)
    cc_list = cc_addresses_for_customer_email(signer_email)
    return render_template(
        "project_controls/change_orders/mobile_review.html",
        token=token,
        change_order=change_order,
        overlay=overlay,
        signer={"name": signer_name, "email": signer_email},
        cc_addresses=cc_list,
        reviewer_name=payload.get("reviewer_name") or "Ben",
        error=None,
        sent_ok=True,
    )
