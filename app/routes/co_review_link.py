"""Public mobile Change Order review, inline edit, and send link for Ben / field reviewer.

Narrow /co-review/* exemption like /sign/* and /proposal/*: no office chrome, no password
needed to view on iPhone. Scoped strictly to one Change Order via signed timed token,
with Flask-WTF CSRF protection on every POST route.
"""

from __future__ import annotations

from io import BytesIO

from flask import Blueprint, abort, redirect, render_template, request, send_file, url_for

from app import db
from app.models.signing import SigningRequest
from app.models.transactional_message import STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED
from app.project_controls.pdf import (
    generate_change_order_pdf,
    sanitize_change_order_filename,
)
from app.project_controls.repository import get_change_order
from app.project_controls.routes import _signer_prefill
from app.project_controls.services import change_order_is_extra_work
from app.services.calisign import client_signer_prefill
from app.services.change_order_meta import (
    count_project_supporting_invoices_and_receipts,
    get_include_receipts_and_invoices,
    list_extra_pdfs,
)
from app.services.change_order_review import (
    _organization_name,
    REVIEWABLE_STATUSES,
    SENT_SIGNING_STATUSES,
    ChangeOrderReviewError,
    add_change_order_item_via_review_link,
    approve_and_send_change_order_via_review_link,
    cc_addresses_for_customer_email,
    change_order_review_fingerprint,
    delete_change_order_item_via_review_link,
    is_change_order_editable_via_review_link,
    resolve_review_token,
    toggle_include_receipts_via_review_link,
    update_change_order_details_via_review_link,
    update_change_order_item_via_review_link,
)
from app.services.signing import overlay_for_change_order, retrieve_frozen_artifact_bytes

co_review_link_bp = Blueprint("co_review_link", __name__, url_prefix="/co-review")

_SAVED_MESSAGES = {
    "details": "Change Order details saved.",
    "item_added": "Line item added and totals recalculated.",
    "item_updated": "Line item updated and totals recalculated.",
    "item_deleted": "Line item deleted and totals recalculated.",
    "receipts": "Receipts & invoices setting saved.",
}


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
        return {
            "name": (prefill.get("name") or "").strip(),
            "email": (prefill.get("email") or "").strip(),
        }
    fallback = client_signer_prefill(change_order.project)
    if fallback:
        return {
            "name": (fallback.get("name") or "").strip(),
            "email": (fallback.get("email") or "").strip(),
        }
    client = change_order.project.client if change_order.project else None
    if client is not None:
        return {"name": (client.name or "").strip(), "email": (client.email or "").strip()}
    return {"name": "", "email": ""}


def _render_review_page(
    *,
    token: str,
    change_order,
    org_id: str,
    payload: dict,
    signer: dict,
    on_file_signer: dict,
    error: str | None = None,
    saved_notice: str | None = None,
    sent_ok: bool = False,
    mail_warning: str | None = None,
    status_code: int = 200,
):
    overlay = overlay_for_change_order(change_order.id, org_id)
    cc_list = cc_addresses_for_customer_email(signer.get("email", ""), org_id)
    extra_work_needs_office_cost = (
        change_order.status != "Approved"
        and change_order_is_extra_work(change_order)
        and change_order.approved_internal_direct_cost is None
    )
    status_blocked = change_order.status not in REVIEWABLE_STATUSES
    can_edit = is_change_order_editable_via_review_link(change_order, org_id)
    include_receipts = get_include_receipts_and_invoices(change_order)
    supporting_count = count_project_supporting_invoices_and_receipts(change_order)
    html = render_template(
        "project_controls/change_orders/mobile_review.html",
        token=token,
        change_order=change_order,
        overlay=overlay,
        signer=signer,
        signer_name_locked=bool(on_file_signer.get("name")),
        signer_email_locked=bool(on_file_signer.get("email")),
        review_fingerprint=change_order_review_fingerprint(
            change_order,
            on_file_signer_name=on_file_signer.get("name", ""),
            on_file_signer_email=on_file_signer.get("email", ""),
        ),
        cc_addresses=cc_list,
        company_name=_organization_name(org_id),
        reviewer_name=payload.get("reviewer_name") or "Ben",
        extra_work_needs_office_cost=extra_work_needs_office_cost,
        status_blocked=status_blocked,
        can_edit=can_edit,
        include_receipts=include_receipts,
        supporting_count=supporting_count,
        extra_pdfs=list_extra_pdfs(change_order),
        error=error,
        saved_notice=saved_notice,
        sent_ok=sent_ok,
        mail_warning=mail_warning,
    )
    return (html, status_code) if status_code != 200 else html


@co_review_link_bp.route("/<token>", methods=["GET"])
def review_change_order(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    saved_key = (request.args.get("saved") or "").strip()
    saved_notice = _SAVED_MESSAGES.get(saved_key)
    return _render_review_page(
        token=token,
        change_order=change_order,
        org_id=org_id,
        payload=payload,
        signer=dict(on_file_signer),
        on_file_signer=on_file_signer,
        saved_notice=saved_notice,
    )


@co_review_link_bp.route("/<token>/pdf", methods=["GET"])
def download_review_pdf(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    overlay = overlay_for_change_order(change_order.id, org_id)
    if overlay.request_id is not None and overlay.request_status in SENT_SIGNING_STATUSES:
        signing_req = db.session.get(SigningRequest, overlay.request_id)
        if signing_req is not None and signing_req.frozen_artifact is not None:
            try:
                frozen_bytes = retrieve_frozen_artifact_bytes(signing_req.frozen_artifact)
            except Exception:
                from flask import current_app

                current_app.logger.error(
                    "Frozen signing artifact verification failed for sent CO %s",
                    change_order.id,
                    exc_info=True,
                )
                abort(500)
            return send_file(
                BytesIO(frozen_bytes),
                mimetype="application/pdf",
                as_attachment=False,
                download_name=sanitize_change_order_filename(change_order),
            )
    pdf_buffer = generate_change_order_pdf(change_order)
    return send_file(
        pdf_buffer,
        mimetype="application/pdf",
        as_attachment=False,
        download_name=sanitize_change_order_filename(change_order),
    )


@co_review_link_bp.route("/<token>/details", methods=["POST"])
def update_review_details(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    reviewer_name = payload.get("reviewer_name") or "Ben"
    include_receipts = (
        (request.form.get("include_receipts_and_invoices") or "").strip().lower()
        in {"1", "yes", "on", "true"}
    )
    try:
        update_change_order_details_via_review_link(
            change_order.id,
            organization_id=org_id,
            reviewer_name=reviewer_name,
            title=request.form.get("title", ""),
            description=request.form.get("description", ""),
            reason=request.form.get("reason", ""),
            notes=request.form.get("notes", ""),
            include_receipts_and_invoices=include_receipts,
        )
    except ChangeOrderReviewError as exc:
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=dict(on_file_signer),
            on_file_signer=on_file_signer,
            error=str(exc),
            status_code=400,
        )
    return redirect(url_for("co_review_link.review_change_order", token=token, saved="details"))


@co_review_link_bp.route("/<token>/receipts", methods=["POST"])
def toggle_review_receipts(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    reviewer_name = payload.get("reviewer_name") or "Ben"
    enabled = (
        (request.form.get("include_receipts_and_invoices") or "").strip().lower()
        in {"1", "yes", "on", "true"}
    )
    try:
        toggle_include_receipts_via_review_link(
            change_order.id,
            organization_id=org_id,
            reviewer_name=reviewer_name,
            enabled=enabled,
        )
    except ChangeOrderReviewError as exc:
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=dict(on_file_signer),
            on_file_signer=on_file_signer,
            error=str(exc),
            status_code=400,
        )
    return redirect(url_for("co_review_link.review_change_order", token=token, saved="receipts"))


@co_review_link_bp.route("/<token>/items/add", methods=["POST"])
def add_review_item(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    reviewer_name = payload.get("reviewer_name") or "Ben"
    try:
        add_change_order_item_via_review_link(
            change_order.id,
            organization_id=org_id,
            reviewer_name=reviewer_name,
            description=request.form.get("description", ""),
            quantity=request.form.get("quantity", "1"),
            unit=request.form.get("unit", "ea"),
            unit_price=request.form.get("unit_price", "0"),
            entry_type=request.form.get("entry_type", "charge"),
        )
    except ChangeOrderReviewError as exc:
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=dict(on_file_signer),
            on_file_signer=on_file_signer,
            error=str(exc),
            status_code=400,
        )
    return redirect(url_for("co_review_link.review_change_order", token=token, saved="item_added"))


@co_review_link_bp.route("/<token>/items/<int:item_id>/edit", methods=["POST"])
def edit_review_item(token, item_id):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    reviewer_name = payload.get("reviewer_name") or "Ben"
    try:
        update_change_order_item_via_review_link(
            change_order.id,
            item_id,
            organization_id=org_id,
            reviewer_name=reviewer_name,
            description=request.form.get("description", ""),
            quantity=request.form.get("quantity", "1"),
            unit=request.form.get("unit", "ea"),
            unit_price=request.form.get("unit_price", "0"),
            entry_type=request.form.get("entry_type", "charge"),
        )
    except ChangeOrderReviewError as exc:
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=dict(on_file_signer),
            on_file_signer=on_file_signer,
            error=str(exc),
            status_code=400,
        )
    return redirect(url_for("co_review_link.review_change_order", token=token, saved="item_updated"))


@co_review_link_bp.route("/<token>/items/<int:item_id>/delete", methods=["POST"])
def delete_review_item(token, item_id):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    reviewer_name = payload.get("reviewer_name") or "Ben"
    try:
        delete_change_order_item_via_review_link(
            change_order.id,
            item_id,
            organization_id=org_id,
            reviewer_name=reviewer_name,
        )
    except ChangeOrderReviewError as exc:
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=dict(on_file_signer),
            on_file_signer=on_file_signer,
            error=str(exc),
            status_code=400,
        )
    return redirect(url_for("co_review_link.review_change_order", token=token, saved="item_deleted"))


@co_review_link_bp.route("/<token>/send", methods=["POST"])
def send_change_order(token):
    payload, change_order = _load_or_404(token)
    org_id = str(payload["org_id"])
    on_file_signer = _default_signer(change_order, org_id)
    posted_name = (request.form.get("signer_name") or "").strip()
    posted_email = (request.form.get("signer_email") or "").strip()
    signer_name = on_file_signer["name"] or posted_name
    signer_email = on_file_signer["email"] or posted_email
    confirmed_ready = (request.form.get("confirm_ready") or "").strip().lower() in {"1", "yes", "on", "true"}
    expected_fingerprint = (request.form.get("review_fingerprint") or "").strip() or None
    try:
        expiry_days = int(request.form.get("expiry_days") or 14)
    except (TypeError, ValueError):
        expiry_days = 14

    try:
        issued = approve_and_send_change_order_via_review_link(
            change_order.id,
            organization_id=org_id,
            reviewer_name=payload.get("reviewer_name") or "Ben",
            reviewer_email=payload.get("reviewer_email") or "",
            creator_user_id=payload.get("creator_user_id"),
            signer_name=signer_name,
            signer_email=signer_email,
            confirmed_ready=confirmed_ready,
            expected_fingerprint=expected_fingerprint,
            on_file_signer_name=on_file_signer["name"],
            on_file_signer_email=on_file_signer["email"],
            expiry_days=expiry_days,
        )
    except ChangeOrderReviewError as exc:
        current_fp = change_order_review_fingerprint(
            change_order,
            on_file_signer_name=on_file_signer["name"],
            on_file_signer_email=on_file_signer["email"],
        )
        form_signer = (
            dict(on_file_signer)
            if expected_fingerprint and expected_fingerprint != current_fp
            else {"name": signer_name, "email": signer_email}
        )
        return _render_review_page(
            token=token,
            change_order=change_order,
            org_id=org_id,
            payload=payload,
            signer=form_signer,
            on_file_signer=on_file_signer,
            error=str(exc),
            sent_ok=False,
            status_code=400,
        )

    mail_msg = getattr(issued, "mail_message", None)
    mail_status = getattr(mail_msg, "status", None) if mail_msg is not None else None
    mail_warning = None
    if mail_status not in {STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED}:
        reason = (getattr(mail_msg, "error_code", None) or mail_status or "Email delivery did not complete").strip()
        mail_warning = (
            f"The signing link was created, but the customer email was NOT delivered ({reason}). "
            "Check the office Change Order page to resend."
        )

    return _render_review_page(
        token=token,
        change_order=change_order,
        org_id=org_id,
        payload=payload,
        signer={"name": signer_name, "email": signer_email},
        on_file_signer=on_file_signer,
        error=None,
        sent_ok=(mail_warning is None),
        mail_warning=mail_warning,
    )
