"""Mobile Change Order review-and-send workflow for Ben / field reviewer (16 Dec 2026).

Reuses the existing transactional-email engine (OUTGOING_DOCUMENT_CC), existing Change Order
status approval (update_change_order_status), existing PR #37 PDF (generate_change_order_pdf),
and existing CaliSIGN send path (office_send_change_order_for_signature + production CO consent).
Zero schema migrations: signed timed tokens carry the review link scope.
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app import db
from app.models.organization import Organization
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from app.models.transactional_message import (
    STATUS_ACCEPTED,
    STATUS_LOCAL_CAPTURED,
    TEMPLATE_CO_REVIEW_NOTICE,
    TEMPLATE_SIGNING_INVITATION,
    TransactionalMessage,
)
from app.models.user import User, UserMembership
from app.project_controls.repository import get_change_order
from app.project_controls.services import (
    APPROVED_INTERNAL_DIRECT_COST_UNSET,
    ChangeOrderServiceError,
    add_change_order_item,
    as_decimal,
    change_order_is_extra_work,
    delete_change_order_item,
    update_change_order,
    update_change_order_item,
    update_change_order_status,
)
from app.services.change_order_meta import (
    get_include_receipts_and_invoices,
    record_change_order_history,
    set_include_receipts_and_invoices,
)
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
REVIEW_TOKEN_MAX_AGE_SECONDS = 7 * 24 * 60 * 60  # 7 days
RELATED_CHANGE_ORDER_REVIEW = "change_order_review"
REVIEWABLE_STATUSES = frozenset({"Draft", "Pending Approval", "Approved"})
EDITABLE_REVIEW_STATUSES = frozenset({"Draft", "Pending Approval"})
SENT_SIGNING_STATUSES = frozenset({"SENT", "SIGNED", "EXECUTED"})
# Joel, 18 Dec 2026: a change order emailed to Ben is "waiting for Ben" until he approves and sends it. Ben is emailed
# again every 2 days (CO_REVIEW_REMINDER_DAYS; 0 turns it off), and from the second day it is red in Needs Attention.
REVIEW_REMINDER_DAYS_DEFAULT = 2
REVIEW_RED_AFTER_DAYS = 2


def review_reminder_days() -> int:
    raw = current_app.config.get("CO_REVIEW_REMINDER_DAYS")
    if raw in (None, ""):
        raw = os.environ.get("CO_REVIEW_REMINDER_DAYS", REVIEW_REMINDER_DAYS_DEFAULT)
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return REVIEW_REMINDER_DAYS_DEFAULT


@dataclass(frozen=True)
class ReviewWaiting:
    """A change order that was emailed to the reviewer and has not been approved and sent yet."""

    change_order_id: int
    first_sent_at: datetime
    last_sent_at: datetime
    reviewer_email: str
    email_count: int
    days_waiting: int
    hold: Optional[dict]

    @property
    def red(self) -> bool:
        return self.hold is None and self.days_waiting >= REVIEW_RED_AFTER_DAYS


@dataclass(frozen=True)
class ReviewNoticeResult:
    sent: bool
    recipient_email: Optional[str] = None
    message: Optional[TransactionalMessage] = None
    error: Optional[str] = None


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
    from app.services.brand_profile import office_company_name

    name = office_company_name(organization_id)
    if name:
        return name
    org = db.session.get(Organization, organization_id)
    if org and (org.legal_name or "").strip():
        return org.legal_name.strip()
    return "Brayman Construction" if organization_id == DEFAULT_ORGANIZATION_ID else "Contractor"


def _is_org_member_email(organization_id: str, email: str) -> bool:
    norm = (email or "").strip().lower()
    if not norm:
        return False
    user = User.query.filter(db.func.lower(User.email) == norm).first()
    if user is None:
        return False
    return (
        UserMembership.query.filter_by(
            organization_id=organization_id,
            user_id=user.id,
            is_active=True,
        ).first()
        is not None
    )


def review_display_name(organization_id: str) -> str:
    """The installation's named reviewer belongs to the default company only."""
    if organization_id != DEFAULT_ORGANIZATION_ID:
        return "the reviewer"
    return _config_str("CHANGE_ORDER_REVIEWER_NAME").strip() or "Ben"


def resolve_reviewer(
    *,
    organization_id: str = DEFAULT_ORGANIZATION_ID,
    creator_email: Optional[str] = None,
    explicit_email: Optional[str] = None,
    explicit_name: Optional[str] = None,
) -> tuple[Optional[str], str]:
    """Return (reviewer_email, reviewer_name) for the CO review notice.

    Priority:
    1. Explicit email passed by caller (for non-default orgs, must be an active org member).
    2. CHANGE_ORDER_REVIEWER_EMAIL setting (default org only, or active member of org).
    3. First non-creator address in OUTGOING_DOCUMENT_CC (default org only).
    """
    org_id = str(organization_id or DEFAULT_ORGANIZATION_ID)

    name = (explicit_name or "").strip() or review_display_name(org_id)
    if explicit_email and explicit_email.strip():
        candidate = explicit_email.strip().lower()
        if org_id == DEFAULT_ORGANIZATION_ID or _is_org_member_email(org_id, candidate):
            return candidate, name
        return None, name

    configured = _config_str("CHANGE_ORDER_REVIEWER_EMAIL").lower()
    if configured:
        if org_id == DEFAULT_ORGANIZATION_ID or _is_org_member_email(org_id, configured):
            return configured, name
        return None, name

    if org_id != DEFAULT_ORGANIZATION_ID:
        return None, name

    creator_norm = (creator_email or "").strip().lower()
    cc_raw = _config_str("OUTGOING_DOCUMENT_CC")
    candidates = [part.strip().lower() for part in cc_raw.split(",") if part.strip() and "@" in part]
    for addr in candidates:
        if addr != creator_norm:
            return addr, name
    return None, name


def change_order_review_fingerprint(
    change_order,
    *,
    on_file_signer_name: str = "",
    on_file_signer_email: str = "",
) -> str:
    """Deterministic fingerprint of the CO scope, pricing, and on-file recipient shown to the reviewer."""
    items_sig = "|".join(
        f"{item.id}:{item.description}:{item.quantity}:{item.unit}:{item.unit_price}:{item.total}"
        for item in sorted(change_order.items, key=lambda r: (r.id or 0))
    )
    include_receipts = get_include_receipts_and_invoices(change_order)
    attachments_sig = ""
    if include_receipts:
        from app.services.change_order_meta import list_project_supporting_invoices_and_receipts

        attachments_sig = "|".join(
            f"{att.source_kind}:{att.sha256}:{len(att.data)}"
            for att in list_project_supporting_invoices_and_receipts(change_order)
        )
    from app.services.change_order_meta import list_extra_pdfs

    attachments_sig += "|extra:" + ",".join(a.get("sha256", "") for a in list_extra_pdfs(change_order))
    raw = "||".join(
        [
            str(change_order.id),
            str(change_order.number or ""),
            str(change_order.title or ""),
            str(change_order.description or ""),
            str(change_order.reason or ""),
            str(change_order.notes or ""),
            "1" if include_receipts else "0",
            attachments_sig,
            str(change_order.subtotal),
            str(change_order.markup_percent),
            str(change_order.tax_percent),
            str(change_order.total),
            (on_file_signer_name or "").strip(),
            (on_file_signer_email or "").strip().lower(),
            items_sig,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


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


def _format_eastern_timestamp(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    try:
        from zoneinfo import ZoneInfo

        utc_dt = dt.replace(tzinfo=ZoneInfo("UTC")) if dt.tzinfo is None else dt
        local_dt = utc_dt.astimezone(ZoneInfo("America/Toronto"))
        tz_abbr = local_dt.tzname() or "ET"
        return local_dt.strftime(f"%d %b %Y, %I:%M %p {tz_abbr}").lstrip("0").replace(", 0", ", ")
    except Exception:
        return dt.strftime("%Y-%m-%d %H:%M UTC")


def _resolve_sender_display(
    *,
    sender_name: Optional[str] = None,
    creator_user_id: Optional[int] = None,
    creator_email: Optional[str] = None,
) -> str:
    cleaned = (sender_name or "").strip()
    if cleaned:
        return cleaned
    if creator_user_id is not None:
        user = db.session.get(User, creator_user_id)
        if user is not None:
            label = (getattr(user, "name", None) or getattr(user, "email", None) or "").strip()
            if label:
                return label
    if creator_email and creator_email.strip():
        return creator_email.strip()
    return "Office"


def send_change_order_review_notice_result(
    change_order,
    *,
    creator_user_id: Optional[int] = None,
    creator_email: Optional[str] = None,
    sender_name: Optional[str] = None,
    reviewer_email: Optional[str] = None,
    reviewer_name: Optional[str] = None,
    reminder_days_waiting: Optional[int] = None,
) -> ReviewNoticeResult:
    """Email the plain, click-by-click iPhone review-and-send notice and report exact outcome."""
    target_email, target_name = resolve_reviewer(
        organization_id=change_order.organization_id,
        creator_email=creator_email,
        explicit_email=reviewer_email,
        explicit_name=reviewer_name,
    )
    if not target_email:
        return ReviewNoticeResult(
            sent=False,
            recipient_email=None,
            message=None,
            error="No reviewer email is configured (set CHANGE_ORDER_REVIEWER_EMAIL).",
        )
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
    if reminder_days_waiting is not None:
        variables["reminder_days"] = int(reminder_days_waiting)
    try:
        msg = send_transactional_message(
            TEMPLATE_CO_REVIEW_NOTICE,
            target_email,
            variables=variables,
            related_type=RELATED_CHANGE_ORDER_REVIEW,
            related_id=str(change_order.id),
        )
    except Exception as exc:
        return ReviewNoticeResult(
            sent=False,
            recipient_email=target_email,
            message=None,
            error=str(exc) or "Email delivery raised an unexpected error.",
        )

    if msg is None:
        return ReviewNoticeResult(
            sent=False,
            recipient_email=target_email,
            message=None,
            error="Email transport returned no message record.",
        )
    if msg.status not in {STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED}:
        reason = (msg.error_code or msg.status or "Email not sent").strip()
        return ReviewNoticeResult(
            sent=False,
            recipient_email=target_email,
            message=msg,
            error=reason,
        )

    prior_count = (
        TransactionalMessage.query.filter(
            TransactionalMessage.template_id == TEMPLATE_CO_REVIEW_NOTICE,
            TransactionalMessage.related_type == RELATED_CHANGE_ORDER_REVIEW,
            TransactionalMessage.related_id == str(change_order.id),
            TransactionalMessage.status.in_((STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED)),
        ).count()
    )
    is_resend = prior_count > 1
    actor = _resolve_sender_display(
        sender_name=sender_name,
        creator_user_id=creator_user_id,
        creator_email=creator_email,
    )
    if reminder_days_waiting is not None:
        action = "review_reminder"
        summary = (f"Reminder emailed to {target_name}: waiting {int(reminder_days_waiting)} day(s) "
                   "for review and approval")
    else:
        action = "resent_for_review" if is_resend else "sent_for_review"
        summary = f"{'Resent' if is_resend else 'Sent'} to {target_name} for Review"
    record_change_order_history(
        change_order,
        actor=actor,
        action=action,
        summary=summary,
        changes=[
            {"field": "Reviewer", "before": "", "after": f"{target_name} ({target_email})"},
        ],
    )
    return ReviewNoticeResult(
        sent=True,
        recipient_email=target_email,
        message=msg,
        error=None,
    )


def _review_messages(change_order_id: int):
    return (
        TransactionalMessage.query.filter(
            TransactionalMessage.template_id == TEMPLATE_CO_REVIEW_NOTICE,
            TransactionalMessage.related_type == RELATED_CHANGE_ORDER_REVIEW,
            TransactionalMessage.related_id == str(change_order_id),
            TransactionalMessage.status.in_((STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED)),
        )
        .order_by(TransactionalMessage.id.asc())
        .all()
    )


def review_notice_change_order_ids() -> set:
    rows = (
        db.session.query(TransactionalMessage.related_id)
        .filter(
            TransactionalMessage.template_id == TEMPLATE_CO_REVIEW_NOTICE,
            TransactionalMessage.related_type == RELATED_CHANGE_ORDER_REVIEW,
            TransactionalMessage.status.in_((STATUS_ACCEPTED, STATUS_LOCAL_CAPTURED)),
        )
        .distinct()
        .all()
    )
    return {int(r[0]) for r in rows if str(r[0]).isdigit()}


def review_waiting(change_order, organization_id: str, *, now: Optional[datetime] = None,
                   signing_overlay=None) -> Optional[ReviewWaiting]:
    """Is this change order still waiting for the reviewer? None once it is sent to the customer, closed or never emailed."""
    from app.services.change_order_meta import get_review_hold

    if change_order is None or change_order.id is None or change_order.status not in REVIEWABLE_STATUSES:
        return None
    messages = _review_messages(change_order.id)
    if not messages:
        return None
    overlay = signing_overlay or overlay_for_change_order(change_order.id, organization_id)
    if overlay.request_id is not None and overlay.request_status in SENT_SIGNING_STATUSES:
        return None
    first, last = messages[0], messages[-1]
    first_at = first.created_at or datetime.utcnow()
    last_at = last.created_at or first_at
    days = max(0, ((now or datetime.utcnow()) - first_at).days)
    return ReviewWaiting(
        change_order_id=change_order.id,
        first_sent_at=first_at,
        last_sent_at=last_at,
        reviewer_email=(last.to_email or "").strip(),
        email_count=len(messages),
        days_waiting=days,
        hold=get_review_hold(change_order),
    )


def change_order_review_status_summary(
    change_order,
    organization_id: str,
    *,
    signing_overlay=None,
) -> Optional[dict[str, str]]:
    """Return persistent review/customer-send status for the office CO detail page."""
    if change_order is None or change_order.id is None:
        return None
    from app.models.signing import SigningParticipant, SigningRequest
    from app.services.change_order_meta import list_change_order_history
    from app.services.signing import overlay_for_change_order

    overlay = signing_overlay or overlay_for_change_order(change_order.id, organization_id)
    if overlay.request_id is not None and overlay.request_status in SENT_SIGNING_STATUSES:
        signing_req = db.session.get(SigningRequest, overlay.request_id)
        client_name = ""
        sender = "Office"
        sent_dt = None
        if signing_req is not None:
            sent_dt = signing_req.created_at
            raw_actor = (signing_req.created_by_identifier or "").strip()
            if "[mobile review]" in raw_actor:
                cleaned = raw_actor.replace("[mobile review]", "").strip()
                if "(" in cleaned:
                    cleaned = cleaned.split("(", 1)[0].strip()
                sender = cleaned or "Ben"
            elif raw_actor.endswith(" (via review link)"):
                sender = raw_actor[: -len(" (via review link)")].strip() or "Ben"
            elif raw_actor and not raw_actor.startswith("user:"):
                sender = raw_actor
            elif getattr(signing_req, "created_by_user_id", None) is not None:
                sender = _resolve_sender_display(creator_user_id=signing_req.created_by_user_id)
            signer_row = (
                SigningParticipant.query.filter_by(signing_request_id=signing_req.id)
                .order_by(SigningParticipant.sequence.asc(), SigningParticipant.id.asc())
                .first()
            )
            if signer_row is not None and (signer_row.invited_name or "").strip():
                client_name = signer_row.invited_name.strip()
        if not client_name:
            project = change_order.project
            client = project.client if project else None
            client_name = ((client.name or "").strip() if client else "") or "the customer"
        date_str = _format_eastern_timestamp(sent_dt)
        from app.services.signing_mail import EMAIL_NOT_SENT

        delivery = getattr(overlay, "email_delivery_label", None) or ""
        if overlay.request_status == "SENT" and delivery.startswith(EMAIL_NOT_SENT):
            label = f"Customer email not sent to {client_name}"
            detail = f"Attempted by {sender}" + (f" on {date_str}" if date_str else "")
            if "(" in delivery:
                detail += " · " + delivery[delivery.index("(") + 1:].rstrip(")")
            return {
                "state": "send_failed",
                "label": label,
                "detail": detail,
            }
        label = f"Sent to {client_name} by {sender}" + (f" on {date_str}" if date_str else "")
        return {
            "state": "sent_to_customer",
            "label": label,
            "detail": "",
        }

    waiting = review_waiting(change_order, organization_id, signing_overlay=overlay)
    review_msgs = _review_messages(change_order.id)
    if not review_msgs:
        return None

    latest_msg = review_msgs[-1]
    is_resend = len(review_msgs) >= 2
    sent_by = ""
    reviewer_name = review_display_name(organization_id)
    for entry in list_change_order_history(change_order):
        if entry.get("action") in ("sent_for_review", "resent_for_review"):
            sent_by = (entry.get("actor") or "").strip()
            if entry.get("action") == "resent_for_review":
                is_resend = True
            break

    time_str = _format_eastern_timestamp(getattr(latest_msg, "created_at", None))
    interval = review_reminder_days()
    if waiting is not None and waiting.hold is not None:
        who = (waiting.hold.get("by") or "").strip()
        return {
            "state": "on_hold",
            "label": f"On hold: not waiting for {reviewer_name}",
            "detail": "no reminders" + (f" · held by {who}" if who else ""),
            "held": True,
            "red": False,
            "can_hold": True,
        }
    label = f"{'Re-emailed' if is_resend else 'Emailed'} to {reviewer_name} for Review and Approval - waiting for {reviewer_name}"
    days = waiting.days_waiting if waiting is not None else 0
    detail_parts = [
        f"emailed {time_str}" if time_str else "",
        f"by {sent_by}" if sent_by else "",
        f"waiting {days} day{'s' if days != 1 else ''}" if days >= 1 else "",
        f"reminder every {interval} days until done" if interval > 0 else "",
    ]
    return {
        "state": "resent_to_ben" if is_resend else "sent_to_ben",
        "label": label,
        "detail": " · ".join(p for p in detail_parts if p),
        "held": False,
        "red": bool(waiting is not None and waiting.red),
        "can_hold": waiting is not None,
    }


def send_change_order_review_notice(
    change_order,
    *,
    creator_user_id: Optional[int] = None,
    creator_email: Optional[str] = None,
    sender_name: Optional[str] = None,
    reviewer_email: Optional[str] = None,
    reviewer_name: Optional[str] = None,
) -> Optional[TransactionalMessage]:
    """Compatibility wrapper returning the TransactionalMessage when sent, else None."""
    result = send_change_order_review_notice_result(
        change_order,
        creator_user_id=creator_user_id,
        creator_email=creator_email,
        sender_name=sender_name,
        reviewer_email=reviewer_email,
        reviewer_name=reviewer_name,
    )
    return result.message if result.sent else None


def _user_belongs_to_org(user_id: int, organization_id: str) -> bool:
    has_any_memberships = (
        UserMembership.query.filter_by(organization_id=organization_id).first() is not None
    )
    if not has_any_memberships:
        return True
    return (
        UserMembership.query.filter_by(
            organization_id=organization_id,
            user_id=user_id,
            is_active=True,
        ).first()
        is not None
    )


def _resolve_actor_user_id(
    organization_id: str,
    *,
    reviewer_email: Optional[str],
    creator_user_id: Optional[int],
) -> int:
    """Resolve the actor user_id strictly to the reviewer or CO creator within this org.

    Never falls back to an unrelated user or another organization.
    """
    if reviewer_email:
        user = User.query.filter(db.func.lower(User.email) == reviewer_email.strip().lower()).first()
        if user is not None and _user_belongs_to_org(user.id, organization_id):
            return user.id
    if creator_user_id:
        user = db.session.get(User, int(creator_user_id))
        if user is not None and _user_belongs_to_org(user.id, organization_id):
            return user.id
    raise ChangeOrderReviewError(
        "No matching office user account for the reviewer or creator in this organization; send from the office Change Order page."
    )


def cc_addresses_for_customer_email(signer_email: str = "", organization_id=None) -> tuple:
    """Active CC addresses that transactional_email will copy when CaliSIGN emails the customer (ORG-001 only)."""
    return office_copy_addresses(TEMPLATE_SIGNING_INVITATION, (signer_email or "").strip().lower(), organization_id)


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
    expected_fingerprint: Optional[str] = None,
    on_file_signer_name: str = "",
    on_file_signer_email: str = "",
    expiry_days: int = 14,
    channel: str = "mobile review",
):
    """Approve the Change Order (if Draft/Pending Approval) and send via existing CaliSIGN flow.

    ``channel`` says where the person pressed Send: Ben's review link ("mobile review") or the office page
    ("office page", Joel 19 Dec 2026: Ben must never be a blocker)."""
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        raise ChangeOrderReviewError("Change Order not found.")

    if change_order.status not in REVIEWABLE_STATUSES:
        raise ChangeOrderReviewError(
            f'This Change Order is "{change_order.status}" and cannot be approved or sent from a review link.'
        )

    if expected_fingerprint:
        current_fp = change_order_review_fingerprint(
            change_order,
            on_file_signer_name=on_file_signer_name,
            on_file_signer_email=on_file_signer_email,
        )
        if expected_fingerprint != current_fp:
            raise ChangeOrderReviewError(
                "This Change Order was updated after you opened it. Review the updated details below and confirm again before sending."
            )

    # Lock customer name/email to on-file values whenever already present on the project/client.
    resolved_signer_name = (on_file_signer_name or "").strip() or (signer_name or "").strip()
    resolved_signer_email = (on_file_signer_email or "").strip() or (signer_email or "").strip()

    client_name = (
        resolved_signer_name
        or (change_order.project.client.name if change_order.project and change_order.project.client else "")
        or "the client"
    )
    if not confirmed_ready:
        raise ChangeOrderReviewError(
            f'Tick "Confirm this is ready to send to {client_name}" before sending.'
        )

    if not resolved_signer_name or not resolved_signer_email:
        raise ChangeOrderReviewError("Enter both the customer's name and email address.")

    overlay = overlay_for_change_order(change_order.id, organization_id)
    if overlay.request_id is not None and overlay.request_status in {"SENT", "SIGNED", "EXECUTED"}:
        raise ChangeOrderReviewError("This Change Order has already been sent for signature.")

    if (
        change_order.status != "Approved"
        and change_order_is_extra_work(change_order)
        and change_order.approved_internal_direct_cost is None
    ):
        raise ChangeOrderReviewError(
            "This Extra Work Change Order needs its approved internal cost set in the office before it can be sent from mobile."
        )

    actor_user_id = _resolve_actor_user_id(
        organization_id,
        reviewer_email=reviewer_email,
        creator_user_id=creator_user_id,
    )
    actor_label = (reviewer_name or "Ben").strip()
    if reviewer_email:
        actor_identifier = f"{actor_label} ({reviewer_email}) [{channel}]"
    else:
        actor_identifier = f"{actor_label} [{channel}]"

    previous_status = change_order.status
    previous_approved_date = change_order.approved_date
    did_approve = False
    if change_order.status != "Approved":
        try:
            update_change_order_status(
                change_order,
                "Approved",
                organization_id=organization_id,
                approved_internal_direct_cost=(
                    change_order.approved_internal_direct_cost
                    if change_order.approved_internal_direct_cost is not None
                    else APPROVED_INTERNAL_DIRECT_COST_UNSET
                ),
            )
            did_approve = True
        except ChangeOrderServiceError as exc:
            raise ChangeOrderReviewError(str(exc)) from exc

    days = max(1, min(30, int(expiry_days or 14)))
    try:
        issued = office_send_change_order_for_signature(
            change_order.id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            actor_identifier=actor_identifier,
            invited_name=resolved_signer_name,
            invited_email=resolved_signer_email,
            countersign_required=True,
            expires_at=datetime.utcnow() + timedelta(days=days),
        )
    except (SigningServiceError, ValueError) as exc:
        if did_approve:
            change_order.status = previous_status
            change_order.approved_date = previous_approved_date
            db.session.commit()
        raise ChangeOrderReviewError(str(exc)) from exc

    record_change_order_history(
        change_order,
        actor=f"{actor_label} (via {'review link' if channel == 'mobile review' else channel})",
        action="approve_and_send",
        summary=f"Approved and sent to {resolved_signer_name} ({resolved_signer_email}) via CaliSIGN",
        changes=[
            {"field": "Status", "before": previous_status, "after": change_order.status},
            {"field": "Grand Total", "before": f"${change_order.total:.2f}", "after": f"${change_order.total:.2f}"},
            {
                "field": "Include receipts and invoices",
                "before": "On" if get_include_receipts_and_invoices(change_order) else "Off",
                "after": "On" if get_include_receipts_and_invoices(change_order) else "Off",
            },
        ],
    )
    return issued


def is_change_order_sent(change_order_id: int, organization_id: str) -> bool:
    overlay = overlay_for_change_order(change_order_id, organization_id)
    return overlay.request_id is not None and overlay.request_status in SENT_SIGNING_STATUSES


def is_change_order_editable_via_review_link(change_order, organization_id: str) -> bool:
    if change_order is None:
        return False
    if change_order.status not in EDITABLE_REVIEW_STATUSES:
        return False
    return not is_change_order_sent(change_order.id, organization_id)


def _require_editable_change_order(change_order_id: int, organization_id: str):
    change_order = get_change_order(change_order_id, organization_id=organization_id)
    if change_order is None:
        raise ChangeOrderReviewError("Change order not found.")
    if is_change_order_sent(change_order.id, organization_id):
        raise ChangeOrderReviewError("This change order has already been sent and can no longer be edited.")
    if change_order.status not in EDITABLE_REVIEW_STATUSES:
        raise ChangeOrderReviewError(
            f"This change order is {change_order.status} and can only be edited while Draft or Pending Approval."
        )
    return change_order


def _review_actor_label(reviewer_name: str) -> str:
    clean = (reviewer_name or "Ben").strip() or "Ben"
    return f"{clean} (via review link)"


def _signed_unit_price_value(raw_price, entry_type: str):
    try:
        amount = as_decimal(raw_price, default="0")
    except ChangeOrderServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc
    if (entry_type or "").strip().lower() == "credit":
        return -abs(amount)
    return amount


def update_change_order_details_via_review_link(
    change_order_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
    title: str,
    description: str,
    reason: str,
    notes: str,
    include_receipts_and_invoices: Optional[bool] = None,
):
    change_order = _require_editable_change_order(change_order_id, organization_id)
    before = {
        "Title": change_order.title or "",
        "Description": change_order.description or "",
        "Reason": change_order.reason or "",
        "Notes": change_order.notes or "",
    }
    try:
        update_change_order(
            change_order,
            title=title,
            description=description,
            reason=reason,
            notes=notes,
            organization_id=organization_id,
        )
    except ChangeOrderServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc

    after = {
        "Title": change_order.title or "",
        "Description": change_order.description or "",
        "Reason": change_order.reason or "",
        "Notes": change_order.notes or "",
    }
    changes = [
        {"field": field, "before": before[field], "after": after[field]}
        for field in ("Title", "Description", "Reason", "Notes")
        if before[field] != after[field]
    ]
    actor = _review_actor_label(reviewer_name)
    if changes:
        record_change_order_history(
            change_order,
            actor=actor,
            action="edit_details",
            summary="Updated Change Order details",
            changes=changes,
        )
    if include_receipts_and_invoices is not None:
        set_include_receipts_and_invoices(
            change_order,
            bool(include_receipts_and_invoices),
            actor=actor,
        )
    return change_order


def add_change_order_item_via_review_link(
    change_order_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
    description: str,
    quantity,
    unit: str,
    unit_price,
    entry_type: str = "charge",
):
    change_order = _require_editable_change_order(change_order_id, organization_id)
    before_total = f"${change_order.total:.2f}"
    signed_price = _signed_unit_price_value(unit_price, entry_type)
    try:
        item = add_change_order_item(
            change_order,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_price=signed_price,
            organization_id=organization_id,
        )
    except ChangeOrderServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc

    after_total = f"${change_order.total:.2f}"
    record_change_order_history(
        change_order,
        actor=_review_actor_label(reviewer_name),
        action="add_item",
        summary=f"Added line item: {item.description}",
        changes=[
            {
                "field": "Line Item",
                "before": "(none)",
                "after": f"{item.description} — {item.quantity} {item.unit} @ ${item.unit_price:.2f} = ${item.total:.2f}",
            },
            {"field": "Grand Total", "before": before_total, "after": after_total},
        ],
    )
    return item


def update_change_order_item_via_review_link(
    change_order_id: int,
    item_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
    description: str,
    quantity,
    unit: str,
    unit_price,
    entry_type: str = "charge",
):
    change_order = _require_editable_change_order(change_order_id, organization_id)
    item = next((row for row in change_order.items if row.id == int(item_id)), None)
    if item is None:
        raise ChangeOrderReviewError("Line item not found on this change order.")

    before_total = f"${change_order.total:.2f}"
    before_item = f"{item.description} — {item.quantity} {item.unit} @ ${item.unit_price:.2f} = ${item.total:.2f}"
    signed_price = _signed_unit_price_value(unit_price, entry_type)
    try:
        update_change_order_item(
            item,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_price=signed_price,
            organization_id=organization_id,
        )
    except ChangeOrderServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc

    after_item = f"{item.description} — {item.quantity} {item.unit} @ ${item.unit_price:.2f} = ${item.total:.2f}"
    after_total = f"${change_order.total:.2f}"
    if before_item != after_item or before_total != after_total:
        record_change_order_history(
            change_order,
            actor=_review_actor_label(reviewer_name),
            action="edit_item",
            summary=f"Edited line item: {item.description}",
            changes=[
                {"field": "Line Item", "before": before_item, "after": after_item},
                {"field": "Grand Total", "before": before_total, "after": after_total},
            ],
        )
    return item


def delete_change_order_item_via_review_link(
    change_order_id: int,
    item_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
):
    change_order = _require_editable_change_order(change_order_id, organization_id)
    item = next((row for row in change_order.items if row.id == int(item_id)), None)
    if item is None:
        raise ChangeOrderReviewError("Line item not found on this change order.")

    before_total = f"${change_order.total:.2f}"
    before_item = f"{item.description} — {item.quantity} {item.unit} @ ${item.unit_price:.2f} = ${item.total:.2f}"
    try:
        delete_change_order_item(item, organization_id=organization_id)
    except ChangeOrderServiceError as exc:
        raise ChangeOrderReviewError(str(exc)) from exc

    after_total = f"${change_order.total:.2f}"
    record_change_order_history(
        change_order,
        actor=_review_actor_label(reviewer_name),
        action="delete_item",
        summary=f"Deleted line item: {before_item.split(' — ')[0]}",
        changes=[
            {"field": "Line Item", "before": before_item, "after": "(deleted)"},
            {"field": "Grand Total", "before": before_total, "after": after_total},
        ],
    )
    return change_order


def toggle_include_receipts_via_review_link(
    change_order_id: int,
    *,
    organization_id: str,
    reviewer_name: str,
    enabled: bool,
) -> bool:
    change_order = _require_editable_change_order(change_order_id, organization_id)
    return set_include_receipts_and_invoices(
        change_order,
        bool(enabled),
        actor=_review_actor_label(reviewer_name),
    )


def send_due_review_reminders(*, now: Optional[datetime] = None, organization_id: Optional[str] = None) -> dict:
    """Email the reviewer again for every change order still waiting for him, once per interval. Safe to run often."""
    summary = {"sent": 0, "failed": 0, "held": 0, "off": review_reminder_days() <= 0}
    interval = review_reminder_days()
    if interval <= 0:
        return summary
    now = now or datetime.utcnow()
    ids = review_notice_change_order_ids()
    for co_id in sorted(ids):
        change_order = _change_order_by_id(co_id, organization_id)
        if change_order is None:
            continue
        waiting = review_waiting(change_order, change_order.organization_id, now=now)
        if waiting is None:
            continue
        if waiting.hold is not None:
            summary["held"] += 1
            continue
        if now - waiting.last_sent_at < timedelta(days=interval):
            continue
        result = send_change_order_review_notice_result(
            change_order,
            sender_name="CalibraytAI (automatic)",
            reviewer_email=waiting.reviewer_email or None,
            reminder_days_waiting=waiting.days_waiting,
        )
        summary["sent" if result.sent else "failed"] += 1
    return summary


def _change_order_by_id(change_order_id: int, organization_id: Optional[str]):
    from app.project_controls.models import ChangeOrder

    row = db.session.get(ChangeOrder, change_order_id)
    if row is None or (organization_id and row.organization_id != organization_id):
        return None
    return row


# ------------------------------------------------------------------ background reminder sweeper
_reminder_lock = threading.Lock()
_reminder_started = False


def start_reminder_sweeper(app) -> bool:
    """One daemon thread per web process that checks hourly for change orders still waiting on the reviewer.
    Off in tests; on when CO_REMINDERS_AUTORUN is 1/on/true/yes. (A Render cron job cannot be used: the SQLite
    database lives on the web service's disk.)"""
    global _reminder_started
    setting = str(app.config.get("CO_REMINDERS_AUTORUN") or os.environ.get("CO_REMINDERS_AUTORUN") or "").strip().lower()
    if app.config.get("TESTING") or setting not in ("1", "on", "true", "yes"):
        return False
    with _reminder_lock:
        if _reminder_started:
            return False
        _reminder_started = True
    try:
        interval = max(60, int(app.config.get("CO_REMINDERS_CHECK_SECONDS") or os.environ.get("CO_REMINDERS_CHECK_SECONDS") or 3600))
    except (TypeError, ValueError):
        interval = 3600

    def run():
        time.sleep(60)
        while True:
            try:
                with app.app_context():
                    send_due_review_reminders()
                    from app.services import co_signing_followup

                    co_signing_followup.send_due_reminders()
                    from app.services import start_reminder

                    start_reminder.send_due_start_reminders()
                    db.session.remove()
            except Exception:
                logging.getLogger(__name__).exception("change-order reminder sweeper")
            time.sleep(interval)

    threading.Thread(target=run, name="co-reminders", daemon=True).start()
    return True
