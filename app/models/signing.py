"""FG-033 Native Signing overlay records.

Not a second Change Order. Not a second generated-contract commercial entity.
SIGN-A: freeze + CREATED → APPROVED_FOR_SIGNATURE.
SIGN-B: invitation token + SENT → SIGNED.
SIGN-C: countersign + executed PDF custody + VOID/EXPIRE/DECLINE/RESEND.
"""

from datetime import datetime

from app import db

DOCUMENT_FAMILY_CHANGE_ORDER = "CHANGE_ORDER"
DOCUMENT_FAMILY_CONTRACT = "CONTRACT"
# Supplier signing (Joel, 20 Oct 2026): a purchase order signed by the contractor and countersigned by the
# store when it confirms; every agreed delivery change signed by both sides. Same engine, same records.
DOCUMENT_FAMILY_SUPPLIER_ORDER = "SUPPLIER_ORDER"
DOCUMENT_FAMILY_SUPPLIER_DELIVERY_CHANGE = "SUPPLIER_DELIVERY_CHANGE"
SUPPLIER_DOCUMENT_FAMILIES = (DOCUMENT_FAMILY_SUPPLIER_ORDER, DOCUMENT_FAMILY_SUPPLIER_DELIVERY_CHANGE)
# Gate 3 (Joel, 30 Oct 2026): an approved subcontract commitment is signed by the contractor and the subcontractor.
DOCUMENT_FAMILY_SUBCONTRACT = "SUBCONTRACT"
# Internal approval (Joel, 3 Nov 2026): an internal document (first: the Internal Project Financial Summary, frozen as
# REVn) signed by an approver of the contractor, with an optional countersigner. No client is a party.
DOCUMENT_FAMILY_INTERNAL_APPROVAL = "INTERNAL_APPROVAL"
# Quotation (Joel, 16 Nov 2026): the customer quotation (the frozen customer estimate PDF, already approved by Ben as a
# CUSTOMER_ESTIMATE REV) signed by the customer through CaliSIGN. A customer-facing family like CONTRACT.
DOCUMENT_FAMILY_QUOTATION = "QUOTATION"
DOCUMENT_FAMILIES = ((DOCUMENT_FAMILY_CHANGE_ORDER, DOCUMENT_FAMILY_CONTRACT) + SUPPLIER_DOCUMENT_FAMILIES
                     + (DOCUMENT_FAMILY_SUBCONTRACT, DOCUMENT_FAMILY_INTERNAL_APPROVAL, DOCUMENT_FAMILY_QUOTATION))
DOCUMENT_FAMILY_CHECK = ("document_family IN ('CHANGE_ORDER', 'CONTRACT', 'SUPPLIER_ORDER', 'SUPPLIER_DELIVERY_CHANGE', "
                         "'SUBCONTRACT', 'INTERNAL_APPROVAL', 'QUOTATION')")
# Every family but INTERNAL_APPROVAL has a client (the customer, or the project's client).
CLIENT_REQUIRED_CHECK = "client_id IS NOT NULL OR document_family = 'INTERNAL_APPROVAL'"

AUTHORITY_SYNTHETIC_UAT = "SYNTHETIC_UAT"
AUTHORITY_PRODUCTION = "PRODUCTION"
SIGNING_AUTHORITY_CLASSES = (AUTHORITY_SYNTHETIC_UAT, AUTHORITY_PRODUCTION)

STATUS_CREATED = "CREATED"
STATUS_APPROVED_FOR_SIGNATURE = "APPROVED_FOR_SIGNATURE"
STATUS_SENT = "SENT"
STATUS_SIGNED = "SIGNED"
STATUS_EXECUTED = "EXECUTED"
STATUS_VOIDED = "VOIDED"
STATUS_EXPIRED = "EXPIRED"
STATUS_DECLINED = "DECLINED"
SIGNING_REQUEST_STATUSES = (
    STATUS_CREATED,
    STATUS_APPROVED_FOR_SIGNATURE,
    STATUS_SENT,
    STATUS_SIGNED,
    STATUS_EXECUTED,
    STATUS_VOIDED,
    STATUS_EXPIRED,
    STATUS_DECLINED,
)

ROLE_CUSTOMER = "CUSTOMER"
ROLE_ORGANIZATION_COUNTERSIGN = "ORGANIZATION_COUNTERSIGN"
ROLE_CONTRACTOR = "CONTRACTOR"  # signs for the contractor (buyer) on a supplier document
ROLE_SUPPLIER = "SUPPLIER"  # signs for the store on a supplier document
ROLE_SUBCONTRACTOR = "SUBCONTRACTOR"  # signs for the subcontractor on a subcontract (30 Oct 2026)
ROLE_APPROVER = "APPROVER"  # signs an internal approval for the contractor (3 Nov 2026)
SIGNING_PARTICIPANT_ROLES = (ROLE_CUSTOMER, ROLE_ORGANIZATION_COUNTERSIGN, ROLE_CONTRACTOR, ROLE_SUPPLIER,
                             ROLE_SUBCONTRACTOR, ROLE_APPROVER)
PARTICIPANT_ROLE_CHECK = ("role IN ('CUSTOMER', 'ORGANIZATION_COUNTERSIGN', 'CONTRACTOR', 'SUPPLIER', 'SUBCONTRACTOR', "
                          "'APPROVER')")
# The participant who signs through the one-time email link: the customer, or the approver of an internal approval.
LINK_SIGNER_ROLES = (ROLE_CUSTOMER, ROLE_APPROVER)


def link_signer(request):
    """The request's link signer (CUSTOMER or APPROVER), or None."""
    return next((row for row in (request.participants or []) if row.role in LINK_SIGNER_ROLES), None)

EVENT_REQUEST_CREATED = "REQUEST_CREATED"
EVENT_APPROVED_FOR_SIGNATURE = "APPROVED_FOR_SIGNATURE"
EVENT_SENT = "SENT"
EVENT_RESENT = "RESENT"
EVENT_VIEWED = "VIEWED"
EVENT_CONSENT_ACCEPTED = "CONSENT_ACCEPTED"
EVENT_SIGNED = "SIGNED"
EVENT_COUNTERSIGNED = "COUNTERSIGNED"
EVENT_EXECUTED = "EXECUTED"
EVENT_DECLINED = "DECLINED"
EVENT_EXPIRED = "EXPIRED"
EVENT_VOIDED = "VOIDED"
SIGNING_EVENT_TYPES = (
    EVENT_REQUEST_CREATED,
    EVENT_APPROVED_FOR_SIGNATURE,
    EVENT_SENT,
    EVENT_RESENT,
    EVENT_VIEWED,
    EVENT_CONSENT_ACCEPTED,
    EVENT_SIGNED,
    EVENT_COUNTERSIGNED,
    EVENT_EXECUTED,
    EVENT_DECLINED,
    EVENT_EXPIRED,
    EVENT_VOIDED,
)

ACTOR_HUMAN = "HUMAN"
ACTOR_COUNSEL = "COUNSEL"
ACTOR_AI = "AI"
ACTOR_AUTOMATION = "AUTOMATION"
ACTOR_SIGNER = "SIGNER"
ACTOR_SYSTEM = "SYSTEM"
SIGNING_ACTOR_KINDS = (
    ACTOR_HUMAN,
    ACTOR_COUNSEL,
    ACTOR_AI,
    ACTOR_AUTOMATION,
    ACTOR_SIGNER,
    ACTOR_SYSTEM,
)

ACCESS_FAIL = "FAIL"
ACCESS_SUCCESS = "SUCCESS"
ACCESS_RATE_LIMITED = "RATE_LIMITED"
SIGNING_ACCESS_OUTCOMES = (ACCESS_FAIL, ACCESS_SUCCESS, ACCESS_RATE_LIMITED)

CONSENT_SYNTHETIC_UAT_CODE = "CONSENT-SYNTHETIC-UAT-001"
CONSENT_SYNTHETIC_UAT_BODY = (
    "SYNTHETIC / TECHNICAL UAT ONLY. NOT ONTARIO LEGAL ADVICE. "
    "NOT COUNSEL-APPROVED. NOT FOR EXECUTION. NOT FOR SIGNATURE."
)


class SigningConsentVersion(db.Model):
    """Versioned consent text. SIGN-A pins a version; wording is not counsel-approved."""

    __tablename__ = "signing_consent_versions"
    __table_args__ = (
        db.CheckConstraint(
            "authority_class IN ('SYNTHETIC_UAT', 'PRODUCTION')",
            name="ck_signing_consent_versions_authority_class",
        ),
        db.UniqueConstraint(
            "organization_id",
            "version_code",
            name="uq_signing_consent_versions_org_version_code",
        ),
        db.Index(
            "uq_signing_consent_versions_platform_code",
            "version_code",
            unique=True,
            sqlite_where=db.text("organization_id IS NULL"),
            postgresql_where=db.text("organization_id IS NULL"),
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    # V2 M1: the company whose legal wording this is. NULL = platform-owned (the synthetic training text, and the
    # legacy Brayman rows only until they are backfilled by the migration's explicit mapping).
    organization_id = db.Column(
        db.String(50), db.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    version_code = db.Column(db.String(80), nullable=False)
    authority_class = db.Column(db.String(20), nullable=False, index=True)
    body_text = db.Column(db.Text, nullable=False)
    created_by_identifier = db.Column(db.String(150), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<SigningConsentVersion {self.version_code}>"


class SigningFrozenArtifact(db.Model):
    """Immutable signable artifact copy in private signing custody."""

    __tablename__ = "signing_frozen_artifacts"
    __table_args__ = (
        db.CheckConstraint(
            DOCUMENT_FAMILY_CHECK,
            name="ck_signing_frozen_artifacts_document_family",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        db.ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    document_family = db.Column(db.String(20), nullable=False, index=True)
    source_record_id = db.Column(db.Integer, nullable=False, index=True)
    media_type = db.Column(db.String(120), nullable=False)
    storage_key = db.Column(db.String(255), nullable=False)
    sha256 = db.Column(db.String(64), nullable=False, index=True)
    source_docx_sha256 = db.Column(db.String(64), nullable=True)
    presentation_master_sha256 = db.Column(db.String(64), nullable=True)
    presentation_master_filename = db.Column(db.String(255), nullable=True)
    converter_identity = db.Column(db.String(80), nullable=True)
    converter_version = db.Column(db.String(120), nullable=True)
    converted_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return (
            f"<SigningFrozenArtifact {self.sha256[:12]} {self.document_family} "
            f"conv={self.converter_identity}>"
        )


class SigningExecutedArtifact(db.Model):
    """Immutable executed PDF in private signing custody. Never overwrites the pre-sign freeze."""

    __tablename__ = "signing_executed_artifacts"
    __table_args__ = (
        db.UniqueConstraint(
            "signing_request_id",
            name="uq_signing_executed_artifacts_request",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        db.ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    signing_request_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_requests.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_frozen_artifact_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_frozen_artifacts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    media_type = db.Column(db.String(120), nullable=False)
    storage_key = db.Column(db.String(255), nullable=False)
    sha256 = db.Column(db.String(64), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    request = db.relationship(
        "SigningRequest",
        back_populates="executed_artifact",
        foreign_keys=[signing_request_id],
    )
    source_frozen_artifact = db.relationship("SigningFrozenArtifact")

    def __repr__(self):
        return f"<SigningExecutedArtifact {self.sha256[:12]} request={self.signing_request_id}>"


class SigningRequest(db.Model):
    """Org-owned signing ceremony overlay. Not a commercial source of truth."""

    __tablename__ = "signing_requests"
    __table_args__ = (
        db.CheckConstraint(
            DOCUMENT_FAMILY_CHECK,
            name="ck_signing_requests_document_family",
        ),
        db.CheckConstraint(
            "authority_class IN ('SYNTHETIC_UAT', 'PRODUCTION')",
            name="ck_signing_requests_authority_class",
        ),
        db.CheckConstraint(CLIENT_REQUIRED_CHECK, name="ck_signing_requests_client_required"),
        db.CheckConstraint(
            "status IN ('CREATED', 'APPROVED_FOR_SIGNATURE', 'SENT', 'SIGNED', "
            "'EXECUTED', 'VOIDED', 'EXPIRED', 'DECLINED')",
            name="ck_signing_requests_status",
        ),
        db.UniqueConstraint(
            "organization_id",
            "request_number",
            name="uq_signing_requests_org_number",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.String(50),
        db.ForeignKey("organizations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    request_number = db.Column(db.String(40), nullable=False)
    document_family = db.Column(db.String(20), nullable=False, index=True)
    source_record_id = db.Column(db.Integer, nullable=False, index=True)
    project_id = db.Column(
        db.Integer,
        db.ForeignKey("projects.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    client_id = db.Column(  # NULL only for INTERNAL_APPROVAL (ck_signing_requests_client_required)
        db.Integer,
        db.ForeignKey("clients.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    frozen_artifact_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_frozen_artifacts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    authority_class = db.Column(db.String(20), nullable=False, index=True)
    status = db.Column(
        db.String(32),
        nullable=False,
        default=STATUS_CREATED,
        index=True,
    )
    countersign_required = db.Column(db.Boolean, nullable=False)
    consent_version_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_consent_versions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    created_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_identifier = db.Column(db.String(150), nullable=False)
    approved_at = db.Column(db.DateTime, nullable=True)
    approved_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    approved_by_identifier = db.Column(db.String(150), nullable=True)
    executed_at = db.Column(db.DateTime, nullable=True)
    countersigned_at = db.Column(db.DateTime, nullable=True)
    countersigned_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    countersigned_by_identifier = db.Column(db.String(150), nullable=True)
    voided_at = db.Column(db.DateTime, nullable=True)
    voided_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    voided_by_identifier = db.Column(db.String(150), nullable=True)
    void_reason = db.Column(db.String(255), nullable=True)
    declined_at = db.Column(db.DateTime, nullable=True)

    frozen_artifact = db.relationship("SigningFrozenArtifact")
    consent_version = db.relationship("SigningConsentVersion")
    executed_artifact = db.relationship(
        "SigningExecutedArtifact",
        uselist=False,
        back_populates="request",
        foreign_keys="SigningExecutedArtifact.signing_request_id",
    )
    participants = db.relationship(
        "SigningParticipant",
        back_populates="request",
        order_by="SigningParticipant.sequence, SigningParticipant.id",
    )
    events = db.relationship(
        "SigningEvent",
        back_populates="request",
        order_by="SigningEvent.id",
    )

    def __repr__(self):
        return f"<SigningRequest {self.request_number} {self.status}>"


class SigningParticipant(db.Model):
    """Signer foundation. SIGN-B stores token hash-at-rest, never the raw secret."""

    __tablename__ = "signing_participants"
    __table_args__ = (
        db.CheckConstraint(
            PARTICIPANT_ROLE_CHECK,
            name="ck_signing_participants_role",
        ),
        db.UniqueConstraint(
            "signing_request_id",
            "sequence",
            name="uq_signing_participants_request_sequence",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    signing_request_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence = db.Column(db.Integer, nullable=False)
    role = db.Column(db.String(32), nullable=False)
    invited_name = db.Column(db.String(150), nullable=False)
    invited_email = db.Column(db.String(255), nullable=False)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    lookup_key = db.Column(db.String(80), nullable=True, unique=True, index=True)
    token_hash = db.Column(db.String(64), nullable=True)
    token_expires_at = db.Column(db.DateTime, nullable=True)
    token_consumed_at = db.Column(db.DateTime, nullable=True)
    confirmed_signer_name = db.Column(db.String(150), nullable=True)
    signed_at = db.Column(db.DateTime, nullable=True)
    completion_ip = db.Column(db.String(64), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)
    consent_accepted_at = db.Column(db.DateTime, nullable=True)
    viewed_at = db.Column(db.DateTime, nullable=True)
    # The date the customer asks the project to start, chosen on the quotation signing page (23 Dec 2026). Deferred so a
    # page that does not need it still loads before its migration has been run (the 21 Dec 2026 incident).
    requested_start_date = db.deferred(db.Column(db.Date, nullable=True))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    request = db.relationship("SigningRequest", back_populates="participants")

    def __repr__(self):
        return f"<SigningParticipant {self.role} seq={self.sequence}>"


class SigningEvent(db.Model):
    """Append-only signing audit. Normal product paths must not update or delete."""

    __tablename__ = "signing_events"
    __table_args__ = (
        db.CheckConstraint(
            "event_type IN ('REQUEST_CREATED', 'APPROVED_FOR_SIGNATURE', 'SENT', "
            "'RESENT', 'VIEWED', 'CONSENT_ACCEPTED', 'SIGNED', 'COUNTERSIGNED', "
            "'EXECUTED', 'DECLINED', 'EXPIRED', 'VOIDED')",
            name="ck_signing_events_event_type",
        ),
        db.CheckConstraint(
            "actor_kind IN ('HUMAN', 'COUNSEL', 'AI', 'AUTOMATION', 'SIGNER', 'SYSTEM')",
            name="ck_signing_events_actor_kind",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    signing_request_id = db.Column(
        db.Integer,
        db.ForeignKey("signing_requests.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    event_type = db.Column(db.String(32), nullable=False, index=True)
    actor_kind = db.Column(db.String(20), nullable=False)
    actor_identifier = db.Column(db.String(150), nullable=False)
    artifact_sha256 = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    request = db.relationship("SigningRequest", back_populates="events")

    def __repr__(self):
        return f"<SigningEvent {self.event_type} request={self.signing_request_id}>"


class SigningTokenAccessAttempt(db.Model):
    """Presentation attempts for token-guessing rate limits. Never stores raw secrets."""

    __tablename__ = "signing_token_access_attempts"
    __table_args__ = (
        db.CheckConstraint(
            "outcome IN ('FAIL', 'SUCCESS', 'RATE_LIMITED')",
            name="ck_signing_token_access_attempts_outcome",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    presented_lookup_key = db.Column(db.String(80), nullable=False, index=True)
    client_ip = db.Column(db.String(64), nullable=False, index=True)
    outcome = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<SigningTokenAccessAttempt {self.outcome} ip={self.client_ip}>"
