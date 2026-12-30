"""FG-033 SIGN-B/C public customer signing ceremony.

Narrow /sign/* exemption. No office chrome. No customer account.
SIGN-B: SENT → SIGNED. SIGN-C: decline, EXECUTED confirmation, executed PDF download.
"""

from __future__ import annotations

from flask import (
    Blueprint,
    Response,
    redirect,
    render_template,
    request,
)

from app import db
from app.models.project_contract import GeneratedProjectContract
from app.models.organization import Organization
from app.models.project import Project
from app.models.user import User
from app.models.signing import (
    AUTHORITY_SYNTHETIC_UAT,
    DOCUMENT_FAMILY_CHANGE_ORDER,
    DOCUMENT_FAMILY_CONTRACT,
    STATUS_EXECUTED,
    STATUS_SIGNED,
)
from app.project_controls.repository import get_change_order
from app.services.quotation_signing import StartDateRequired
from app.services.signing import (
    BLOCK_ARTIFACT_NOT_RETAINED,
    BLOCK_ARTIFACT_SHA_MISMATCH,
    BLOCK_CONFIRMED_NAME_REQUIRED,
    BLOCK_CONSENT_NOT_ACCEPTED,
    BLOCK_CONTRACT_PDF_NOT_AVAILABLE,
    BLOCK_REQUEST_TERMINAL,
    BLOCK_TOKEN_CONSUMED,
    BLOCK_TOKEN_EXPIRED,
    BLOCK_TOKEN_INVALID,
    BLOCK_TOKEN_RATE_LIMITED,
    PDF_MEDIA_TYPE,
    SigningServiceError,
    accept_and_sign,
    decline_signing_request,
    executed_pdf_bytes_for_customer,
    frozen_pdf_bytes_for_customer,
    record_customer_viewed,
    resolve_customer_access,
)

sign_bp = Blueprint("sign", __name__, url_prefix="/sign")


@sign_bp.after_request
def protect_signing_response(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _client_ip():
    # PP-2 (29 Oct 2026): the address the hosting proxy vouches for, never a sender-written X-Forwarded-For.
    from app.services.client_ip import request_client_ip

    return request_client_ip() or "unknown"


def _user_agent():
    return request.headers.get("User-Agent", "")


def _human_date(value):
    if value is None:
        return ""
    return value.strftime("%B %d, %Y").replace(" 0", " ")


def _countersigner_name(signing_request):
    user_id = signing_request.countersigned_by_user_id
    if user_id:
        user = db.session.get(User, user_id)
        name = (user.display_name if user is not None else "") or ""
        if name.strip():
            return name.strip()
    return (signing_request.countersigned_by_identifier or "").strip()


def _ceremony_context(access):
    signing_request = access.request
    organization = db.session.get(Organization, signing_request.organization_id)
    project = db.session.get(Project, signing_request.project_id) if signing_request.project_id else None
    document_title = signing_request.request_number
    family_label = "Contract"
    if signing_request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        family_label = "Change Order"
        change_order = get_change_order(
            signing_request.source_record_id,
            organization_id=signing_request.organization_id,
        )
        if change_order is not None:
            document_title = change_order.title or document_title
    elif signing_request.document_family == DOCUMENT_FAMILY_CONTRACT:
        contract = db.session.get(GeneratedProjectContract, signing_request.source_record_id)
        if contract is not None and (contract.contract_number or "").strip():
            document_title = contract.contract_number
    elif signing_request.document_family == "QUOTATION":
        from app.services.quotation_signing import document_title as quotation_title

        family_label = "Quotation"
        document_title = quotation_title(signing_request)
    elif signing_request.document_family == "INTERNAL_APPROVAL":
        # Internal approval (3 Nov 2026): only the frozen document's own title; nothing else of the project.
        from app.services.internal_approval import document_title as internal_title

        family_label = "Internal approval"
        document_title = internal_title(signing_request)
    customer_name = (access.participant.confirmed_signer_name or "").strip()
    if not customer_name:
        customer_name = (access.participant.invited_name or "").strip()
    return {
        "signing_request": signing_request,
        "participant": access.participant,
        "organization": organization,
        "project": project,
        "document_title": document_title,
        "family_label": family_label,
        "consent": signing_request.consent_version,
        "customer_signer_name": customer_name,
        "needs_start_date": signing_request.document_family == "QUOTATION",
        "today_iso": __import__("datetime").date.today().isoformat(),
        "start_error": None,
        "typed_start": "",
        "countersigner_name": _countersigner_name(signing_request),
        "customer_signed_on": _human_date(access.participant.signed_at),
        "countersigned_on": _human_date(signing_request.countersigned_at),
        "is_change_order_pdf": (
            signing_request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER
            and signing_request.frozen_artifact.media_type == PDF_MEDIA_TYPE
        ),
        "has_frozen_pdf": (
            signing_request.frozen_artifact is not None
            and signing_request.frozen_artifact.media_type == PDF_MEDIA_TYPE
        ),
        "is_synthetic": signing_request.authority_class == AUTHORITY_SYNTHETIC_UAT,
        "completed": signing_request.status in (STATUS_SIGNED, STATUS_EXECUTED),
        "executed": signing_request.status == STATUS_EXECUTED,
        "credential": None,
    }


def _fail_closed(code: str, *, status_code=None):
    status = status_code
    if status is None:
        if code == BLOCK_TOKEN_RATE_LIMITED:
            status = 429
        elif code == BLOCK_TOKEN_EXPIRED:
            status = 410
        elif code == BLOCK_TOKEN_CONSUMED:
            status = 409
        elif code == BLOCK_CONTRACT_PDF_NOT_AVAILABLE:
            status = 409
        else:
            status = 404
    return (
        render_template(
            "signing/unavailable.html",
            code=code,
            rate_limited=code == BLOCK_TOKEN_RATE_LIMITED,
            document_unavailable=code in _DOCUMENT_UNAVAILABLE_CODES,
        ),
        status,
    )


# The stored document is missing or failed its SHA-256 check: the link itself may be fine.
_DOCUMENT_UNAVAILABLE_CODES = frozenset({BLOCK_ARTIFACT_NOT_RETAINED, BLOCK_ARTIFACT_SHA_MISMATCH})


@sign_bp.route("/<credential>", methods=["GET"])
def ceremony(credential):
    try:
        access = resolve_customer_access(
            credential,
            client_ip=_client_ip(),
            user_agent=_user_agent(),
            allow_completed=True,
            allow_superseding=True,
        )
    except SigningServiceError as exc:
        return _fail_closed(exc.code)
    from app.services.signing import active_signing_redirect_path, parse_signing_credential

    try:
        presented_key, _ = parse_signing_credential(credential)
    except SigningServiceError:
        presented_key = ""
    if access.lookup_key and presented_key and access.lookup_key != presented_key:
        target = active_signing_redirect_path(access.request, access.participant)
        if target:
            return redirect(target, code=302)
    if access.request.status not in (STATUS_SIGNED, STATUS_EXECUTED):
        record_customer_viewed(access)
    context = _ceremony_context(access)
    context["credential"] = credential
    return render_template("signing/ceremony.html", **context)


@sign_bp.route("/<credential>/document", methods=["GET"])
def document(credential):
    try:
        access = resolve_customer_access(
            credential,
            client_ip=_client_ip(),
            user_agent=_user_agent(),
            allow_completed=True,
        )
        pdf = frozen_pdf_bytes_for_customer(access)
    except SigningServiceError as exc:
        return _fail_closed(exc.code)
    filename = f"{access.request.request_number}.pdf"
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@sign_bp.route("/<credential>/executed", methods=["GET"])
def executed(credential):
    try:
        access = resolve_customer_access(
            credential,
            client_ip=_client_ip(),
            user_agent=_user_agent(),
            allow_completed=True,
        )
        pdf = executed_pdf_bytes_for_customer(access)
    except SigningServiceError as exc:
        return _fail_closed(exc.code)
    filename = f"{access.request.request_number}-executed.pdf"
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@sign_bp.route("/<credential>/sign", methods=["POST"])
def sign_accept(credential):
    consent_accepted = (request.form.get("consent_accepted") or "") == "yes"
    confirmed_name = request.form.get("confirmed_signer_name") or ""
    typed_start = request.form.get("requested_start_date") or ""
    try:
        signing_request = accept_and_sign(
            credential,
            confirmed_signer_name=confirmed_name,
            consent_accepted=consent_accepted,
            client_ip=_client_ip(),
            user_agent=_user_agent(),
            requested_start=typed_start,
        )
    except StartDateRequired as exc:
        try:
            access = resolve_customer_access(credential, client_ip=_client_ip(), user_agent=_user_agent(),
                                             allow_completed=False)
        except SigningServiceError as inner:
            return _fail_closed(inner.code)
        context = _ceremony_context(access)
        context["credential"] = credential
        context["typed_name"] = confirmed_name
        context["start_error"] = str(exc)
        context["typed_start"] = typed_start
        return render_template("signing/ceremony.html", **context), 400
    except SigningServiceError as exc:
        if exc.code in (BLOCK_CONSENT_NOT_ACCEPTED, BLOCK_CONFIRMED_NAME_REQUIRED):
            try:
                access = resolve_customer_access(
                    credential,
                    client_ip=_client_ip(),
                    user_agent=_user_agent(),
                    allow_completed=False,
                )
            except SigningServiceError as inner:
                return _fail_closed(inner.code)
            context = _ceremony_context(access)
            context["credential"] = credential
            context["typed_name"] = confirmed_name
            context["typed_start"] = typed_start
            context["error_code"] = exc.code
            return render_template("signing/ceremony.html", **context), 400
        return _fail_closed(exc.code)
    access = resolve_customer_access(
        credential,
        client_ip=_client_ip(),
        user_agent=_user_agent(),
        allow_completed=True,
    )
    context = _ceremony_context(access)
    context["credential"] = credential
    context["just_signed"] = True
    _ = signing_request
    return render_template("signing/ceremony.html", **context)


@sign_bp.route("/<credential>/decline", methods=["POST"])
def decline(credential):
    try:
        decline_signing_request(
            credential,
            client_ip=_client_ip(),
            user_agent=_user_agent(),
        )
    except SigningServiceError as exc:
        return _fail_closed(exc.code)
    return (
        render_template(
            "signing/unavailable.html",
            code="DECLINED",
            rate_limited=False,
            declined=True,
        ),
        200,
    )
