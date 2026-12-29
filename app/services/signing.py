"""FG-033 Native Signing request engine.

SIGN-A: freeze + CREATED → APPROVED_FOR_SIGNATURE.
SIGN-B: invitation token + SENT → SIGNED.
SIGN-C: countersign + executed PDF custody + VOID / EXPIRE / DECLINE / RESEND.
SIGN-D: Change Order office/Hub overlay. No schema change.
SIGN-E: Family 05 convert-once DOCX → PDF + contract ceremony on the same engine.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from typing import NamedTuple, Optional

from flask import current_app

from app import db
from app.models.legal_content import LegalContentJurisdictionPackage
from app.models.project_contract import GeneratedProjectContract
from app.models.signing import (
    ACCESS_FAIL,
    ACCESS_RATE_LIMITED,
    ACCESS_SUCCESS,
    ACTOR_AI,
    ACTOR_AUTOMATION,
    ACTOR_HUMAN,
    ACTOR_SIGNER,
    ACTOR_SYSTEM,
    AUTHORITY_PRODUCTION,
    AUTHORITY_SYNTHETIC_UAT,
    CONSENT_SYNTHETIC_UAT_BODY,
    CONSENT_SYNTHETIC_UAT_CODE,
    DOCUMENT_FAMILY_CHANGE_ORDER,
    DOCUMENT_FAMILY_CONTRACT,
    EVENT_APPROVED_FOR_SIGNATURE,
    EVENT_CONSENT_ACCEPTED,
    EVENT_COUNTERSIGNED,
    EVENT_DECLINED,
    EVENT_EXECUTED,
    EVENT_EXPIRED,
    EVENT_REQUEST_CREATED,
    EVENT_RESENT,
    EVENT_SENT,
    EVENT_SIGNED,
    EVENT_VIEWED,
    EVENT_VOIDED,
    DOCUMENT_FAMILY_INTERNAL_APPROVAL,
    DOCUMENT_FAMILY_QUOTATION,
    LINK_SIGNER_ROLES,
    ROLE_CUSTOMER,
    ROLE_ORGANIZATION_COUNTERSIGN,
    SIGNING_AUTHORITY_CLASSES,
    STATUS_APPROVED_FOR_SIGNATURE,
    STATUS_CREATED,
    STATUS_DECLINED,
    STATUS_EXECUTED,
    STATUS_EXPIRED,
    STATUS_SENT,
    STATUS_SIGNED,
    STATUS_VOIDED,
    SigningConsentVersion,
    SigningEvent,
    SigningExecutedArtifact,
    SigningFrozenArtifact,
    SigningParticipant,
    SigningRequest,
    SigningTokenAccessAttempt,
)
from app.models.project import Project
from app.models.user import User, UserMembership
from app.project_controls.models import ChangeOrder
from app.project_controls.pdf import generate_change_order_pdf
from app.project_controls.repository import get_change_order
from app.services.contract_artifact_storage import read_retained_docx
from app.services.family_05_master import FAMILY_05_MASTER_SHA256
from app.services.brayman_v1_contract_presentation import (
    BRAYMAN_V1_PRESENTATION_MEDIA_TYPE,
    BRAYMAN_V1_PRESENTATION_SHA256,
)
from app.services.signing_artifact_storage import (
    SigningArtifactStorageError,
    read_retained_bytes,
    sha256_hex,
    store_immutable_bytes,
)
from app.services.signing_docx_pdf import DocxPdfConversionError, convert_docx_to_pdf
from app.services.signing_executed_pdf import assemble_executed_pdf
from app.services.signing_mail import (
    office_delivery_label_for_request,
    send_signing_alert,
    send_signing_complete_message,
    send_signing_invitation_message,
)
from app.models.transactional_message import TEMPLATE_SIGNING_INVITATION, TEMPLATE_SIGNING_RESEND

PROTECTED_ESTIMATE_NUMBER = "EST-2026-0019"
DEFAULT_INVITATION_DAYS = 7
# Joel, 17 Dec 2026: a change order is open for 14 days (contracts and approvals stay at 7).
CHANGE_ORDER_INVITATION_DAYS = 14
PDF_MEDIA_TYPE = "application/pdf"
ORG_COUNTERSIGN_NAME = "Brayman Construction Inc. countersign (foundation)"
ORG_COUNTERSIGN_EMAIL = "signing-countersign@brayman.invalid"

BLOCK_HUMAN_ACTOR_REQUIRED = "HUMAN_ACTOR_REQUIRED"
BLOCK_AI_CANNOT_CREATE = "AI_CANNOT_CREATE"
BLOCK_AI_CANNOT_APPROVE = "AI_CANNOT_APPROVE"
BLOCK_MEMBERSHIP_REQUIRED = "MEMBERSHIP_REQUIRED"
BLOCK_ORGANIZATION_MISMATCH = "ORGANIZATION_MISMATCH"
BLOCK_SOURCE_NOT_FOUND = "SOURCE_NOT_FOUND"
BLOCK_CHANGE_ORDER_NOT_APPROVED = "CHANGE_ORDER_NOT_APPROVED"
BLOCK_CONTRACT_NOT_GENERATED = "CONTRACT_NOT_GENERATED"
BLOCK_SNAPSHOT_MISSING = "SNAPSHOT_MISSING"
BLOCK_PRESENTATION_MASTER_SHA_MISMATCH = "PRESENTATION_MASTER_SHA_MISMATCH"
BLOCK_CONTRACT_ARTIFACT_MISSING = "CONTRACT_ARTIFACT_MISSING"
BLOCK_SIGNER_NAME_REQUIRED = "SIGNER_NAME_REQUIRED"
BLOCK_SIGNER_EMAIL_REQUIRED = "SIGNER_EMAIL_REQUIRED"
BLOCK_CONSENT_VERSION_REQUIRED = "CONSENT_VERSION_REQUIRED"
BLOCK_CONSENT_AUTHORITY_MISMATCH = "CONSENT_AUTHORITY_MISMATCH"
BLOCK_CONSENT_NOT_OWNED = "CONSENT_NOT_OWNED_BY_COMPANY"  # V2 M1: this wording belongs to another company
BLOCK_ARTIFACT_SHA_MISMATCH = "ARTIFACT_SHA_MISMATCH"
BLOCK_ARTIFACT_NOT_RETAINED = "ARTIFACT_NOT_RETAINED"
BLOCK_EXPIRY_REQUIRED = "EXPIRY_REQUIRED"
BLOCK_COUNTERSIGN_FLAG_REQUIRED = "COUNTERSIGN_FLAG_REQUIRED"
BLOCK_AUTHORITY_CLASS_REQUIRED = "AUTHORITY_CLASS_REQUIRED"
BLOCK_AUTHORITY_CLASS_INVALID = "AUTHORITY_CLASS_INVALID"
BLOCK_AUTHORITY_CLASS_MISMATCH = "AUTHORITY_CLASS_MISMATCH"
BLOCK_DOCUMENT_FAMILY_INVALID = "DOCUMENT_FAMILY_INVALID"
BLOCK_REQUEST_NOT_FOUND = "REQUEST_NOT_FOUND"
BLOCK_REQUEST_NOT_CREATED = "REQUEST_NOT_CREATED"
BLOCK_PROTECTED_COMMERCIAL_RECORD = "PROTECTED_COMMERCIAL_RECORD"
BLOCK_USER_NOT_FOUND = "USER_NOT_FOUND"
BLOCK_REQUEST_NOT_APPROVED = "REQUEST_NOT_APPROVED"
BLOCK_REQUEST_NOT_SENT = "REQUEST_NOT_SENT"
BLOCK_ACTIVE_SIGNING_REQUEST = "ACTIVE_SIGNING_REQUEST"
BLOCK_TOKEN_INVALID = "TOKEN_INVALID"
BLOCK_TOKEN_EXPIRED = "TOKEN_EXPIRED"
BLOCK_TOKEN_CONSUMED = "TOKEN_CONSUMED"
BLOCK_TOKEN_RATE_LIMITED = "TOKEN_RATE_LIMITED"
BLOCK_CONSENT_NOT_ACCEPTED = "CONSENT_NOT_ACCEPTED"
BLOCK_CONFIRMED_NAME_REQUIRED = "CONFIRMED_NAME_REQUIRED"
BLOCK_CONTRACT_PDF_NOT_AVAILABLE = "CONTRACT_PDF_NOT_AVAILABLE"
BLOCK_NO_ACTIVE_PRODUCTION_PACKAGE = "NO_ACTIVE_PRODUCTION_PACKAGE"
BLOCK_CONVERTER_UNAVAILABLE = "CONVERTER_UNAVAILABLE"
BLOCK_CONVERSION_FAILED = "CONVERSION_FAILED"
BLOCK_CONVERSION_EMPTY = "CONVERSION_EMPTY"
BLOCK_CONVERSION_NOT_PDF = "CONVERSION_NOT_PDF"
BLOCK_REQUEST_TERMINAL = "REQUEST_TERMINAL"
BLOCK_AI_CANNOT_COUNTERSIGN = "AI_CANNOT_COUNTERSIGN"
BLOCK_REQUEST_NOT_SIGNED = "REQUEST_NOT_SIGNED"
BLOCK_COUNTERSIGN_NOT_REQUIRED = "COUNTERSIGN_NOT_REQUIRED"
BLOCK_COUNTERSIGN_REQUIRED = "COUNTERSIGN_REQUIRED"
BLOCK_CUSTOMER_SIGNATURE_MISSING = "CUSTOMER_SIGNATURE_MISSING"
BLOCK_VOID_REASON_REQUIRED = "VOID_REASON_REQUIRED"
BLOCK_REQUEST_NOT_ELIGIBLE = "REQUEST_NOT_ELIGIBLE"
BLOCK_EXECUTED_ARTIFACT_MISSING = "EXECUTED_ARTIFACT_MISSING"
BLOCK_EXECUTED_ARTIFACT_FAILED = "EXECUTED_ARTIFACT_FAILED"
BLOCK_ALREADY_EXECUTED = "ALREADY_EXECUTED"

DEFAULT_TOKEN_FAIL_LIMIT = 8
DEFAULT_TOKEN_FAIL_WINDOW_SECONDS = 900
_CREDENTIAL_RE = re.compile(r"^([A-Za-z0-9_-]{8,80})\.([A-Za-z0-9_-]{20,200})$")
_TERMINAL_STATUSES = frozenset({STATUS_VOIDED, STATUS_EXPIRED, STATUS_DECLINED})
_ACTIVE_OVERLAY_STATUSES = frozenset(
    {
        STATUS_CREATED,
        STATUS_APPROVED_FOR_SIGNATURE,
        STATUS_SENT,
        STATUS_SIGNED,
        STATUS_EXECUTED,
    }
)
_EXPIRE_ELIGIBLE_STATUSES = frozenset(
    {STATUS_CREATED, STATUS_APPROVED_FOR_SIGNATURE, STATUS_SENT}
)
_VOID_ELIGIBLE_STATUSES = frozenset(
    {
        STATUS_CREATED,
        STATUS_APPROVED_FOR_SIGNATURE,
        STATUS_SENT,
        STATUS_SIGNED,
    }
)
_COMPLETED_STATUSES = frozenset({STATUS_SIGNED, STATUS_EXECUTED})

_AI_OR_AUTOMATION = frozenset({ACTOR_AI, ACTOR_AUTOMATION})
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SigningServiceError(ValueError):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def default_expires_at(*, now: Optional[datetime] = None, days: Optional[int] = None) -> datetime:
    return (now or datetime.utcnow()) + timedelta(days=days if days is not None else DEFAULT_INVITATION_DAYS)


def ensure_synthetic_consent_version() -> SigningConsentVersion:
    row = SigningConsentVersion.query.filter_by(
        version_code=CONSENT_SYNTHETIC_UAT_CODE
    ).first()
    if row is not None:
        return row
    row = SigningConsentVersion(
        version_code=CONSENT_SYNTHETIC_UAT_CODE,
        authority_class=AUTHORITY_SYNTHETIC_UAT,
        body_text=CONSENT_SYNTHETIC_UAT_BODY,
        created_by_identifier="fg033-sign-a-seed",
    )
    db.session.add(row)
    db.session.flush()
    return row


def get_signing_request(request_id: int, organization_id: str) -> SigningRequest:
    request = db.session.get(SigningRequest, request_id)
    if request is None or request.organization_id != organization_id:
        raise SigningServiceError(BLOCK_REQUEST_NOT_FOUND)
    return request


def _read_verified_artifact(storage_key: str, expected_sha256: str, *, label: str) -> bytes:
    """Read a retained signing file and check it against its recorded SHA-256.

    A missing file or one that fails the check is refused with a SigningServiceError
    (so every caller shows its unavailable page or message, never the 500 page), is
    logged for the office, and is never served or re-created.
    """
    try:
        data = read_retained_bytes(storage_key)
    except SigningArtifactStorageError as exc:
        current_app.logger.error("Signing %s file is not retained: %s", label, storage_key)
        raise SigningServiceError(BLOCK_ARTIFACT_NOT_RETAINED) from exc
    if sha256_hex(data) != expected_sha256:
        current_app.logger.error("Signing %s file failed its SHA-256 check: %s", label, storage_key)
        raise SigningServiceError(BLOCK_ARTIFACT_SHA_MISMATCH)
    return data


def retrieve_frozen_artifact_bytes(artifact: SigningFrozenArtifact) -> bytes:
    return _read_verified_artifact(artifact.storage_key, artifact.sha256, label="frozen")


def _require_human(
    actor_kind: str,
    *,
    creating: bool = False,
    ai_block_code: Optional[str] = None,
) -> None:
    kind = (actor_kind or "").strip().upper()
    if kind in _AI_OR_AUTOMATION:
        if ai_block_code:
            raise SigningServiceError(ai_block_code)
        raise SigningServiceError(
            BLOCK_AI_CANNOT_CREATE if creating else BLOCK_AI_CANNOT_APPROVE
        )
    if kind != ACTOR_HUMAN:
        raise SigningServiceError(BLOCK_HUMAN_ACTOR_REQUIRED)


def _require_active_membership(user_id: int, organization_id: str) -> User:
    user = db.session.get(User, user_id)
    if user is None or not user.is_active:
        raise SigningServiceError(BLOCK_USER_NOT_FOUND)
    membership = UserMembership.query.filter_by(
        user_id=user.id,
        organization_id=organization_id,
        is_active=True,
    ).first()
    if membership is None:
        raise SigningServiceError(BLOCK_MEMBERSHIP_REQUIRED)
    return user


def _require_signer(*, invited_name: str, invited_email: str) -> tuple[str, str]:
    name = (invited_name or "").strip()
    email = (invited_email or "").strip().lower()
    if not name:
        raise SigningServiceError(BLOCK_SIGNER_NAME_REQUIRED)
    if not email or not _EMAIL_RE.match(email):
        raise SigningServiceError(BLOCK_SIGNER_EMAIL_REQUIRED)
    return name, email


def _require_countersign_flag(countersign_required) -> bool:
    if countersign_required is None:
        raise SigningServiceError(BLOCK_COUNTERSIGN_FLAG_REQUIRED)
    if isinstance(countersign_required, bool):
        return countersign_required
    raise SigningServiceError(BLOCK_COUNTERSIGN_FLAG_REQUIRED)


def _require_authority_class(authority_class: str) -> str:
    value = (authority_class or "").strip()
    if not value:
        raise SigningServiceError(BLOCK_AUTHORITY_CLASS_REQUIRED)
    if value not in SIGNING_AUTHORITY_CLASSES:
        raise SigningServiceError(BLOCK_AUTHORITY_CLASS_INVALID)
    return value


def _require_expiry(expires_at: Optional[datetime]) -> datetime:
    if expires_at is None:
        raise SigningServiceError(BLOCK_EXPIRY_REQUIRED)
    return expires_at


def legacy_consent_owner_id() -> Optional[str]:
    """Owner recorded on a newly created Brayman-worded consent text: the Brayman organisation when it exists (explicit
    legacy binding; V2 M1), otherwise unowned. Never inferred from "the first organisation"."""
    from app.models.organization import Organization
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    return DEFAULT_ORGANIZATION_ID if db.session.get(Organization, DEFAULT_ORGANIZATION_ID) is not None else None


def consent_usable_by(version: SigningConsentVersion, organization_id: Optional[str]) -> bool:
    """A company may sign only under wording it owns. Platform-owned text (no owner) is the synthetic training wording;
    a legacy unowned production row is Brayman's, so only the Brayman organisation may still use it."""
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    if organization_id is None:
        return True  # caller did not name a company (legacy call); nothing to compare
    if version.organization_id is not None:
        return version.organization_id == organization_id
    if version.authority_class == AUTHORITY_SYNTHETIC_UAT:
        return True
    return organization_id == DEFAULT_ORGANIZATION_ID


def require_consent_usable(version: SigningConsentVersion, organization_id: Optional[str]) -> SigningConsentVersion:
    if not consent_usable_by(version, organization_id):
        raise SigningServiceError(BLOCK_CONSENT_NOT_OWNED)
    return version


def _pin_consent(consent_version_id: Optional[int], authority_class: str,
                 organization_id: Optional[str] = None) -> SigningConsentVersion:
    if consent_version_id is None:
        raise SigningServiceError(BLOCK_CONSENT_VERSION_REQUIRED)
    version = db.session.get(SigningConsentVersion, consent_version_id)
    if version is None:
        raise SigningServiceError(BLOCK_CONSENT_VERSION_REQUIRED)
    if version.authority_class != authority_class:
        raise SigningServiceError(BLOCK_CONSENT_AUTHORITY_MISMATCH)
    if not consent_usable_by(version, organization_id):
        raise SigningServiceError(BLOCK_CONSENT_NOT_OWNED)
    return version


def _suggest_request_number(organization_id: str, year: Optional[int] = None) -> str:
    year = year or datetime.utcnow().year
    prefix = f"SIGN-{year}-"
    pattern = re.compile(rf"^SIGN-{year}-(\d+)$", re.IGNORECASE)
    rows = SigningRequest.query.filter_by(organization_id=organization_id).all()
    highest = 0
    for row in rows:
        match = pattern.match((row.request_number or "").strip())
        if match:
            highest = max(highest, int(match.group(1)))
    return f"{prefix}{highest + 1:04d}"


def _append_event(
    request: SigningRequest,
    *,
    event_type: str,
    actor_kind: str,
    actor_identifier: str,
    artifact_sha256: Optional[str],
) -> SigningEvent:
    event = SigningEvent(
        signing_request_id=request.id,
        event_type=event_type,
        actor_kind=actor_kind,
        actor_identifier=actor_identifier,
        artifact_sha256=artifact_sha256,
        created_at=datetime.utcnow(),
    )
    db.session.add(event)
    db.session.flush()
    return event


def _guard_protected_estimate_number(estimate_number: Optional[str]) -> None:
    if (estimate_number or "").strip() == PROTECTED_ESTIMATE_NUMBER:
        raise SigningServiceError(BLOCK_PROTECTED_COMMERCIAL_RECORD)


def _require_active_production_package_for_production(authority: str) -> None:
    if authority != AUTHORITY_PRODUCTION:
        return
    count = LegalContentJurisdictionPackage.query.filter_by(
        authority_class=AUTHORITY_PRODUCTION,
        library_state="ACTIVE",
    ).count()
    if count == 0:
        raise SigningServiceError(BLOCK_NO_ACTIVE_PRODUCTION_PACKAGE)


def _store_frozen(
    *,
    organization_id: str,
    document_family: str,
    source_record_id: int,
    data: bytes,
    extension: str,
    media_type: str,
    source_docx_sha256: Optional[str] = None,
    presentation_master_sha256: Optional[str] = None,
    presentation_master_filename: Optional[str] = None,
    converter_identity: Optional[str] = None,
    converter_version: Optional[str] = None,
    converted_at: Optional[datetime] = None,
) -> SigningFrozenArtifact:
    storage_key, digest = store_immutable_bytes(
        organization_id,
        data,
        extension=extension,
    )
    artifact = SigningFrozenArtifact(
        organization_id=organization_id,
        document_family=document_family,
        source_record_id=source_record_id,
        media_type=media_type,
        storage_key=storage_key,
        sha256=digest,
        source_docx_sha256=source_docx_sha256,
        presentation_master_sha256=presentation_master_sha256,
        presentation_master_filename=presentation_master_filename,
        converter_identity=converter_identity,
        converter_version=converter_version,
        converted_at=converted_at,
    )
    db.session.add(artifact)
    db.session.flush()
    return artifact


def freeze_change_order_pdf(change_order: ChangeOrder, organization_id: str) -> SigningFrozenArtifact:
    if change_order.project is None or change_order.project.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    if (change_order.status or "") != "Approved":
        raise SigningServiceError(BLOCK_CHANGE_ORDER_NOT_APPROVED)
    estimate_number = None
    if change_order.estimate_version is not None and change_order.estimate_version.estimate:
        estimate_number = change_order.estimate_version.estimate.estimate_number
    _guard_protected_estimate_number(estimate_number)
    pdf_buffer = generate_change_order_pdf(change_order)
    data = pdf_buffer.getvalue()
    return _store_frozen(
        organization_id=organization_id,
        document_family=DOCUMENT_FAMILY_CHANGE_ORDER,
        source_record_id=change_order.id,
        data=data,
        extension=".pdf",
        media_type=PDF_MEDIA_TYPE,
    )


# The contract the office generates is the Brayman V1 contract, already a PDF (Joel, 16 Oct 2026:
# use the existing generic contract for signing). A Family 05 DOCX contract is still converted once.
SIGNABLE_CONTRACT_MASTERS = frozenset({FAMILY_05_MASTER_SHA256, BRAYMAN_V1_PRESENTATION_SHA256})
GENERATED_AS_PDF_CONVERTER = "none — generated as PDF by CalibraytAI"


def bind_generated_contract_source(
    contract: GeneratedProjectContract,
    organization_id: str,
) -> SigningFrozenArtifact:
    if contract.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    if (contract.status or "") != "GENERATED":
        raise SigningServiceError(BLOCK_CONTRACT_NOT_GENERATED)
    snapshot = contract.snapshot
    if snapshot is None:
        raise SigningServiceError(BLOCK_SNAPSHOT_MISSING)
    _guard_protected_estimate_number(snapshot.estimate_number)
    master_sha = snapshot.presentation_master_sha256 or ""
    if master_sha not in SIGNABLE_CONTRACT_MASTERS:
        raise SigningServiceError(BLOCK_PRESENTATION_MASTER_SHA_MISMATCH)
    key = (contract.artifact_storage_key or snapshot.artifact_storage_key or "").strip()
    if not key:
        raise SigningServiceError(BLOCK_CONTRACT_ARTIFACT_MISSING)
    data = read_retained_docx(key)
    digest = sha256_hex(data)
    expected = (contract.artifact_sha256 or snapshot.artifact_sha256 or "").lower()
    if digest != expected:
        raise SigningServiceError(BLOCK_ARTIFACT_SHA_MISMATCH)
    if master_sha == BRAYMAN_V1_PRESENTATION_SHA256:
        # Already the generated PDF: the frozen copy is those exact bytes, no conversion.
        if (contract.artifact_media_type or "") != BRAYMAN_V1_PRESENTATION_MEDIA_TYPE or not data.startswith(b"%PDF"):
            raise SigningServiceError(BLOCK_CONVERSION_NOT_PDF)
        return _store_frozen(
            organization_id=organization_id,
            document_family=DOCUMENT_FAMILY_CONTRACT,
            source_record_id=contract.id,
            data=data,
            extension=".pdf",
            media_type=PDF_MEDIA_TYPE,
            source_docx_sha256=None,
            presentation_master_sha256=master_sha,
            presentation_master_filename=snapshot.presentation_master_filename,
            converter_identity=GENERATED_AS_PDF_CONVERTER,
            converter_version=None,
            converted_at=None,
        )
    try:
        converted = convert_docx_to_pdf(data, source_docx_sha256=digest)
    except DocxPdfConversionError as exc:
        raise SigningServiceError(exc.code) from exc
    if converted.source_docx_sha256 != digest:
        raise SigningServiceError(BLOCK_ARTIFACT_SHA_MISMATCH)
    if not converted.pdf_bytes or not converted.pdf_bytes.startswith(b"%PDF"):
        raise SigningServiceError(BLOCK_CONVERSION_NOT_PDF)
    return _store_frozen(
        organization_id=organization_id,
        document_family=DOCUMENT_FAMILY_CONTRACT,
        source_record_id=contract.id,
        data=converted.pdf_bytes,
        extension=".pdf",
        media_type=PDF_MEDIA_TYPE,
        source_docx_sha256=digest,
        presentation_master_sha256=snapshot.presentation_master_sha256,
        presentation_master_filename=snapshot.presentation_master_filename,
        converter_identity=converted.converter_identity,
        converter_version=converted.converter_version,
        converted_at=converted.converted_at,
    )


def _source_authority_class(contract: GeneratedProjectContract) -> str:
    snapshot = contract.snapshot
    package = db.session.get(LegalContentJurisdictionPackage, snapshot.package_id)
    if package is None:
        raise SigningServiceError(BLOCK_SNAPSHOT_MISSING)
    return package.authority_class


def _countersign_identity(request) -> tuple:
    """Brayman's own constants for ORG-001 (issued documents unchanged); the signing company's name for any other company."""
    from app.models.organization import Organization
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    org_id = getattr(request, "organization_id", None)
    if not org_id or org_id == DEFAULT_ORGANIZATION_ID:
        return ORG_COUNTERSIGN_NAME, ORG_COUNTERSIGN_EMAIL
    org = db.session.get(Organization, org_id)
    name = ((org.display_name or org.legal_name) if org else "") or org_id
    return f"{name} countersign", f"signing-countersign+{org_id.lower()}@calibrayt.invalid"


def _add_participants(
    request: SigningRequest,
    *,
    invited_name: str,
    invited_email: str,
    countersign_required: bool,
    countersign_user_id: Optional[int],
) -> None:
    db.session.add(
        SigningParticipant(
            signing_request_id=request.id,
            sequence=1,
            role=ROLE_CUSTOMER,
            invited_name=invited_name,
            invited_email=invited_email,
        )
    )
    if countersign_required:
        db.session.add(
            SigningParticipant(
                signing_request_id=request.id,
                sequence=2,
                role=ROLE_ORGANIZATION_COUNTERSIGN,
                invited_name=_countersign_identity(request)[0],
                invited_email=_countersign_identity(request)[1],
                user_id=countersign_user_id,
            )
        )
    db.session.flush()


def create_change_order_signing_request(
    change_order_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    invited_name: str,
    invited_email: str,
    consent_version_id: int,
    countersign_required,
    authority_class: str,
    expires_at: Optional[datetime] = None,
) -> SigningRequest:
    _require_human(actor_kind, creating=True)
    user = _require_active_membership(actor_user_id, organization_id)
    name, email = _require_signer(invited_name=invited_name, invited_email=invited_email)
    flag = _require_countersign_flag(countersign_required)
    authority = _require_authority_class(authority_class)
    expiry = _require_expiry(expires_at if expires_at is not None else default_expires_at())
    consent = _pin_consent(consent_version_id, authority, organization_id)
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
    if change_order.project is None or change_order.project.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    if change_order.project.client is None or change_order.project.client.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    artifact = freeze_change_order_pdf(change_order, organization_id)
    request = SigningRequest(
        organization_id=organization_id,
        request_number=_suggest_request_number(organization_id),
        document_family=DOCUMENT_FAMILY_CHANGE_ORDER,
        source_record_id=change_order.id,
        project_id=change_order.project_id,
        client_id=change_order.project.client_id,
        frozen_artifact_id=artifact.id,
        authority_class=authority,
        status=STATUS_CREATED,
        countersign_required=flag,
        consent_version_id=consent.id,
        expires_at=expiry,
        created_by_user_id=user.id,
        created_by_identifier=(actor_identifier or user.email).strip() or user.email,
    )
    db.session.add(request)
    db.session.flush()
    _add_participants(
        request,
        invited_name=name,
        invited_email=email,
        countersign_required=flag,
        countersign_user_id=user.id if flag else None,
    )
    _append_event(
        request,
        event_type=EVENT_REQUEST_CREATED,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=request.created_by_identifier,
        artifact_sha256=artifact.sha256,
    )
    db.session.commit()
    return request


def create_contract_signing_request(
    generated_contract_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    invited_name: str,
    invited_email: str,
    consent_version_id: int,
    countersign_required,
    authority_class: str,
    expires_at: Optional[datetime] = None,
) -> SigningRequest:
    _require_human(actor_kind, creating=True)
    user = _require_active_membership(actor_user_id, organization_id)
    name, email = _require_signer(invited_name=invited_name, invited_email=invited_email)
    flag = _require_countersign_flag(countersign_required)
    authority = _require_authority_class(authority_class)
    expiry = _require_expiry(expires_at if expires_at is not None else default_expires_at())
    consent = _pin_consent(consent_version_id, authority, organization_id)
    contract = db.session.get(GeneratedProjectContract, generated_contract_id)
    if contract is None:
        raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
    if contract.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    source_authority = _source_authority_class(contract)
    if source_authority != authority:
        raise SigningServiceError(BLOCK_AUTHORITY_CLASS_MISMATCH)
    _require_active_production_package_for_production(authority)
    artifact = bind_generated_contract_source(contract, organization_id)
    request = SigningRequest(
        organization_id=organization_id,
        request_number=_suggest_request_number(organization_id),
        document_family=DOCUMENT_FAMILY_CONTRACT,
        source_record_id=contract.id,
        project_id=contract.project_id,
        client_id=contract.client_id,
        frozen_artifact_id=artifact.id,
        authority_class=authority,
        status=STATUS_CREATED,
        countersign_required=flag,
        consent_version_id=consent.id,
        expires_at=expiry,
        created_by_user_id=user.id,
        created_by_identifier=(actor_identifier or user.email).strip() or user.email,
    )
    db.session.add(request)
    db.session.flush()
    _add_participants(
        request,
        invited_name=name,
        invited_email=email,
        countersign_required=flag,
        countersign_user_id=user.id if flag else None,
    )
    _append_event(
        request,
        event_type=EVENT_REQUEST_CREATED,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=request.created_by_identifier,
        artifact_sha256=artifact.sha256,
    )
    db.session.commit()
    return request


def approve_signing_request(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
) -> SigningRequest:
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status != STATUS_CREATED:
        raise SigningServiceError(BLOCK_REQUEST_NOT_CREATED)
    artifact = request.frozen_artifact
    retained = retrieve_frozen_artifact_bytes(artifact)
    if sha256_hex(retained) != artifact.sha256:
        raise SigningServiceError(BLOCK_ARTIFACT_SHA_MISMATCH)
    if request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        change_order = get_change_order(
            request.source_record_id,
            organization_id=organization_id,
        )
        if change_order is None:
            raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
        if (change_order.status or "") != "Approved":
            raise SigningServiceError(BLOCK_CHANGE_ORDER_NOT_APPROVED)
    elif request.document_family == DOCUMENT_FAMILY_CONTRACT:
        contract = db.session.get(GeneratedProjectContract, request.source_record_id)
        if contract is None or contract.organization_id != organization_id:
            raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
        if (contract.status or "") != "GENERATED":
            raise SigningServiceError(BLOCK_CONTRACT_NOT_GENERATED)
        if contract.snapshot is None:
            raise SigningServiceError(BLOCK_SNAPSHOT_MISSING)
        if (contract.snapshot.presentation_master_sha256 or "") not in SIGNABLE_CONTRACT_MASTERS:
            raise SigningServiceError(BLOCK_PRESENTATION_MASTER_SHA_MISMATCH)
        if artifact.media_type != PDF_MEDIA_TYPE:
            raise SigningServiceError(BLOCK_CONTRACT_PDF_NOT_AVAILABLE)
    elif request.document_family == DOCUMENT_FAMILY_INTERNAL_APPROVAL:
        from app.models.internal_summary import InternalSummaryRevision

        revision = db.session.get(InternalSummaryRevision, request.source_record_id)
        if revision is None or revision.organization_id != organization_id:
            raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
    elif request.document_family == DOCUMENT_FAMILY_QUOTATION:
        # Quotation (16 Nov 2026): the second approval. The source is the proposal; the frozen bytes must still be
        # exactly what Ben's customer-estimate approval covers (quotation_signing.require_authorized).
        from app.services.quotation_signing import QuotationError, require_authorized

        try:
            require_authorized(request)
        except QuotationError as exc:
            raise SigningServiceError(str(exc)) from exc
    else:
        raise SigningServiceError(BLOCK_DOCUMENT_FAMILY_INVALID)
    if not (request.participants or []):
        raise SigningServiceError(BLOCK_SIGNER_NAME_REQUIRED)
    customer = next(
        (row for row in request.participants if row.role in LINK_SIGNER_ROLES),
        None,
    )
    if customer is None:
        raise SigningServiceError(BLOCK_SIGNER_NAME_REQUIRED)
    _require_signer(invited_name=customer.invited_name, invited_email=customer.invited_email)
    if request.consent_version_id is None:
        raise SigningServiceError(BLOCK_CONSENT_VERSION_REQUIRED)
    if request.expires_at is None:
        raise SigningServiceError(BLOCK_EXPIRY_REQUIRED)
    identifier = (actor_identifier or user.email).strip() or user.email
    request.status = STATUS_APPROVED_FOR_SIGNATURE
    request.approved_at = datetime.utcnow()
    request.approved_by_user_id = user.id
    request.approved_by_identifier = identifier
    _append_event(
        request,
        event_type=EVENT_APPROVED_FOR_SIGNATURE,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=identifier,
        artifact_sha256=artifact.sha256,
    )
    db.session.commit()
    return request


class InvitationIssue(NamedTuple):
    request: SigningRequest
    path: str
    lookup_key: str
    secret: str
    mail_message: Optional[object] = None


class ResolvedSigningAccess(NamedTuple):
    request: SigningRequest
    participant: SigningParticipant
    lookup_key: str


def hash_invitation_secret(secret: str) -> str:
    return hashlib.sha256((secret or "").encode("utf-8")).hexdigest()


def parse_signing_credential(credential: str) -> tuple[str, str]:
    match = _CREDENTIAL_RE.fullmatch((credential or "").strip())
    if match is None:
        raise SigningServiceError(BLOCK_TOKEN_INVALID)
    return match.group(1), match.group(2)


def customer_signing_path(lookup_key: str, secret: str) -> str:
    return f"/sign/{lookup_key}.{secret}"


def _token_fail_limit() -> int:
    try:
        return int(current_app.config.get("SIGNING_TOKEN_FAIL_LIMIT", DEFAULT_TOKEN_FAIL_LIMIT))
    except (TypeError, ValueError):
        return DEFAULT_TOKEN_FAIL_LIMIT


def _token_fail_window_seconds() -> int:
    try:
        return int(
            current_app.config.get(
                "SIGNING_TOKEN_FAIL_WINDOW_SECONDS",
                DEFAULT_TOKEN_FAIL_WINDOW_SECONDS,
            )
        )
    except (TypeError, ValueError):
        return DEFAULT_TOKEN_FAIL_WINDOW_SECONDS


def _client_ip(ip_address: Optional[str]) -> str:
    value = (ip_address or "").strip()
    return value[:64] or "unknown"


def _user_agent(user_agent: Optional[str]) -> str:
    return (user_agent or "").strip()[:500]


def _record_access_attempt(*, lookup_key: str, client_ip: str, outcome: str) -> None:
    db.session.add(
        SigningTokenAccessAttempt(
            presented_lookup_key=(lookup_key or "")[:80] or "invalid",
            client_ip=_client_ip(client_ip),
            outcome=outcome,
            created_at=datetime.utcnow(),
        )
    )
    db.session.flush()


def _fail_count_for_ip(client_ip: str, *, now: datetime) -> int:
    window_start = now - timedelta(seconds=_token_fail_window_seconds())
    return SigningTokenAccessAttempt.query.filter(
        SigningTokenAccessAttempt.client_ip == _client_ip(client_ip),
        SigningTokenAccessAttempt.outcome == ACCESS_FAIL,
        SigningTokenAccessAttempt.created_at >= window_start,
    ).count()


def _raise_if_rate_limited(client_ip: str, *, lookup_key: str, now: datetime) -> None:
    if _fail_count_for_ip(client_ip, now=now) >= _token_fail_limit():
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_RATE_LIMITED,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_TOKEN_RATE_LIMITED)


def _customer_participant(request: SigningRequest) -> SigningParticipant:
    """The link signer: the customer, or the approver of an internal approval (3 Nov 2026)."""
    customer = next(
        (row for row in request.participants if row.role in LINK_SIGNER_ROLES),
        None,
    )
    if customer is None:
        raise SigningServiceError(BLOCK_SIGNER_NAME_REQUIRED)
    return customer


def _org_countersign_participant(request: SigningRequest) -> Optional[SigningParticipant]:
    return next(
        (row for row in request.participants if row.role == ROLE_ORGANIZATION_COUNTERSIGN),
        None,
    )


def _new_lookup_key() -> str:
    lookup_key = secrets.token_urlsafe(16)
    while SigningParticipant.query.filter_by(lookup_key=lookup_key).first() is not None:
        lookup_key = secrets.token_urlsafe(16)
    return lookup_key


def _invalidate_customer_token(participant: SigningParticipant, *, now: datetime) -> None:
    if participant.token_consumed_at is None:
        participant.token_consumed_at = now


def _document_reference(request: SigningRequest) -> str:
    if request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER:
        change_order = get_change_order(
            request.source_record_id,
            organization_id=request.organization_id,
        )
        if change_order is not None and (change_order.number or "").strip():
            return change_order.number
    if request.document_family == DOCUMENT_FAMILY_CONTRACT:
        contract = db.session.get(GeneratedProjectContract, request.source_record_id)
        if contract is not None and (getattr(contract, "contract_number", None) or "").strip():
            return contract.contract_number
    if request.document_family == DOCUMENT_FAMILY_INTERNAL_APPROVAL:
        from app.services.internal_approval import document_title

        return document_title(request)
    if request.document_family == DOCUMENT_FAMILY_QUOTATION:
        from app.services.quotation_signing import document_title as quotation_title

        return quotation_title(request)
    project = db.session.get(Project, request.project_id) if request.project_id else None
    if project is not None and (project.name or "").strip():
        return project.name
    return request.request_number


def _require_customer_signature(request: SigningRequest) -> SigningParticipant:
    customer = _customer_participant(request)
    if not (customer.confirmed_signer_name or "").strip() or customer.signed_at is None:
        raise SigningServiceError(BLOCK_CUSTOMER_SIGNATURE_MISSING)
    return customer


def _derive_invitation_secret(request_id: int, lookup_key: str) -> str:
    """Derive an unforgeable 256-bit URL-safe secret bound to (request_id, lookup_key) so resending an
    open signing request can preserve the same link without storing raw secrets at rest."""
    key_raw = (current_app.config.get("SECRET_KEY") or "").encode("utf-8")
    if not key_raw:
        return secrets.token_urlsafe(32)
    digest = hmac.new(
        key_raw,
        f"calisign-invite:{request_id}:{lookup_key}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _ensure_active_invitation_credential(
    request: SigningRequest,
    customer: SigningParticipant,
) -> tuple[str, str]:
    """Return (lookup_key, secret) preserving the existing link when it was derived deterministically,
    or issuing a fresh derived credential if this is a pre-upgrade random token."""
    existing_key = (customer.lookup_key or "").strip()
    derived = _derive_invitation_secret(request.id, existing_key) if existing_key else ""
    if (
        existing_key
        and customer.token_hash
        and derived
        and hmac.compare_digest(customer.token_hash, hash_invitation_secret(derived))
    ):
        return existing_key, derived
    lookup_key = _new_lookup_key()
    secret = _derive_invitation_secret(request.id, lookup_key)
    customer.lookup_key = lookup_key
    customer.token_hash = hash_invitation_secret(secret)
    return lookup_key, secret


def active_signing_redirect_path(request: SigningRequest, participant: SigningParticipant) -> Optional[str]:
    """Return the active /sign/<credential> path for a derived invitation, or None if not derivable."""
    key = (participant.lookup_key or "").strip()
    if not key or not participant.token_hash:
        return None
    derived = _derive_invitation_secret(request.id, key)
    if not derived or not hmac.compare_digest(participant.token_hash, hash_invitation_secret(derived)):
        return None
    return customer_signing_path(key, derived)


def _find_superseding_access(
    request: SigningRequest,
    participant: SigningParticipant,
    *,
    now: datetime,
    allow_completed: bool,
) -> Optional[ResolvedSigningAccess]:
    """If an expired or voided signing request has been superseded by a newer open (or completed,
    unexpired) request for the same document and customer email, seamlessly resolve to that newer request."""
    # Internal review invitations authorize only the original request. Reissuing
    # a review must never make a closed invitation usable again.
    if request.document_family == DOCUMENT_FAMILY_INTERNAL_APPROVAL or request.status == STATUS_DECLINED:
        return None
    target_email = (participant.invited_email or "").strip().lower()
    if not target_email:
        return None
    candidates = (
        SigningRequest.query.filter(
            SigningRequest.organization_id == request.organization_id,
            SigningRequest.document_family == request.document_family,
            SigningRequest.source_record_id == request.source_record_id,
            SigningRequest.id != request.id,
        )
        .order_by(SigningRequest.id.desc())
        .all()
    )
    for newer in candidates:
        if newer.status in _TERMINAL_STATUSES:
            continue
        if newer.status not in (STATUS_SENT,) and not (allow_completed and newer.status in _COMPLETED_STATUSES):
            continue
        try:
            newer_participant = _customer_participant(newer)
        except SigningServiceError:
            continue
        if (newer_participant.invited_email or "").strip().lower() != target_email:
            continue
        newer_exp = newer_participant.token_expires_at or newer.expires_at
        if newer_exp is None or newer_exp <= now:
            continue
        if active_signing_redirect_path(newer, newer_participant) is None:
            continue
        return ResolvedSigningAccess(
            request=newer,
            participant=newer_participant,
            lookup_key=newer_participant.lookup_key or (participant.lookup_key or ""),
        )
    return None


def issue_customer_invitation(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
) -> InvitationIssue:
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status != STATUS_APPROVED_FOR_SIGNATURE:
        raise SigningServiceError(BLOCK_REQUEST_NOT_APPROVED)
    if request.document_family == DOCUMENT_FAMILY_CONTRACT:
        _require_active_production_package_for_production(request.authority_class)
    now = datetime.utcnow()
    if request.expires_at is None or request.expires_at <= now:
        raise SigningServiceError(BLOCK_TOKEN_EXPIRED)
    customer = _customer_participant(request)
    lookup_key = _new_lookup_key()
    secret = _derive_invitation_secret(request.id, lookup_key)
    customer.lookup_key = lookup_key
    customer.token_hash = hash_invitation_secret(secret)
    customer.token_expires_at = request.expires_at
    customer.token_consumed_at = None
    request.status = STATUS_SENT
    identifier = (actor_identifier or user.email).strip() or user.email
    _append_event(
        request,
        event_type=EVENT_SENT,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=identifier,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    db.session.refresh(request)
    message = send_signing_invitation_message(
        request,
        customer_signing_path(lookup_key, secret),
        template_id=TEMPLATE_SIGNING_INVITATION,
    )
    return InvitationIssue(
        request=request,
        path=customer_signing_path(lookup_key, secret),
        lookup_key=lookup_key,
        secret=secret,
        mail_message=message,
    )


def resolve_customer_access(
    credential: str,
    *,
    client_ip: Optional[str],
    user_agent: Optional[str] = None,
    allow_completed: bool = False,
    allow_superseding: bool = False,
) -> ResolvedSigningAccess:
    now = datetime.utcnow()
    try:
        lookup_key, secret = parse_signing_credential(credential)
    except SigningServiceError:
        _raise_if_rate_limited(client_ip, lookup_key="invalid", now=now)
        _record_access_attempt(
            lookup_key="invalid",
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise
    _raise_if_rate_limited(client_ip, lookup_key=lookup_key, now=now)
    participant = SigningParticipant.query.filter(
        SigningParticipant.lookup_key == lookup_key,
        SigningParticipant.role.in_(LINK_SIGNER_ROLES),
    ).first()
    expected = (participant.token_hash if participant is not None else "") or ""
    presented = hash_invitation_secret(secret)
    if participant is None or not expected or not hmac.compare_digest(expected, presented):
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_TOKEN_INVALID)
    request = participant.request
    if request.document_family == DOCUMENT_FAMILY_INTERNAL_APPROVAL and request.status not in _TERMINAL_STATUSES:
        # An estimate approval whose figures changed after it was sent is closed before it can be opened or signed.
        try:
            from app.services import estimate_review_flow as _erf

            _erf.close_if_changed(request)
        except Exception:  # noqa: BLE001 - the link then behaves as before
            db.session.rollback()
    if request.status in _TERMINAL_STATUSES:
        superseded = (
            _find_superseding_access(
                request,
                participant,
                now=now,
                allow_completed=allow_completed,
            )
            if allow_superseding
            else None
        )
        if superseded is not None:
            _record_access_attempt(
                lookup_key=lookup_key,
                client_ip=client_ip,
                outcome=ACCESS_SUCCESS,
            )
            db.session.commit()
            return superseded
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    expires_at = participant.token_expires_at or request.expires_at
    if expires_at is None or expires_at <= now:
        _expire_request_once(
            request,
            now=now,
            actor_kind=ACTOR_SYSTEM,
            actor_identifier="signing-expire",
        )
        superseded = (
            _find_superseding_access(
                request,
                participant,
                now=now,
                allow_completed=allow_completed,
            )
            if allow_superseding
            else None
        )
        if superseded is not None:
            _record_access_attempt(
                lookup_key=lookup_key,
                client_ip=client_ip,
                outcome=ACCESS_SUCCESS,
            )
            db.session.commit()
            return superseded
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_TOKEN_EXPIRED)
    if request.status in _COMPLETED_STATUSES or participant.token_consumed_at is not None:
        if allow_completed and request.status in _COMPLETED_STATUSES:
            _record_access_attempt(
                lookup_key=lookup_key,
                client_ip=client_ip,
                outcome=ACCESS_SUCCESS,
            )
            db.session.commit()
            return ResolvedSigningAccess(
                request=request,
                participant=participant,
                lookup_key=lookup_key,
            )
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_TOKEN_CONSUMED)
    if request.status != STATUS_SENT:
        _record_access_attempt(
            lookup_key=lookup_key,
            client_ip=client_ip,
            outcome=ACCESS_FAIL,
        )
        db.session.commit()
        raise SigningServiceError(BLOCK_REQUEST_NOT_SENT)
    _record_access_attempt(
        lookup_key=lookup_key,
        client_ip=client_ip,
        outcome=ACCESS_SUCCESS,
    )
    db.session.commit()
    _ = user_agent
    return ResolvedSigningAccess(
        request=request,
        participant=participant,
        lookup_key=lookup_key,
    )


def record_customer_viewed(access: ResolvedSigningAccess) -> SigningRequest:
    request = access.request
    participant = access.participant
    if request.status != STATUS_SENT:
        return request
    already = any(event.event_type == EVENT_VIEWED for event in request.events)
    if already:
        return request
    now = datetime.utcnow()
    if participant.viewed_at is None:
        participant.viewed_at = now
    _append_event(
        request,
        event_type=EVENT_VIEWED,
        actor_kind=ACTOR_SIGNER,
        actor_identifier=participant.invited_email,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    return request


def frozen_pdf_bytes_for_customer(access: ResolvedSigningAccess) -> bytes:
    request = access.request
    if request.frozen_artifact.media_type != PDF_MEDIA_TYPE:
        raise SigningServiceError(BLOCK_CONTRACT_PDF_NOT_AVAILABLE)
    return retrieve_frozen_artifact_bytes(request.frozen_artifact)


def accept_and_sign(
    credential: str,
    *,
    confirmed_signer_name: str,
    consent_accepted: bool,
    client_ip: Optional[str],
    user_agent: Optional[str],
    requested_start=None,
) -> SigningRequest:
    access = resolve_customer_access(
        credential,
        client_ip=client_ip,
        user_agent=user_agent,
        allow_completed=False,
    )
    start_day = None
    if access.request.document_family == DOCUMENT_FAMILY_QUOTATION:
        # A signed quotation is the client's acceptance, and an acceptance carries the start date they chose.
        from app.services.quotation_signing import parse_start_date

        start_day = parse_start_date(requested_start)
    if not consent_accepted:
        raise SigningServiceError(BLOCK_CONSENT_NOT_ACCEPTED)
    name = (confirmed_signer_name or "").strip()
    if not name:
        raise SigningServiceError(BLOCK_CONFIRMED_NAME_REQUIRED)
    request = access.request
    participant = access.participant
    now = datetime.utcnow()
    participant.confirmed_signer_name = name
    participant.consent_accepted_at = now
    participant.signed_at = now
    participant.completion_ip = _client_ip(client_ip)
    participant.user_agent = _user_agent(user_agent)
    participant.token_consumed_at = now
    if start_day is not None:
        participant.requested_start_date = start_day
    request.status = STATUS_SIGNED
    _append_event(
        request,
        event_type=EVENT_CONSENT_ACCEPTED,
        actor_kind=ACTOR_SIGNER,
        actor_identifier=participant.invited_email,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    _append_event(
        request,
        event_type=EVENT_SIGNED,
        actor_kind=ACTOR_SIGNER,
        actor_identifier=participant.invited_email,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.flush()
    if not request.countersign_required:
        try:
            with db.session.begin_nested():
                _retain_executed_artifact(
                    request,
                    actor_kind=ACTOR_SYSTEM,
                    actor_identifier="signing-execute",
                    now=now,
                )
        except (SigningServiceError, SigningArtifactStorageError):
            pass
    db.session.commit()
    if request.status == STATUS_EXECUTED:
        _after_executed(request)
        send_signing_complete_message(request)
    send_signing_alert(request, "signed")
    return request


def _after_executed(request: SigningRequest) -> None:
    """Once a request is executed (and committed): an internal approval's signed copy is filed in the project's
    Documents (3 Nov 2026). Other families are filed by the documents sources, as before. Filing never undoes it."""
    if request.document_family == DOCUMENT_FAMILY_QUOTATION:
        # A signed quotation is filed and IS the client's acceptance (22 Dec 2026): proposal Accepted, contract, alert.
        for step in ("file_signed_quotation", "record_acceptance_on_execution"):
            try:
                from app.services import quotation_signing

                getattr(quotation_signing, step)(request)
            except Exception:  # noqa: BLE001 - the signature stands; each step is retried by the next step's own guard
                db.session.rollback()
                current_app.logger.exception("Quotation %s: %s did not complete", request.id, step)
        return
    if request.document_family != DOCUMENT_FAMILY_INTERNAL_APPROVAL:
        return
    try:
        from app.services.internal_approval import file_signed_copy

        file_signed_copy(request)
    except Exception:  # noqa: BLE001 - the signature stands; filing is retried when the review page opens
        db.session.rollback()
        current_app.logger.exception("Internal approval %s: signed copy not filed", request.id)
    try:
        from app.services.estimate_review_flow import on_internal_approval_executed

        on_internal_approval_executed(request)
    except Exception:  # noqa: BLE001 - the signature stands; the office can sign the estimate off by hand
        db.session.rollback()
        current_app.logger.exception("Internal approval %s: estimate sign-off after approval failed", request.id)


def _after_closed(request: SigningRequest) -> None:
    """A declined or voided internal approval closes the estimate's approval request at once (27 Dec 2026), so the
    office is not left on "Waiting". Reconciled again whenever the estimate page is read; never undoes the decision."""
    if request.document_family != DOCUMENT_FAMILY_INTERNAL_APPROVAL:
        return
    try:
        from app.services.estimate_review_flow import on_internal_approval_closed

        on_internal_approval_closed(request)
    except Exception:  # noqa: BLE001
        db.session.rollback()
        current_app.logger.exception("Internal approval %s: estimate request not closed", request.id)


def _expire_request_once(
    request: SigningRequest,
    *,
    now: datetime,
    actor_kind: str,
    actor_identifier: str,
) -> bool:
    if request.status not in _EXPIRE_ELIGIBLE_STATUSES:
        return False
    if request.expires_at is None or request.expires_at > now:
        return False
    if any(event.event_type == EVENT_EXPIRED for event in request.events):
        request.status = STATUS_EXPIRED
        return True
    customer = _customer_participant(request)
    _invalidate_customer_token(customer, now=now)
    request.status = STATUS_EXPIRED
    _append_event(
        request,
        event_type=EVENT_EXPIRED,
        actor_kind=actor_kind,
        actor_identifier=actor_identifier,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    return True


def _require_frozen_signable_pdf(request: SigningRequest) -> bytes:
    if request.frozen_artifact.media_type != PDF_MEDIA_TYPE:
        raise SigningServiceError(BLOCK_CONTRACT_PDF_NOT_AVAILABLE)
    return retrieve_frozen_artifact_bytes(request.frozen_artifact)


def _retain_executed_artifact(
    request: SigningRequest,
    *,
    actor_kind: str,
    actor_identifier: str,
    now: datetime,
    store_bytes=None,
) -> SigningExecutedArtifact:
    if request.status == STATUS_EXECUTED or request.executed_artifact is not None:
        raise SigningServiceError(BLOCK_ALREADY_EXECUTED)
    if request.status != STATUS_SIGNED:
        raise SigningServiceError(BLOCK_REQUEST_NOT_SIGNED)
    _require_customer_signature(request)
    store = store_bytes or store_immutable_bytes
    frozen_bytes = _require_frozen_signable_pdf(request)
    try:
        executed_bytes = assemble_executed_pdf(
            frozen_bytes,
            request,
            document_reference=_document_reference(request),
            executed_at=now,
        )
        storage_key, digest = store(
            request.organization_id,
            executed_bytes,
            extension=".pdf",
        )
    except SigningServiceError:
        raise
    except SigningArtifactStorageError as exc:
        raise SigningServiceError(BLOCK_EXECUTED_ARTIFACT_FAILED) from exc
    except Exception as exc:
        raise SigningServiceError(BLOCK_EXECUTED_ARTIFACT_FAILED) from exc
    executed = SigningExecutedArtifact(
        organization_id=request.organization_id,
        signing_request_id=request.id,
        source_frozen_artifact_id=request.frozen_artifact_id,
        media_type=PDF_MEDIA_TYPE,
        storage_key=storage_key,
        sha256=digest,
        created_at=now,
    )
    db.session.add(executed)
    db.session.flush()
    request.status = STATUS_EXECUTED
    request.executed_at = now
    if request.document_family == DOCUMENT_FAMILY_CONTRACT:
        from app.services.project_stage import STAGE_CONTRACTED, advance_project_stage

        advance_project_stage(request.project_id, STAGE_CONTRACTED, event="contract executed")
    _append_event(
        request,
        event_type=EVENT_EXECUTED,
        actor_kind=actor_kind,
        actor_identifier=actor_identifier,
        artifact_sha256=digest,
    )
    return executed


def countersign_and_execute(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    store_bytes=None,
) -> SigningRequest:
    _require_human(actor_kind, ai_block_code=BLOCK_AI_CANNOT_COUNTERSIGN)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status == STATUS_EXECUTED:
        raise SigningServiceError(BLOCK_ALREADY_EXECUTED)
    if request.status != STATUS_SIGNED:
        raise SigningServiceError(BLOCK_REQUEST_NOT_SIGNED)
    if not request.countersign_required:
        raise SigningServiceError(BLOCK_COUNTERSIGN_NOT_REQUIRED)
    _require_customer_signature(request)
    retrieve_frozen_artifact_bytes(request.frozen_artifact)
    identifier = (actor_identifier or user.email).strip() or user.email
    now = datetime.utcnow()
    try:
        request.countersigned_at = now
        request.countersigned_by_user_id = user.id
        request.countersigned_by_identifier = identifier
        org_participant = _org_countersign_participant(request)
        if org_participant is not None:
            org_participant.user_id = user.id
            org_participant.confirmed_signer_name = user.display_name
            org_participant.signed_at = now
        _append_event(
            request,
            event_type=EVENT_COUNTERSIGNED,
            actor_kind=ACTOR_HUMAN,
            actor_identifier=identifier,
            artifact_sha256=request.frozen_artifact.sha256,
        )
        _retain_executed_artifact(
            request,
            actor_kind=ACTOR_HUMAN,
            actor_identifier=identifier,
            now=now,
            store_bytes=store_bytes,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    executed = get_signing_request(request_id, organization_id)
    if executed.status == STATUS_EXECUTED:
        _after_executed(executed)
        send_signing_complete_message(executed)
    return executed


def execute_signed_request(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    store_bytes=None,
) -> SigningRequest:
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status == STATUS_EXECUTED:
        raise SigningServiceError(BLOCK_ALREADY_EXECUTED)
    if request.status != STATUS_SIGNED:
        raise SigningServiceError(BLOCK_REQUEST_NOT_SIGNED)
    if request.countersign_required:
        raise SigningServiceError(BLOCK_COUNTERSIGN_REQUIRED)
    identifier = (actor_identifier or user.email).strip() or user.email
    now = datetime.utcnow()
    try:
        _retain_executed_artifact(
            request,
            actor_kind=ACTOR_HUMAN,
            actor_identifier=identifier,
            now=now,
            store_bytes=store_bytes,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    executed = get_signing_request(request_id, organization_id)
    if executed.status == STATUS_EXECUTED:
        _after_executed(executed)
        send_signing_complete_message(executed)
    return executed


RESEND_TWIN_SECONDS = 30


def recently_resent(request_id: int, *, organization_id: str, seconds: int = RESEND_TWIN_SECONDS) -> bool:
    """True when this request's invitation email went out again within the last few seconds (a double press, or the
    automatic reminder having just gone). The second press must not email the customer twice."""
    request = get_signing_request(request_id, organization_id)
    cutoff = datetime.utcnow() - timedelta(seconds=seconds)
    return any(e.event_type == EVENT_RESENT and e.created_at and e.created_at >= cutoff
               and "no email" not in (e.actor_identifier or "") for e in request.events)


def resend_customer_invitation(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    send_email: bool = True,
) -> InvitationIssue:
    """Reuse the active signing link when available. Older random links are replaced. With send_email=False nothing is emailed: the office gets the link
    to hand over itself (copy it, or text it) when the mail service cannot deliver."""
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status != STATUS_SENT:
        raise SigningServiceError(BLOCK_REQUEST_NOT_SENT)
    now = datetime.utcnow()
    if request.expires_at is None or request.expires_at <= now:
        days = (
            CHANGE_ORDER_INVITATION_DAYS
            if request.document_family == DOCUMENT_FAMILY_CHANGE_ORDER
            else DEFAULT_INVITATION_DAYS
        )
        request.expires_at = now + timedelta(days=days)
    customer = _customer_participant(request)
    lookup_key, secret = _ensure_active_invitation_credential(request, customer)
    customer.token_expires_at = request.expires_at
    customer.token_consumed_at = None
    identifier = (actor_identifier or user.email).strip() or user.email
    if not send_email:
        identifier = f"{identifier} (link shared by hand, no email)"
    _append_event(
        request,
        event_type=EVENT_RESENT,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=identifier,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    db.session.refresh(request)
    message = None
    if send_email:
        message = send_signing_invitation_message(
            request,
            customer_signing_path(lookup_key, secret),
            template_id=TEMPLATE_SIGNING_RESEND,
        )
    return InvitationIssue(
        request=request,
        path=customer_signing_path(lookup_key, secret),
        lookup_key=lookup_key,
        secret=secret,
        mail_message=message,
    )


def void_for_system(request: SigningRequest, *, reason: str, identifier: str) -> bool:
    """Close an open request on the system's own authority (no person pressed anything), for example an estimate approval
    whose figures changed after it was sent. History is kept and the link stops working. False when it was not open."""
    if request.status not in _VOID_ELIGIBLE_STATUSES or request.status == STATUS_EXECUTED:
        return False
    now = datetime.utcnow()
    _invalidate_customer_token(_customer_participant(request), now=now)
    request.status = STATUS_VOIDED
    request.voided_at = now
    request.voided_by_user_id = None
    request.voided_by_identifier = identifier
    request.void_reason = (reason or "").strip()[:255]
    _append_event(request, event_type=EVENT_VOIDED, actor_kind=ACTOR_SYSTEM, actor_identifier=identifier,
                  artifact_sha256=request.frozen_artifact.sha256)
    db.session.commit()
    _after_closed(request)
    return True


def void_signing_request(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    reason: str,
) -> SigningRequest:
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    if request.status == STATUS_EXECUTED:
        raise SigningServiceError(BLOCK_ALREADY_EXECUTED)
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status not in _VOID_ELIGIBLE_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_NOT_ELIGIBLE)
    reason_text = (reason or "").strip()
    if not reason_text:
        raise SigningServiceError(BLOCK_VOID_REASON_REQUIRED)
    if len(reason_text) > 255:
        raise SigningServiceError(BLOCK_VOID_REASON_REQUIRED)
    now = datetime.utcnow()
    identifier = (actor_identifier or user.email).strip() or user.email
    customer = _customer_participant(request)
    _invalidate_customer_token(customer, now=now)
    request.status = STATUS_VOIDED
    request.voided_at = now
    request.voided_by_user_id = user.id
    request.voided_by_identifier = identifier
    request.void_reason = reason_text
    _append_event(
        request,
        event_type=EVENT_VOIDED,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=identifier,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    _after_closed(request)
    return request


def expire_signing_request(
    request_id: int,
    *,
    organization_id: str,
    actor_kind: str,
    actor_user_id: int,
    actor_identifier: str,
    now: Optional[datetime] = None,
) -> SigningRequest:
    _require_human(actor_kind, creating=False)
    user = _require_active_membership(actor_user_id, organization_id)
    request = get_signing_request(request_id, organization_id)
    moment = now or datetime.utcnow()
    identifier = (actor_identifier or user.email).strip() or user.email
    if request.status == STATUS_EXPIRED:
        return request
    if request.status in _TERMINAL_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_TERMINAL)
    if request.status not in _EXPIRE_ELIGIBLE_STATUSES:
        raise SigningServiceError(BLOCK_REQUEST_NOT_ELIGIBLE)
    if request.expires_at is None or request.expires_at > moment:
        raise SigningServiceError(BLOCK_REQUEST_NOT_ELIGIBLE)
    _expire_request_once(
        request,
        now=moment,
        actor_kind=ACTOR_HUMAN,
        actor_identifier=identifier,
    )
    db.session.commit()
    _after_closed(request)
    return request


def decline_signing_request(
    credential: str,
    *,
    client_ip: Optional[str],
    user_agent: Optional[str],
) -> SigningRequest:
    access = resolve_customer_access(
        credential,
        client_ip=client_ip,
        user_agent=user_agent,
        allow_completed=False,
    )
    request = access.request
    participant = access.participant
    now = datetime.utcnow()
    participant.token_consumed_at = now
    participant.completion_ip = _client_ip(client_ip)
    participant.user_agent = _user_agent(user_agent)
    request.status = STATUS_DECLINED
    request.declined_at = now
    _append_event(
        request,
        event_type=EVENT_DECLINED,
        actor_kind=ACTOR_SIGNER,
        actor_identifier=participant.invited_email,
        artifact_sha256=request.frozen_artifact.sha256,
    )
    db.session.commit()
    _after_closed(request)
    send_signing_alert(request, "declined")
    return request


def retrieve_executed_artifact_bytes(
    request_id: int,
    organization_id: str,
) -> bytes:
    request = get_signing_request(request_id, organization_id)
    executed = request.executed_artifact
    if executed is None:
        raise SigningServiceError(BLOCK_EXECUTED_ARTIFACT_MISSING)
    if executed.organization_id != organization_id:
        raise SigningServiceError(BLOCK_ORGANIZATION_MISMATCH)
    return _read_verified_artifact(executed.storage_key, executed.sha256, label="executed")


def executed_pdf_bytes_for_customer(access: ResolvedSigningAccess) -> bytes:
    request = access.request
    if request.status != STATUS_EXECUTED:
        raise SigningServiceError(BLOCK_EXECUTED_ARTIFACT_MISSING)
    return retrieve_executed_artifact_bytes(request.id, request.organization_id)


HUB_LABEL_UNSIGNED = "UNSIGNED"
HUB_LABEL_AWAITING_SIGNATURE = "AWAITING SIGNATURE"
HUB_LABEL_SIGNED = "SIGNED"
HUB_LABEL_EXECUTED = "EXECUTED"


class ChangeOrderSigningOverlay(NamedTuple):
    change_order_id: int
    hub_label: str
    request_id: Optional[int]
    request_number: Optional[str]
    request_status: Optional[str]
    signer_name: Optional[str]
    signer_email: Optional[str]
    expires_at: Optional[datetime]
    countersign_required: bool
    executed_available: bool
    can_send: bool
    can_approve: bool
    can_invite: bool
    can_resend: bool
    can_void: bool
    can_countersign: bool
    can_execute: bool
    can_download_executed: bool
    email_delivery_label: Optional[str] = None
    waiting_days: Optional[int] = None
    # Who signed and when, as the signature itself recorded it (21 Dec 2026): so the office can see it on the page.
    signed_name: Optional[str] = None
    signed_at: Optional[datetime] = None
    signed_ip: Optional[str] = None
    signed_device: Optional[str] = None


def _waiting_days(request):
    from app.services.co_signing_followup import waiting_days

    return waiting_days(request)


def hub_signing_label(status: Optional[str]) -> str:
    if status == STATUS_SENT:
        return HUB_LABEL_AWAITING_SIGNATURE
    if status == STATUS_SIGNED:
        return HUB_LABEL_SIGNED
    if status == STATUS_EXECUTED:
        return HUB_LABEL_EXECUTED
    return HUB_LABEL_UNSIGNED


def _latest_change_order_request(
    change_order_id: int, organization_id: str
) -> Optional[SigningRequest]:
    return (
        SigningRequest.query.filter_by(
            organization_id=organization_id,
            document_family=DOCUMENT_FAMILY_CHANGE_ORDER,
            source_record_id=change_order_id,
        )
        .order_by(SigningRequest.id.desc())
        .first()
    )


def overlay_for_change_order(
    change_order_id: int, organization_id: str
) -> ChangeOrderSigningOverlay:
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
    latest = _latest_change_order_request(change_order.id, organization_id)
    active = latest if latest is not None and latest.status in _ACTIVE_OVERLAY_STATUSES else None
    status = active.status if active is not None else None
    customer = None
    if active is not None:
        try:
            customer = _customer_participant(active)
        except SigningServiceError:
            customer = None
    approved = (change_order.status or "") == "Approved"
    return ChangeOrderSigningOverlay(
        change_order_id=change_order.id,
        hub_label=hub_signing_label(status),
        request_id=active.id if active is not None else None,
        request_number=active.request_number if active is not None else None,
        request_status=status,
        signer_name=customer.invited_name if customer is not None else None,
        signer_email=customer.invited_email if customer is not None else None,
        expires_at=active.expires_at if active is not None else None,
        countersign_required=bool(active.countersign_required) if active is not None else True,
        executed_available=status == STATUS_EXECUTED,
        can_send=approved and active is None,
        can_approve=status == STATUS_CREATED,
        can_invite=status == STATUS_APPROVED_FOR_SIGNATURE,
        can_resend=status == STATUS_SENT,
        can_void=status in _VOID_ELIGIBLE_STATUSES,
        can_countersign=status == STATUS_SIGNED and bool(active.countersign_required),
        can_execute=status == STATUS_SIGNED and not bool(active.countersign_required),
        can_download_executed=status == STATUS_EXECUTED,
        email_delivery_label=office_delivery_label_for_request(active),
        waiting_days=_waiting_days(active),
        signed_name=(customer.confirmed_signer_name if customer is not None and customer.signed_at else None),
        signed_at=(customer.signed_at if customer is not None else None),
        signed_ip=(customer.completion_ip if customer is not None and customer.signed_at else None),
        signed_device=(customer.user_agent if customer is not None and customer.signed_at else None),
    )


def overlays_for_change_orders(
    organization_id: str, change_order_ids
) -> dict:
    ids = [int(row) for row in (change_order_ids or [])]
    if not ids:
        return {}
    return {co_id: overlay_for_change_order(co_id, organization_id) for co_id in ids}


def office_send_change_order_for_signature(
    change_order_id: int,
    *,
    organization_id: str,
    actor_user_id: int,
    actor_identifier: str,
    invited_name: str,
    invited_email: str,
    countersign_required,
    expires_at: Optional[datetime] = None,
) -> InvitationIssue:
    overlay = overlay_for_change_order(change_order_id, organization_id)
    if not overlay.can_send:
        if overlay.request_id is not None:
            raise SigningServiceError(BLOCK_ACTIVE_SIGNING_REQUEST)
        raise SigningServiceError(BLOCK_CHANGE_ORDER_NOT_APPROVED)
    # PP-1 (29 Oct 2026): a real change order is signed under the production change-order consent. The training
    # site keeps the synthetic consent and its test banner, so practice records are never mistaken for real ones.
    authority = change_order_authority_class()
    consent = (ensure_brayman_change_order_consent_version() if authority == AUTHORITY_PRODUCTION
               else ensure_synthetic_consent_version())
    created = create_change_order_signing_request(
        change_order_id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
        invited_name=invited_name,
        invited_email=invited_email,
        consent_version_id=consent.id,
        countersign_required=countersign_required,
        authority_class=authority,
        expires_at=expires_at if expires_at is not None else default_expires_at(days=CHANGE_ORDER_INVITATION_DAYS),
    )
    approved = approve_signing_request(
        created.id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
    )
    return issue_customer_invitation(
        approved.id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
    )


# ---------------------------------------------------------------------------
# Contract signing from the office (Joel, 16 Oct 2026). The generated Brayman V1 contract goes
# through the same request, approval, invitation, consent, signature, countersign and executed
# PDF steps as a Change Order. No new provider, no new contract.

CONSENT_BRAYMAN_V1_CODE = "CONSENT-BRAYMAN-V1-001"
CONSENT_BRAYMAN_V1_BODY = (
    "By ticking the box, typing your full name and selecting Sign & Accept, you agree to sign "
    "this contract electronically. Your typed name and that selection are your signature on this "
    "contract. Before you sign you can open the full contract above and keep a copy. After you sign "
    "you can download the signed contract with its signing record. If you do not want to sign "
    "electronically, do not continue and contact Brayman Construction."
)


def ensure_brayman_v1_consent_version() -> SigningConsentVersion:
    """The production consent wording for Brayman's own contracts. Created once, never edited."""
    row = SigningConsentVersion.query.filter_by(version_code=CONSENT_BRAYMAN_V1_CODE).first()
    if row is not None:
        return row
    row = SigningConsentVersion(
        version_code=CONSENT_BRAYMAN_V1_CODE,
        authority_class=AUTHORITY_PRODUCTION,
        body_text=CONSENT_BRAYMAN_V1_BODY,
        organization_id=legacy_consent_owner_id(),
        created_by_identifier="brayman-v1-contract-signing",
    )
    db.session.add(row)
    db.session.flush()
    return row


# Client change orders (PP-1, 29 Oct 2026): the approved contract consent names "this contract", so change orders get
# their own production version, worded in parallel with CONSENT-BRAYMAN-V1-001 with only the document named changed.
# Created once, never edited (docs/governance/signing-consent-register.md).
CONSENT_BRAYMAN_CHANGE_ORDER_V1_CODE = "CONSENT-BRAYMAN-CHANGE-ORDER-V1-001"
CONSENT_BRAYMAN_CHANGE_ORDER_V1_BODY = (
    "By ticking the box, typing your full name and selecting Sign & Accept, you agree to sign "
    "this change order electronically. Your typed name and that selection are your signature on this "
    "change order. Before you sign you can open the full change order above and keep a copy. After you sign "
    "you can download the signed change order with its signing record. If you do not want to sign "
    "electronically, do not continue and contact Brayman Construction."
)


def ensure_brayman_change_order_consent_version() -> SigningConsentVersion:
    """The production consent wording for Brayman's client change orders. Created once, never edited."""
    row = SigningConsentVersion.query.filter_by(version_code=CONSENT_BRAYMAN_CHANGE_ORDER_V1_CODE).first()
    if row is not None:
        return row
    row = SigningConsentVersion(
        organization_id=legacy_consent_owner_id(),
        version_code=CONSENT_BRAYMAN_CHANGE_ORDER_V1_CODE,
        authority_class=AUTHORITY_PRODUCTION,
        body_text=CONSENT_BRAYMAN_CHANGE_ORDER_V1_BODY,
        created_by_identifier="brayman-v1-change-order-signing",
    )
    db.session.add(row)
    db.session.flush()
    return row


def change_order_authority_class() -> str:
    """PRODUCTION for the office; SYNTHETIC_UAT on the training site (TRAINING_ENVIRONMENT)."""
    from app.training.service import enabled as training_site

    return AUTHORITY_SYNTHETIC_UAT if training_site() else AUTHORITY_PRODUCTION


def _consent_for_authority(authority: str, organization_id: Optional[str] = None) -> SigningConsentVersion:
    """A company that owns its own signing wording of this authority uses it (newest first). Otherwise the existing default:
    Brayman's production text stays Brayman's, and another company without its own wording is refused later by the
    ownership check. Nothing is copied from Brayman's wording."""
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    if organization_id is not None and organization_id != DEFAULT_ORGANIZATION_ID:
        own = (SigningConsentVersion.query.filter_by(organization_id=organization_id, authority_class=authority)
               .order_by(SigningConsentVersion.id.desc()).first())
        if own is not None:
            return own
    if authority == AUTHORITY_PRODUCTION:
        return ensure_brayman_v1_consent_version()
    return ensure_synthetic_consent_version()


def _latest_contract_request(contract_id: int, organization_id: str) -> Optional[SigningRequest]:
    return (
        SigningRequest.query.filter_by(
            organization_id=organization_id,
            document_family=DOCUMENT_FAMILY_CONTRACT,
            source_record_id=contract_id,
        )
        .order_by(SigningRequest.id.desc())
        .first()
    )


class ContractSigningOverlay(NamedTuple):
    contract_id: int
    hub_label: str
    request_id: Optional[int]
    request_number: Optional[str]
    request_status: Optional[str]
    signer_name: Optional[str]
    signer_email: Optional[str]
    expires_at: Optional[datetime]
    countersign_required: bool
    executed_available: bool
    can_send: bool
    can_approve: bool
    can_invite: bool
    can_resend: bool
    can_void: bool
    can_countersign: bool
    can_execute: bool
    can_download_executed: bool
    email_delivery_label: Optional[str] = None


def overlay_for_contract(contract_id: int, organization_id: str) -> ContractSigningOverlay:
    contract = db.session.get(GeneratedProjectContract, contract_id)
    if contract is None or contract.organization_id != organization_id:
        raise SigningServiceError(BLOCK_SOURCE_NOT_FOUND)
    latest = _latest_contract_request(contract.id, organization_id)
    active = latest if latest is not None and latest.status in _ACTIVE_OVERLAY_STATUSES else None
    status = active.status if active is not None else None
    customer = None
    if active is not None:
        try:
            customer = _customer_participant(active)
        except SigningServiceError:
            customer = None
    generated = (contract.status or "") == "GENERATED"
    return ContractSigningOverlay(
        contract_id=contract.id,
        hub_label=hub_signing_label(status),
        request_id=active.id if active is not None else None,
        request_number=active.request_number if active is not None else None,
        request_status=status,
        signer_name=customer.invited_name if customer is not None else None,
        signer_email=customer.invited_email if customer is not None else None,
        expires_at=active.expires_at if active is not None else None,
        countersign_required=bool(active.countersign_required) if active is not None else True,
        executed_available=status == STATUS_EXECUTED,
        can_send=generated and active is None,
        can_approve=status == STATUS_CREATED,
        can_invite=status == STATUS_APPROVED_FOR_SIGNATURE,
        can_resend=status == STATUS_SENT,
        can_void=status in _VOID_ELIGIBLE_STATUSES,
        can_countersign=status == STATUS_SIGNED and bool(active.countersign_required),
        can_execute=status == STATUS_SIGNED and not bool(active.countersign_required),
        can_download_executed=status == STATUS_EXECUTED,
        email_delivery_label=office_delivery_label_for_request(active),
    )


def office_send_contract_for_signature(
    contract_id: int,
    *,
    organization_id: str,
    actor_user_id: int,
    actor_identifier: str,
    invited_name: str,
    invited_email: str,
    countersign_required,
    expires_at: Optional[datetime] = None,
) -> InvitationIssue:
    overlay = overlay_for_contract(contract_id, organization_id)
    if not overlay.can_send:
        if overlay.request_id is not None:
            raise SigningServiceError(BLOCK_ACTIVE_SIGNING_REQUEST)
        raise SigningServiceError(BLOCK_CONTRACT_NOT_GENERATED)
    contract = db.session.get(GeneratedProjectContract, contract_id)
    if contract.snapshot is None:
        raise SigningServiceError(BLOCK_SNAPSHOT_MISSING)
    authority = _source_authority_class(contract)
    consent = _consent_for_authority(authority, organization_id)
    created = create_contract_signing_request(
        contract_id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
        invited_name=invited_name,
        invited_email=invited_email,
        consent_version_id=consent.id,
        countersign_required=countersign_required,
        authority_class=authority,
        expires_at=expires_at if expires_at is not None else default_expires_at(),
    )
    approved = approve_signing_request(
        created.id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
    )
    return issue_customer_invitation(
        approved.id,
        organization_id=organization_id,
        actor_kind=ACTOR_HUMAN,
        actor_user_id=actor_user_id,
        actor_identifier=actor_identifier,
    )
