"""FG-033 SIGN-C/D authenticated office signing actions.

SIGN-C: executed-artifact retrieval.
SIGN-D: Change Order Send for Signature and in-progress office actions.
Not a signing dashboard. Actions stay on the Change Order record.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from flask import Blueprint, Response, abort, flash, g, redirect, request, session, url_for
from flask_login import current_user

from app import db
from app.models.signing import ACTOR_HUMAN
from app.project_controls.repository import get_change_order
from app.presentation.contractor_copy import (
    EMAIL_NOT_SENT,
    SIGNING_INVITATION_ISSUED,
    SIGNING_LINK_COPY_HINT,
)
from app.services.signing import (
    BLOCK_ACTIVE_SIGNING_REQUEST,
    BLOCK_ALREADY_EXECUTED,
    BLOCK_CHANGE_ORDER_NOT_APPROVED,
    BLOCK_CONSENT_NOT_OWNED,
    BLOCK_COUNTERSIGN_NOT_REQUIRED,
    BLOCK_COUNTERSIGN_REQUIRED,
    BLOCK_ARTIFACT_NOT_RETAINED,
    BLOCK_ARTIFACT_SHA_MISMATCH,
    BLOCK_MEMBERSHIP_REQUIRED,
    BLOCK_REQUEST_NOT_APPROVED,
    BLOCK_REQUEST_NOT_CREATED,
    BLOCK_REQUEST_NOT_FOUND,
    BLOCK_REQUEST_NOT_SENT,
    BLOCK_REQUEST_NOT_SIGNED,
    BLOCK_REQUEST_TERMINAL,
    BLOCK_SIGNER_EMAIL_REQUIRED,
    BLOCK_SIGNER_NAME_REQUIRED,
    BLOCK_VOID_REASON_REQUIRED,
    CHANGE_ORDER_INVITATION_DAYS,
    DEFAULT_INVITATION_DAYS,
    SigningServiceError,
    approve_signing_request,
    countersign_and_execute,
    execute_signed_request,
    get_signing_request,
    issue_customer_invitation,
    office_send_change_order_for_signature,
    office_send_contract_for_signature,
    resend_customer_invitation,
    retrieve_executed_artifact_bytes,
    void_signing_request,
)
from app.services.signing_mail import office_email_delivery_label

signing_office_bp = Blueprint("signing_office", __name__)


@signing_office_bp.before_request
def _internal_approval_permission():
    """Review B1 (3 Nov 2026): an INTERNAL_APPROVAL request is acted on here (invite, resend, void, countersign,
    approve, execute, download the executed copy) only by someone who may freeze and send its document type
    (internal_approval.may_manage), checked before any route runs, so a refusal changes nothing. Every other family
    is untouched (organization scoping as before)."""
    request_id = (request.view_args or {}).get("request_id")
    if request_id is None:
        return None
    organization_id = getattr(g, "organization_id", None)
    if not organization_id:
        return None  # the route's own _organization_id() refuses
    from app.models.signing import DOCUMENT_FAMILY_INTERNAL_APPROVAL, SigningRequest

    row = SigningRequest.query.filter_by(id=request_id, organization_id=organization_id).first()
    if row is None or row.document_family != DOCUMENT_FAMILY_INTERNAL_APPROVAL:
        return None
    from app.services.internal_approval import may_manage

    if not may_manage(current_user, row):
        abort(403)
    return None

_OFFICE_ERROR_COPY = {
    BLOCK_CONSENT_NOT_OWNED: (
        "Your company has not set up its own signing wording yet, so this cannot be sent for signature. "
        "Ask your administrator to add it, then send again."
    ),
    BLOCK_CHANGE_ORDER_NOT_APPROVED: (
        "This Change Order must be Approved before it can be sent for signature."
    ),
    BLOCK_ACTIVE_SIGNING_REQUEST: (
        "A signing request is already in progress for this Change Order."
    ),
    BLOCK_SIGNER_NAME_REQUIRED: "Enter the signer name.",
    BLOCK_SIGNER_EMAIL_REQUIRED: "Enter a valid signer email.",
    BLOCK_REQUEST_NOT_FOUND: "Signing request not found.",
    BLOCK_REQUEST_NOT_CREATED: "This request is not waiting for approval.",
    BLOCK_REQUEST_NOT_APPROVED: "This request is not ready for an invitation.",
    BLOCK_REQUEST_NOT_SENT: "This request does not have an active invitation.",
    BLOCK_REQUEST_NOT_SIGNED: "The customer has not signed this request yet.",
    BLOCK_REQUEST_TERMINAL: "This signing request is closed.",
    BLOCK_ALREADY_EXECUTED: "This signing request is already executed.",
    BLOCK_COUNTERSIGN_REQUIRED: "Organization countersignature is required first.",
    BLOCK_COUNTERSIGN_NOT_REQUIRED: "This request does not require countersignature.",
    BLOCK_VOID_REASON_REQUIRED: "Enter a reason to void this request.",
    BLOCK_MEMBERSHIP_REQUIRED: "You cannot act on another organization's request.",
    BLOCK_ARTIFACT_NOT_RETAINED: (
        "The stored signed document could not be found, so nothing was downloaded. "
        "It can be restored from a backup by the administrator."
    ),
    BLOCK_ARTIFACT_SHA_MISMATCH: (
        "The stored signed document failed its integrity check, so it was not downloaded."
    ),
}


def _organization_id():
    organization_id = getattr(g, "organization_id", None)
    if not organization_id:
        abort(404)
    return organization_id


def _actor():
    return ACTOR_HUMAN, current_user.id, (current_user.email or "").strip()


def _flash_error(code: str) -> None:
    flash(_OFFICE_ERROR_COPY.get(code, "That signing action could not be completed."), "error")


def _flash_invitation(issue, *, resent=False) -> None:
    row = getattr(issue, "mail_message", None)
    label = office_email_delivery_label(row.status) if row is not None else EMAIL_NOT_SENT
    if resent:
        flash(
            f"Previously shared links may still work. To stop access, void the request. {label}. {SIGNING_LINK_COPY_HINT}",
            "success",
        )
        return
    flash(f"{SIGNING_INVITATION_ISSUED}. {label}. {SIGNING_LINK_COPY_HINT}", "success")


def _co_url(change_order_id: int) -> str:
    return url_for("project_controls.view_change_order", id=change_order_id)


def _redirect_for_request(request_id: int, organization_id: str):
    try:
        signing_request = get_signing_request(request_id, organization_id)
    except SigningServiceError:
        abort(404)
    if signing_request.document_family == "INTERNAL_APPROVAL":
        return redirect(_internal_approval_url(signing_request))
    if signing_request.document_family == "CONTRACT":
        return redirect(
            url_for("projects.review_contract", id=signing_request.project_id,
                    _anchor=f"contract-snapshot-{signing_request.source_record_id}")
        )
    if signing_request.document_family != "CHANGE_ORDER":
        abort(404)
    return redirect(_co_url(signing_request.source_record_id))


def _internal_approval_url(signing_request) -> str:
    from app.models.internal_summary import InternalSummaryRevision

    revision = db.session.get(InternalSummaryRevision, signing_request.source_record_id)
    if revision is not None and revision.is_customer_estimate and revision.proposal_id:
        return url_for("proposals.view_proposal", id=revision.proposal_id, _anchor="customer-issue-approval")
    return url_for("guided.pricing", project_id=signing_request.project_id, _anchor="ts-review-internal-approval")


def _store_invitation(issue) -> str:
    url = request.host_url.rstrip("/") + issue.path
    session["signing_invitation_request_id"] = issue.request.id
    session["signing_invitation_url"] = url
    return url


def _parse_expiry_days(raw, default: int = DEFAULT_INVITATION_DAYS) -> datetime:
    try:
        days = int((raw or "").strip() or default)
    except (TypeError, ValueError):
        days = default
    if days < 1 or days > 30:
        days = default
    return datetime.utcnow() + timedelta(days=days)


def _chosen_signer(organization_id, project_id):
    """(name, email, error): the typed signer, or the saved contact the office picked (V2-016). A contact that is not this
    customer's refuses the send with a plain message; nothing is sent to it."""
    from app.models.project import Project
    from app.services.recipients import RecipientError, resolve_contact

    name, email = request.form.get("signer_name", ""), request.form.get("signer_email", "")
    chosen = request.form.get("signer_contact_id", "")
    if not chosen:
        return name, email, None
    project = Project.query.filter_by(id=project_id, organization_id=organization_id).first()
    try:
        found = resolve_contact(organization_id, getattr(project, "client_id", None), chosen)
    except RecipientError as exc:
        return name, email, str(exc)
    return (found[0], found[1], None) if found else (name, email, None)


@signing_office_bp.route(
    "/project-controls/change-orders/<int:change_order_id>/send-for-signature",
    methods=["POST"],
)
def send_for_signature(change_order_id):
    organization_id = _organization_id()
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        abort(404)
    actor_kind, actor_user_id, actor_identifier = _actor()
    countersign_required = (request.form.get("countersign_required") or "").strip() == "yes"
    signer_name, signer_email, signer_problem = _chosen_signer(organization_id, getattr(change_order, "project_id", None))
    if signer_problem:
        flash(signer_problem, "error")
        return redirect(_co_url(change_order_id))
    try:
        issue = office_send_change_order_for_signature(
            change_order_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            invited_name=signer_name,
            invited_email=signer_email,
            countersign_required=countersign_required,
            expires_at=_parse_expiry_days(request.form.get("expiry_days"), CHANGE_ORDER_INVITATION_DAYS),
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return redirect(_co_url(change_order_id))
    _store_invitation(issue)
    _flash_invitation(issue)
    return redirect(_co_url(change_order_id))


@signing_office_bp.route(
    "/projects/<int:project_id>/contract/<int:contract_id>/send-for-signature",
    methods=["POST"],
)
def send_contract_for_signature(project_id, contract_id):
    from app.models.project_contract import GeneratedProjectContract

    organization_id = _organization_id()
    contract = GeneratedProjectContract.query.filter_by(
        id=contract_id, project_id=project_id, organization_id=organization_id
    ).first()
    if contract is None:
        abort(404)
    back = url_for("projects.review_contract", id=project_id, _anchor=f"contract-snapshot-{contract_id}")
    from app.services.contract_revision import send_blocker

    blocked = send_blocker(contract, organization_id, request.form)
    if blocked:
        flash(blocked, "error")
        return redirect(back)
    actor_kind, actor_user_id, actor_identifier = _actor()
    countersign_required = (request.form.get("countersign_required") or "").strip() == "yes"
    signer_name, signer_email, signer_problem = _chosen_signer(organization_id, project_id)
    if signer_problem:
        flash(signer_problem, "error")
        return redirect(back)
    try:
        issue = office_send_contract_for_signature(
            contract_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            invited_name=signer_name,
            invited_email=signer_email,
            countersign_required=countersign_required,
            expires_at=_parse_expiry_days(request.form.get("expiry_days")),
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return redirect(back)
    _store_invitation(issue)
    _flash_invitation(issue)
    return redirect(back)


@signing_office_bp.route("/signing-requests/<int:request_id>/approve", methods=["POST"])
def approve(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        approve_signing_request(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    flash("Approved for signature.", "success")
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/invite", methods=["POST"])
def invite(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        issue = issue_customer_invitation(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    _store_invitation(issue)
    _flash_invitation(issue)
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/resend", methods=["POST"])
def resend(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    from app.services.signing import recently_resent

    try:
        if recently_resent(request_id, organization_id=organization_id):
            flash("A recent resend was recorded, so nothing more was sent.",
                  "success")
            return _redirect_for_request(request_id, organization_id)
        issue = resend_customer_invitation(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    _store_invitation(issue)
    _flash_invitation(issue, resent=True)
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/link", methods=["POST"])
def share_link(request_id):
    """The signing link with no email sent: the office copies it or texts it to the customer by hand."""
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        issue = resend_customer_invitation(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            send_email=False,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    _store_invitation(issue)
    flash("No email was sent. Previously shared links may still work. To stop access, void the request. "
          "Copy it or text it to the customer below.", "success")
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/extend", methods=["POST"])
def extend(request_id):
    from app.services.co_signing_followup import ExtendError, extend_expiry

    organization_id = _organization_id()
    _actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        _, message = extend_expiry(
            request_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            days=request.form.get("days", ""),
            expected_expiry=request.form.get("expected_expiry", ""),
        )
    except ExtendError as exc:
        flash(str(exc), "error")
        return _redirect_for_request(request_id, organization_id)
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    from app.services.signing_mail import message_was_delivered
    if message and message_was_delivered(message):
        flash("The signing deadline was extended and the customer was sent the signing link again.", "success")
    else:
        flash("The deadline was extended. Email delivery is unconfirmed. Check the invitation before resending.", "warning")
    return _redirect_for_request(request_id, organization_id)


def _withdraw_return(request_id: int, organization_id: str):
    """Where Withdraw review request returns to: the page it was pressed on (a same-site path only), else the estimate
    version the review was sent from, else the request's own page (27 Dec 2026)."""
    from app.routes.auth import safe_next_url

    target = (request.form.get("return_to") or "").strip()
    if target and safe_next_url(target) == target:
        return redirect(target)
    from app.models.estimate_approval_request import EstimateApprovalRequest

    row = (EstimateApprovalRequest.query.filter_by(signing_request_id=request_id, organization_id=organization_id)
           .order_by(EstimateApprovalRequest.id.desc()).first())
    if row is not None:
        return redirect(url_for("estimates.view_version", id=row.estimate_id, version_id=row.estimate_version_id))
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/void", methods=["POST"])
def void(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        void_signing_request(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            reason=request.form.get("void_reason", ""),
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _withdraw_return(request_id, organization_id)
    session.pop("signing_invitation_url", None)
    session.pop("signing_invitation_request_id", None)
    flash("Signing request voided. The invitation can no longer be used.", "success")
    return _withdraw_return(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/countersign", methods=["POST"])
def countersign(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        countersign_and_execute(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    flash("Countersigned. Executed PDF is retained.", "success")
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/execute", methods=["POST"])
def execute(request_id):
    organization_id = _organization_id()
    actor_kind, actor_user_id, actor_identifier = _actor()
    try:
        execute_signed_request(
            request_id,
            organization_id=organization_id,
            actor_kind=actor_kind,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
        )
    except SigningServiceError as exc:
        _flash_error(exc.code)
        return _redirect_for_request(request_id, organization_id)
    flash("Executed PDF is retained.", "success")
    return _redirect_for_request(request_id, organization_id)


@signing_office_bp.route("/signing-requests/<int:request_id>/executed/view", methods=["GET"])
def view_executed(request_id):
    """Open the executed (signed) PDF in the browser, so the office can see what was signed."""
    return download_executed(request_id, inline=True)


@signing_office_bp.route("/signing-requests/<int:request_id>/executed", methods=["GET"])
def download_executed(request_id, inline=False):
    organization_id = _organization_id()
    try:
        overlay_probe = get_signing_request(request_id, organization_id)
    except SigningServiceError:
        abort(404)
    try:
        pdf = retrieve_executed_artifact_bytes(request_id, organization_id)
    except SigningServiceError as exc:
        if exc.code in (BLOCK_ARTIFACT_NOT_RETAINED, BLOCK_ARTIFACT_SHA_MISMATCH):
            _flash_error(exc.code)
            return _redirect_for_request(request_id, organization_id)
        abort(404)
    filename = f"{overlay_probe.request_number}-executed.pdf"
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
