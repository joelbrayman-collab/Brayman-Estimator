"""FG-034 MAIL-B: Native Signing consumes the shared transactional-email engine.

Does not own tokens, ceremony, or SigningRequest status. SENT remains
invitation-issued. TransactionalMessage is delivery authority.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from app import db
from app.models.organization import Organization
from app.models.project import Project
from app.models.project_contract import GeneratedProjectContract
from app.models.signing import (
    DOCUMENT_FAMILY_CHANGE_ORDER,
    DOCUMENT_FAMILY_CONTRACT,
    ROLE_CUSTOMER,
    link_signer,
    SigningRequest,
)
from app.models.transactional_message import (
    STATUS_ACCEPTED,
    STATUS_FAILED,
    STATUS_FAILED_CONFIG,
    STATUS_LOCAL_CAPTURED,
    STATUS_SKIPPED_ALLOWLIST,
    TEMPLATE_SIGNING_ALERT,
    TEMPLATE_SIGNING_COMPLETE,
    TEMPLATE_SIGNING_INVITATION,
    TEMPLATE_SIGNING_RESEND,
    TransactionalMessage,
)
from app.presentation.contractor_copy import (
    EMAIL_ACCEPTED_FOR_DELIVERY,
    EMAIL_CAPTURED_FOR_TESTING,
    EMAIL_CONFIGURATION_MISSING,
    EMAIL_NOT_SENT,
)
from app.project_controls.repository import get_change_order
from app.services.transactional_email import (
    TransactionalEmailError,
    public_base_url,
    send_transactional_message,
)

RELATED_SIGNING_REQUEST = "signing_request"


def public_signing_url(path: str) -> str:
    base = public_base_url()
    return f"{base}{path}" if base else path


def office_email_delivery_label(status: Optional[str]) -> str:
    if status == STATUS_LOCAL_CAPTURED:
        return EMAIL_CAPTURED_FOR_TESTING
    if status == STATUS_ACCEPTED:
        return EMAIL_ACCEPTED_FOR_DELIVERY
    if status == STATUS_FAILED_CONFIG:
        return EMAIL_CONFIGURATION_MISSING
    if status in {STATUS_FAILED, STATUS_SKIPPED_ALLOWLIST}:
        return EMAIL_NOT_SENT
    return EMAIL_NOT_SENT


_FAILURE_REASONS = {
    "ALLOWLIST": "this address is not on the approved sending list",
    "POSTMARK_CONFIG": "the mail service is not set up",
    "SMTP_CONFIG": "the mail service is not set up",
    "TRANSPORT_ERROR": "the mail service could not be reached",
    "POSTMARK_TRANSPORT": "the mail service could not be reached",
    "SMTP_TRANSPORT": "the mail server could not be reached or did not accept the message",
    "SMTP_REFUSED": "the mail server refused one or more of the addresses",
}


# What the mail service's own error numbers mean (office staff only; never shown to customers).
_MAIL_SERVICE_CODES = {
    "300": "the email address is not valid",
    "400": "the sending address is not set up with the mail service",
    "401": "the sending address has not been confirmed with the mail service",
    "405": "the mail service account is not allowed to send right now",
    "406": "this address is blocked at the mail service after an earlier bounce or spam complaint",
}


def delivery_failure_reason(row) -> str:
    """Plain reason a message was not sent, from its error code (empty when delivered or unknown)."""
    code = (getattr(row, "error_code", "") or "").strip()
    if code in _FAILURE_REASONS:
        return _FAILURE_REASONS[code]
    if code.startswith("POSTMARK_"):
        number = code.replace("POSTMARK_HTTP_", "").replace("POSTMARK_", "")
        meaning = _MAIL_SERVICE_CODES.get(number)
        base = "the mail service refused it"
        if number.isdigit():
            return f"{base}, code {number}" + (f": {meaning}" if meaning else "")
        return base
    return ""  # never show a raw provider code to the office


def message_was_delivered(row) -> bool:
    return row is not None and row.status in {STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED}


def latest_signing_message(request_id: int) -> Optional[TransactionalMessage]:
    return (
        TransactionalMessage.query.filter_by(
            related_type=RELATED_SIGNING_REQUEST,
            related_id=str(request_id),
        )
        .order_by(TransactionalMessage.id.desc())
        .first()
    )


def office_delivery_label_for_request(request: Optional[SigningRequest]) -> Optional[str]:
    if request is None:
        return None
    row = latest_signing_message(request.id)
    if row is None:
        if request.status in {"SENT", "EXECUTED"}:
            return EMAIL_NOT_SENT
        return None
    label = office_email_delivery_label(row.status)
    reason = delivery_failure_reason(row) if label == EMAIL_NOT_SENT else ""
    return f"{label} ({reason})" if reason else label


def _organization_name(organization_id: str) -> str:
    org = db.session.get(Organization, organization_id)
    if org is None:
        return "CalibraytAI"
    return (org.display_name or org.legal_name or "CalibraytAI").strip() or "CalibraytAI"


def _is_financial_summary_approval(request: SigningRequest) -> bool:
    """The owner's approval of an estimate emailed for approval (Email <owner> for approval, 22 Dec 2026): an internal
    approval of the Internal Project Financial Summary that the estimate-approval flow opened. Every other internal
    approval keeps its own wording and carries no attachment."""
    if request.document_family != "INTERNAL_APPROVAL":
        return False
    from app.models.estimate_approval_request import EstimateApprovalRequest
    from app.models.internal_summary import DOCUMENT_TYPE_FINANCIAL_SUMMARY, InternalSummaryRevision

    revision = db.session.get(InternalSummaryRevision, request.source_record_id)
    if revision is None or revision.document_type != DOCUMENT_TYPE_FINANCIAL_SUMMARY:
        return False
    from flask import g, has_app_context

    if has_app_context() and getattr(g, "estimate_approval_email", False):  # the invitation going out right now
        return True
    return EstimateApprovalRequest.query.filter_by(signing_request_id=request.id).first() is not None  # a resend


def _document_kind(request: SigningRequest) -> str:
    if request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        return "Change Order"
    if request.document_family == DOCUMENT_FAMILY_CONTRACT:
        return "Contract"
    if request.document_family == "INTERNAL_APPROVAL":
        if _is_financial_summary_approval(request):
            return "project estimate approval package"
        return "document for internal approval"
    if request.document_family == "QUOTATION":
        return "Quotation"
    return "document"


def _document_label(request: SigningRequest) -> str:
    if request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        change_order = get_change_order(
            request.source_record_id,
            organization_id=request.organization_id,
        )
        if change_order is not None and (change_order.number or "").strip():
            return change_order.number
        if change_order is not None and (change_order.title or "").strip():
            return change_order.title
    if request.document_family == DOCUMENT_FAMILY_CONTRACT:
        contract = db.session.get(GeneratedProjectContract, request.source_record_id)
        if contract is not None and (getattr(contract, "contract_number", None) or "").strip():
            return contract.contract_number
    if request.document_family == "INTERNAL_APPROVAL":
        from app.services.internal_approval import document_title

        return document_title(request)
    if request.document_family == "QUOTATION":
        from app.services.quotation_signing import document_title as quotation_title

        return quotation_title(request)
    project = db.session.get(Project, request.project_id)
    if project is not None and (project.name or "").strip():
        return project.name
    return request.request_number


def _expires_display(request: SigningRequest) -> str:
    expires_at = request.expires_at
    if not isinstance(expires_at, datetime):
        return ""
    from app.services.local_time import format_local

    return format_local(expires_at)


def _context_variables(request: SigningRequest, *, invitation_url: Optional[str] = None) -> dict:
    project = db.session.get(Project, request.project_id)
    signer = link_signer(request)  # the customer, or an internal approval's approver
    variables = {
        "organization_id": request.organization_id,
        "organization_name": _organization_name(request.organization_id),
        "request_number": request.request_number,
        "document_kind": _document_kind(request),
        "document_label": _document_label(request),
        "expires_display": _expires_display(request),
        # CaliSIGN email (28 Oct 2026): the project and who it is for, and where the approved images are served.
        "project_name": (project.name or "").strip() if project is not None else "",
        "signer_name": (signer.invited_name or "").strip() if signer is not None else "",
        "asset_base": public_signing_url("/static/branding/"),
    }
    if invitation_url:
        variables["invitation_url"] = invitation_url
    return variables


def _customer_email(request: SigningRequest) -> Optional[str]:
    participant = link_signer(request)
    if participant is not None:
        email = (participant.invited_email or "").strip().lower()
        return email or None
    return None


def _project_pl_attachment(request: SigningRequest, variables: dict) -> tuple:
    """Joel (22 Dec 2026): every estimate emailed to the owner for approval carries the project P&L, so they see
    exactly what they are approving. The P&L is the frozen Internal Project Financial Summary PDF."""
    if not _is_financial_summary_approval(request):
        return ()
    try:
        from app.services import internal_approval as IA
        from app.models.internal_summary import InternalSummaryRevision
        from app.services.signing import retrieve_frozen_artifact_bytes
        from app.services.transactional_email import EmailAttachment

        revision = db.session.get(InternalSummaryRevision, request.source_record_id)
        artifact = IA.frozen_artifact(revision)
        data = retrieve_frozen_artifact_bytes(artifact) if artifact is not None else b""
        if not data or len(data) > _MAX_EMAIL_ATTACHMENT_BYTES:
            return ()
        project = db.session.get(Project, request.project_id)
        name = "".join(ch for ch in (project.name if project is not None else "Project") if ch.isalnum() or ch in " ._-").strip()
        filename = f"{name} - Project P&L {revision.label}.pdf"
        variables["has_attachment"] = True
        variables["attached_filename"] = filename
        variables["attachment_kind"] = "project P&L"
        return (EmailAttachment(filename=filename, content=data, content_type="application/pdf"),)
    except Exception:  # noqa: BLE001 - the link still goes; the P&L is also behind it
        return ()


def send_signing_invitation_message(
    request: SigningRequest,
    path: str,
    *,
    template_id: str,
) -> Optional[TransactionalMessage]:
    if template_id not in {TEMPLATE_SIGNING_INVITATION, TEMPLATE_SIGNING_RESEND}:
        raise TransactionalEmailError("Unsupported signing invitation template.")
    recipient = _customer_email(request)
    if not recipient:
        return None
    variables = _context_variables(request, invitation_url=public_signing_url(path))
    attachments = _project_pl_attachment(request, variables)
    try:
        return send_transactional_message(
            template_id,
            recipient,
            variables=variables,
            related_type=RELATED_SIGNING_REQUEST,
            related_id=request.id,
            attachments=attachments,
        )
    except Exception:
        return None


def _own_office_addresses(organization_id: str) -> list[str]:
    """A company other than ORG-001: its own Instance Owner and System Administrators, nobody else."""
    from app.models.organization import Organization
    from app.models.user import User, UserMembership

    org = db.session.get(Organization, organization_id)
    out: list[str] = []
    if org is None:
        return out
    ids = set()
    if org.instance_owner_membership_id:
        ids.add(org.instance_owner_membership_id)
    try:
        from app.services.people_access import _admin_membership_ids

        ids |= set(_admin_membership_ids(organization_id))
    except Exception:  # noqa: BLE001 - the owner still gets it
        pass
    for m in UserMembership.query.filter(UserMembership.id.in_(ids), UserMembership.organization_id == organization_id,
                                         UserMembership.is_active.is_(True)).all():
        u = db.session.get(User, m.user_id)
        if u is not None and u.is_active and "@" in (u.email or "") and u.email.lower() not in out:
            out.append(u.email.lower())
    return out


def signing_alert_recipients(organization_id=None) -> list[str]:
    """Who the office alert goes to: CO_SIGNING_ALERT_EMAILS if set, always with the change-order reviewer (Ben) and the
    company's document-copy list (OUTGOING_DOCUMENT_CC: Joel and Ben), so both get it without any new setting."""
    import os

    from flask import current_app

    from app.services.change_order_review import resolve_reviewer
    from app.services.transactional_email import _is_brayman_scope

    if not _is_brayman_scope(organization_id):
        return _own_office_addresses(str(organization_id))

    raw = [
        str(current_app.config.get("CO_SIGNING_ALERT_EMAILS") or os.environ.get("CO_SIGNING_ALERT_EMAILS") or ""),
        str(current_app.config.get("OUTGOING_DOCUMENT_CC") or os.environ.get("OUTGOING_DOCUMENT_CC") or ""),
    ]
    try:
        reviewer, _name = resolve_reviewer()
    except Exception:  # noqa: BLE001 - the alert still goes to the rest
        reviewer = None
    if reviewer:
        raw.append(reviewer)
    seen: list[str] = []
    for chunk in raw:
        for part in chunk.replace(";", ",").split(","):
            addr = part.strip().lower()
            if "@" in addr and addr not in seen:
                seen.append(addr)
    return seen


def send_signing_alert(request: SigningRequest, outcome: str) -> list[TransactionalMessage]:
    """Tell the office, by email, when a customer signs or declines. Never raises: signing itself is already saved."""
    from flask import url_for

    if request.document_family not in ("CHANGE_ORDER", "CONTRACT"):
        return []
    sent: list[TransactionalMessage] = []
    try:
        variables = _context_variables(request)
        variables["outcome"] = outcome
        variables["needs_countersignature"] = bool(request.countersign_required) and outcome == "signed"
        try:
            if request.document_family == "CHANGE_ORDER":
                path = url_for("project_controls.view_change_order", id=request.source_record_id)
            else:
                path = url_for("projects.review_contract", id=request.project_id)
            variables["record_url"] = public_signing_url(path)
        except Exception:  # noqa: BLE001 - no link beats no alert
            variables["record_url"] = ""
        for recipient in signing_alert_recipients(request.organization_id):
            try:
                row = send_transactional_message(
                    TEMPLATE_SIGNING_ALERT,
                    recipient,
                    variables=variables,
                    related_type=RELATED_SIGNING_REQUEST,
                    related_id=request.id,
                )
                if row is not None:
                    sent.append(row)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        return sent
    return sent


_MAX_EMAIL_ATTACHMENT_BYTES = 7 * 1024 * 1024


def send_signing_complete_message(request: SigningRequest) -> Optional[TransactionalMessage]:
    recipient = _customer_email(request)
    if not recipient:
        return None
    from app.services.transactional_email import EmailAttachment, STATUS_FAILED

    variables = _context_variables(request)
    attachments = ()
    try:
        from app.services.signing import retrieve_executed_artifact_bytes
        from app.services.signing_executed_pdf import stamp_executed_pdf_copy

        pdf_bytes = retrieve_executed_artifact_bytes(request.id, request.organization_id)
        if pdf_bytes:
            pdf_bytes = stamp_executed_pdf_copy(pdf_bytes, request)
        if pdf_bytes and len(pdf_bytes) <= _MAX_EMAIL_ATTACHMENT_BYTES:
            safe_num = (request.request_number or f"SIGN-{request.id}").strip()
            filename = f"{safe_num}-executed.pdf"
            attachments = (EmailAttachment(filename=filename, content=pdf_bytes, content_type="application/pdf"),)
            variables["has_attachment"] = True
            variables["attached_filename"] = filename
    except Exception:  # noqa: BLE001 - still send confirmation if artifact unavailable in test stub
        attachments = ()
    try:
        result = send_transactional_message(
            TEMPLATE_SIGNING_COMPLETE,
            recipient,
            variables=variables,
            related_type=RELATED_SIGNING_REQUEST,
            related_id=request.id,
            attachments=attachments,
        )
        if attachments and (
            result is None or (result.status == STATUS_FAILED and result.error_code != "SMTP_REFUSED")
        ):
            fallback_vars = dict(variables)
            fallback_vars["has_attachment"] = False
            fallback_vars.pop("attached_filename", None)
            return send_transactional_message(
                TEMPLATE_SIGNING_COMPLETE,
                recipient,
                variables=fallback_vars,
                related_type=RELATED_SIGNING_REQUEST,
                related_id=request.id,
            )
        return result
    except Exception:
        return None
