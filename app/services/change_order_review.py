"""Mobile Change Order review-and-send workflow for Ben / field reviewer (16 Dec 2026).

Reuses the existing transactional-email engine (OUTGOING_DOCUMENT_CC), existing Change Order
status approval (update_change_order_status), existing PR #37 PDF (generate_change_order_pdf),
and existing CaliSIGN send path (office_send_change_order_for_signature + production CO consent).
Zero schema migrations: signed timed tokens carry the review link scope.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app import db
from app.models.organization import Organization
from app.models.transactional_message import (
    TEMPLATE_CO_REVIEW_NOTICE,
    TEMPLATE_SIGNING_INVITATION,
    TransactionalMessage,
)
from app.models.user import User, UserMembership
from app.project_controls.repository import get_change_order
from app.project_controls.services import ChangeOrderServiceError, update_change_order_status
from app.services.signing import (
    SigningServiceError,
    office_send_change_order_for_signature,
    overlay_for_change_order,
)
from app.services.transactional_email import (
    office_copy_addresses,
    public_base_url,
    send_transactional_message,
)

REVIEW_TOKEN_SALT = "co-review-send-v1"
REVIEW_TOKEN_MAX_AGE_SECONDS = 14 * 24 * 60 * 60  # 14 days
RELATED_CHANGE_ORDER_REVIEW = "change_order_review"


class ChangeOrderReviewError(ValueError):
    """Plain-language validation or workflow error shown on the mobile review page."""


def _serializer() -> URLSafeTimedSerializer:
    secret = current_app.config.get("SECRET_KEY") or ""
    if not secret:
        raise ChangeOrderReviewError("Signing secret is not configured.")
    return URLSafeTimedSerializer(secret, salt=REVIEW_TOKEN_SALT)


def _config_str(key: str) -> str:
    val = current_app.config.get(key)
    if val is not None and str(val).strip():
        return str(val).strip()
    return (os.environ.get(key) or "").strip()


def _organization_name(organization_id: str) -> str:
    org = db.session.get(Organization, organization_id)
    if org is None:
        return "Brayman Construction"
    return (org.display_name or org.legal_name or "Brayman Construction").strip() or "Brayman Construction"


def resolve_reviewer(
    *,
    creator_email: Optional[str] = None,
    explicit_email: Optional[str] = None,
    explicit_name: Optional[str] = None,
) -> tuple[Optional[str], str]:
    """Return (reviewer_email, reviewer_name) for the CO review notice.

    Priority:
    1. Explicit email passed by caller.
    2. CHANGE_ORDER_REVIEWER_EMAIL setting.
    3. First address in OUTGOING_DOCUMENT_CC that is not the CO creator (so when Joel creates
       a CO on Production, Ben's address in OUTGOING_DOCUMENT_CC is picked automatically).
    """
    name = (explicit_name or _config_str("CHANGE_ORDER_REVIEWER_NAME") or "Ben").strip() or "Ben"
    if explicit_email and explicit_email.strip():
        return explicit_email.strip().lower(), name

    configured = _config_str("CHANGE_ORDER_REVIEWER_EMAIL").lower()
    if configured:
        return configured, name

    creator_norm = (creator_email or "").strip().lower()
    cc_raw = _config_str("OUTGOING_DOCUMENT_CC")
    candidates = [part.strip().lower() for part in cc_raw.split(",") if part.strip() and "@" in part]
    for addr in candidates:
        if addr != creator_norm:
            return addr, name
    if candidates:
        return candidates[0], name
    return None, name


def build_review_token(
    change_order,
    *,
    reviewer_email: str = "",
    reviewer_name: str = "Ben",
    creator_user_id: Optional[int] = None,
) -> str:
    payload = {
        "co_id": int(change_order.id),
        "org_id": str(change_order.organization_id),
        "reviewer_email": (reviewer_email or "").strip().lower(),
        "reviewer_name": (reviewer_name or "Ben").strip() or "Ben",
        "creator_user_id": int(creator_user_id) if creator_user_id else None,
    }
    return _serializer().dumps(payload)


def resolve_review_token(token: str, *, max_age: int = REVIEW_TOKEN_MAX_AGE_SECONDS) -> Optional[dict]:
    if not token or not token.strip():
        return None
    try:
        data = _serializer().loads(token.strip(), max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(data, dict) or not data.get("co_id") or not data.get("org_id"):
        return None
    return data


def public_review_url(token: str) -> str:
    path = f"/co-review/{token}"
    base = public_base_url()
    return f"{base}{path}" if base else path


def send_change_order_review_notice(
    change_order,
    *,
    creator_user_id: Optional[int] = None,
    creator_email: Optional[str] = None,
    reviewer_email: Optional[str] = None,
    reviewer_name: Optional[str] = None,
) -> Optional[TransactionalMessage]:
    """Email the plain, click-by-click iPhone review-and-send notice linking straight to the CO."""
    target_email, target_name = resolve_reviewer(
        creator_email=creator_email,
        explicit_email=reviewer_email,
        explicit_name=reviewer_name,
    )
    if not target_email:
        return None
    token = build_review_token(
        change_order,
        reviewer_email=target_email,
        reviewer_name=target_name,
        creator_user_id=creator_user_id,
    )
    project = change_order.project
    client = project.client if project else None
    base = public_base_url()
    asset_base = f"{base}/static/branding/" if base else "/static/branding/"
    variables = {
        "organization_name": _organization_name(change_order.organization_id),
        "reviewer_name": target_name,
        "co_number": change_order.number or f"CO-{change_order.id}",
        "co_title": (change_order.title or "").strip(),
        "project_name": (project.name or "").strip() if project else "",
        "client_name": (client.name or "").strip() if client else "the customer",
        "total_display": f"${change_order.total:,.2f}" if change_order.total is not None else "",
        "review_url": public_review_url(token),
        "asset_base": asset_base,
    }
    try:
        return send_transactional_message(
            TEMPLATE_CO_REVIEW_NOTICE,
            target_email,
            variables=variables,
            related_type=RELATED_CHANGE_ORDER_REVIEW,
            related_id=change_order.id,
        )
    except Exception:
        return None


def _resolve_actor_user_id(
    organization_id: str,
    *,
    reviewer_email: Optional[str],
    creator_user_id: Optional[int],
) -> int:
    if reviewer_email:
        user = User.query.filter(db.func.lower(User.email) == reviewer_email.strip().lower()).first()
        if user is not None:
            return user.id
    if creator_user_id:
        user = db.session.get(User, int(creator_user_id))
        if user is not None:
            return user.id
    membership = (
        UserMembership.query.filter_by(organization_id=organization_id, is_active=True)
        .order_by(UserMembership.id.asc())
        .first()
    )
    if membership is not None:
        return membership.user_id
    first_user = User.query.order_by(User.id.asc()).first()
    if first_user is not None:
        return first_user.id
    raise ChangeOrderReviewError("No office user account is available to record this send.")


def cc_addresses_for_customer_email(signer_email: str = "") -> tuple:
    """Active CC addresses that transactional_email will copy when CaliSIGN emails the customer."""
    return office_copy_addresses(TEMPLATE_SIGNING_INVITATION, (signer_email or "").strip().lower())


def approve_and_send_change_order_via_review_link(
    change_order_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
    reviewer_email: str,
    creator_user_id: Optional[int],
    signer_name: str,
    signer_email: str,
    confirmed_ready: bool,
    countersign_required: bool = True,
    expiry_days: int = 7,
):
    """Approve the Change Order (if not already Approved) and send via existing CaliSIGN flow."""
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        raise ChangeOrderReviewError("Change Order not found.")

    client_name = (
        (signer_name or "").strip()
        or (change_order.project.client.name if change_order.project and change_order.project.client else "")
        or "the client"
    )
    if not confirmed_ready:
        raise ChangeOrderReviewError(
            f'Tick "Confirm this is ready to send to {client_name}" before sending.'
        )

    signer_name = (signer_name or "").strip()
    signer_email = (signer_email or "").strip()
    if not signer_name or not signer_email:
        raise ChangeOrderReviewError("Enter both the customer's name and email address.")

    overlay = overlay_for_change_order(change_order.id, organization_id)
    if overlay.request_id is not None and overlay.request_status in {"SENT", "SIGNED", "EXECUTED"}:
        raise ChangeOrderReviewError("This Change Order has already been sent for signature.")

    if change_order.status != "Approved":
        try:
            update_change_order_status(
                change_order,
                "Approved",
                organization_id=organization_id,
            )
        except ChangeOrderServiceError as exc:
            raise ChangeOrderReviewError(str(exc)) from exc

    actor_user_id = _resolve_actor_user_id(
        organization_id,
        reviewer_email=reviewer_email,
        creator_user_id=creator_user_id,
    )
    actor_label = (reviewer_name or "Ben").strip()
    if reviewer_email:
        actor_identifier = f"{actor_label} ({reviewer_email}) [mobile review]"
    else:
        actor_identifier = f"{actor_label} [mobile review]"

    days = max(1, min(30, int(expiry_days or 7)))
    try:
        return office_send_change_order_for_signature(
            change_order.id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            invited_name=signer_name,
            invited_email=signer_email,
            countersign_required=countersign_required,
            expires_at=datetime.utcnow() + timedelta(days=days),
        )
    except SigningServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc
