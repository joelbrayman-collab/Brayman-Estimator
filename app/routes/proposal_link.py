"""Public client proposal link (Joel, 17 Oct 2026).

Narrow /proposal/* exemption like /sign/*: no office chrome, no client account.
The client reviews the issued proposal, may download it, and ticks Accept Proposal.
"""

from __future__ import annotations

from flask import Blueprint, abort, redirect, render_template, request, send_file, url_for

from app.services.brand_profile import (
    BrandProfileServiceError,
    brand_logo_filesystem_path,
    brand_logo_mimetype,
    get_proposal_brand_render_context,
)
from app.services.proposal_acceptance import (
    ProposalAcceptanceError,
    accept_via_link,
    acceptance_for,
    client_valid_until,
    decline_on_link,
    decline_via_link,
    resolve_link,
)

proposal_link_bp = Blueprint("proposal_link", __name__, url_prefix="/proposal")


@proposal_link_bp.after_request
def protect_proposal_links(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _section_rows(proposal):
    rows = []
    for section in proposal.sections:
        items = [
            item
            for item in section.line_items
            if item.is_customer_visible_line
            and (proposal.show_allowances or item.item_type != "Allowance")
        ]
        rows.append({"section": section, "line_items": items})
    return rows


def _unavailable(message, status=410):
    return render_template("proposals/link_unavailable.html", message=message), status


def _render(link, credential, *, error=None, typed_name=None, decline_error=None, typed_reason=None,
            typed_start=None, status=200):
    proposal = link.proposal
    try:
        brand = get_proposal_brand_render_context(proposal)
    except BrandProfileServiceError:
        abort(404)
    logo_url = None
    if brand.has_logo and brand_logo_filesystem_path(brand) is not None:
        logo_url = url_for("proposal_link.logo", credential=credential)
    response = render_template(
        "proposals/preview.html",
        proposal=proposal,
        template=proposal.proposal_template,
        brand=brand,
        logo_url=logo_url,
        section_rows=_section_rows(proposal),
        client_view=True,
        valid_until=client_valid_until(proposal, link),
        client_pdf_url=url_for("proposal_link.pdf", credential=credential),
        accept_url=url_for("proposal_link.accept", credential=credential),
        typed_start=typed_start,
        today_iso=__import__("datetime").date.today().isoformat(),
        acceptance=acceptance_for(proposal),
        decline=decline_on_link(link),
        decline_url=url_for("proposal_link.decline", credential=credential),
        error=error,
        typed_name=typed_name,
        decline_error=decline_error,
        typed_reason=typed_reason,
    )
    return response, status


@proposal_link_bp.route("/<credential>", methods=["GET"])
def view(credential):
    from app.services.proposal_acceptance import active_proposal_redirect_path

    try:
        link = resolve_link(credential, allow_superseding=True)
    except ProposalAcceptanceError as exc:
        return _unavailable(str(exc))
    presented_key = (credential or "").strip().split(".", 1)[0]
    if presented_key and link.lookup_key != presented_key:
        target = active_proposal_redirect_path(link)
        if target:
            return redirect(target, code=302)
    return _render(link, credential)


@proposal_link_bp.route("/<credential>/accept", methods=["POST"])
def accept(credential):
    name = request.form.get("confirmed_name", "")
    try:
        accept_via_link(
            credential,
            confirmed_name=name,
            accepted=request.form.get("accept") == "yes",
            requested_start=request.form.get("requested_start", ""),
            client_ip=request.remote_addr,
            user_agent=request.headers.get("User-Agent", ""),
        )
    except ProposalAcceptanceError as exc:
        try:
            link = resolve_link(credential, record_view=False)
        except ProposalAcceptanceError as inner:
            return _unavailable(str(inner))
        return _render(link, credential, error=str(exc), typed_name=name,
                       typed_start=request.form.get("requested_start", ""), status=400)
    link = resolve_link(credential, record_view=False)
    return _render(link, credential)


@proposal_link_bp.route("/<credential>/decline", methods=["POST"])
def decline(credential):
    name = request.form.get("declined_name", "")
    reason = request.form.get("reason", "")
    try:
        decline_via_link(
            credential,
            confirmed_name=name,
            reason=reason,
            client_ip=request.remote_addr,
            user_agent=request.headers.get("User-Agent", ""),
        )
    except ProposalAcceptanceError as exc:
        try:
            link = resolve_link(credential, record_view=False)
        except ProposalAcceptanceError as inner:
            return _unavailable(str(inner))
        return _render(link, credential, decline_error=str(exc), typed_name=name, typed_reason=reason, status=400)
    link = resolve_link(credential, record_view=False)
    return _render(link, credential)


@proposal_link_bp.route("/<credential>/pdf", methods=["GET"])
def pdf(credential):
    try:
        link = resolve_link(credential, record_view=False)
    except ProposalAcceptanceError as exc:
        return _unavailable(str(exc))
    from app.services.proposal_pdf import generate_proposal_pdf, sanitize_pdf_filename

    proposal = link.proposal
    approved = _approved_copy(proposal)
    if approved is not None:  # review SF1: exactly the bytes Ben approved for customer issue
        from io import BytesIO

        return send_file(BytesIO(approved), mimetype="application/pdf", as_attachment=True,
                         download_name=sanitize_pdf_filename(proposal))
    buffer = generate_proposal_pdf(proposal, valid_until=client_valid_until(proposal, link))
    return send_file(buffer, mimetype="application/pdf", as_attachment=True,
                     download_name=sanitize_pdf_filename(proposal))


def _approved_copy(proposal):
    """The approved customer estimate bytes when this proposal is authorized for customer issue and they are exactly
    what this client would be shown (internal_approval.approved_client_copy); otherwise None (rendered as before)."""
    from flask import current_app

    from app.services.internal_approval import approved_client_copy

    try:
        return approved_client_copy(proposal)
    except Exception:  # noqa: BLE001 - the client always gets their document
        current_app.logger.exception("Approved customer estimate not served for proposal %s", proposal.id)
        return None


@proposal_link_bp.route("/<credential>/logo", methods=["GET"])
def logo(credential):
    try:
        link = resolve_link(credential, record_view=False)
        brand = get_proposal_brand_render_context(link.proposal)
    except (ProposalAcceptanceError, BrandProfileServiceError):
        abort(404)
    path = brand_logo_filesystem_path(brand)
    if path is None:
        abort(404)
    return send_file(path, mimetype=brand_logo_mimetype(brand), as_attachment=False, max_age=0)
