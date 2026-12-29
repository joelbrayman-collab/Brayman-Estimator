"""Estimate sign-off → proposal → client link → Accept Proposal → contract (Joel, 17 Oct 2026).

1. The estimator signs off the estimate. Sign-off needs approved costing and the
   current company pricing, locks the version and builds its proposal from it.
2. The proposal reaches the client only as a CalibraytAI link. Sending it issues
   the proposal (with the existing issue checks) and marks the estimate Issued.
3. The client ticks Accept Proposal, types their name and selects Accept
   Proposal; or the office records an acceptance given by phone, email or in person.
4. Acceptance marks the proposal and the estimate version Accepted and generates
   the contract, which then waits for one office Send click.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from app import db
from app.models.estimate import EstimateVersion
from app.models.proposal import Proposal
from app.models.proposal_acceptance import (
    ACCEPTANCE_RECORDED_BY_OFFICE,
    ACCEPTANCE_VIA_CLIENT_LINK,
    OFFICE_ACCEPTANCE_CHANNELS,
    ProposalAcceptance,
    ProposalClientLink,
    ProposalDecline,
)
from app.services.proposals import (
    ProposalServiceError,
    create_proposal,
    get_default_template,
    get_active_templates,
    proposal_issue_blockers,
    update_proposal,
)

DEFAULT_LINK_DAYS = 30
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CREDENTIAL_RE = re.compile(r"^([A-Za-z0-9_-]{8,40})\.([A-Za-z0-9_-]{20,80})$")

LINK_INVALID = "This proposal link is not valid. Ask Brayman Construction for the current link."
LINK_EXPIRED = "This proposal link has expired. Ask Brayman Construction for a new link."
LINK_REPLACED = "This proposal link has been replaced or withdrawn. Ask Brayman Construction for the current link."


class ProposalAcceptanceError(ProposalServiceError):
    """A sign-off, send or acceptance step that cannot be completed."""


@dataclass(frozen=True)
class SentProposal:
    link: ProposalClientLink
    path: str
    mail_message: object
    # Ben's approval for customer issue at the moment of sending (internal_approval.customer_issue_status), shown to
    # the office; informational only (no block: Joel has not made that rule). None when it could not be read.
    authorization: Optional[dict] = None
    # Set when the link's expiry was set to the approved estimate's validity date (review SF1), in words.
    validity_note: str = ""


def _hash(secret: str) -> str:
    return hashlib.sha256((secret or "").encode("utf-8")).hexdigest()


def proposal_link_path(lookup_key: str, secret: str) -> str:
    return f"/proposal/{lookup_key}.{secret}"


def proposal_content_sha256(proposal: Proposal) -> str:
    """Fingerprint of what the client is accepting: numbers, terms and every line."""
    lines = []
    for section in proposal.sections:
        for item in section.line_items:
            lines.append([section.name, item.description, str(item.quantity), item.unit,
                          str(item.unit_price), str(item.extended_price), item.item_type])
    payload = {
        "number": proposal.proposal_number,
        "title": proposal.title,
        "client": proposal.client_name,
        "project": proposal.project_name,
        "address": proposal.project_address,
        "subtotal": str(proposal.subtotal),
        "tax": str(proposal.tax_amount),
        "total": str(proposal.total),
        "terms": [proposal.exclusions, proposal.clarifications, proposal.schedule_text,
                  proposal.payment_terms, proposal.warranty_text, proposal.acceptance_text],
        "valid_until": str(proposal.valid_until or ""),
        "lines": lines,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _advance_stage(proposal: Proposal, stage: str, *, event: str) -> None:
    from app.services.project_stage import advance_project_stage

    estimate = proposal.estimate
    if estimate is not None and estimate.project is not None:
        advance_project_stage(estimate.project, stage, event=event)


# ---------------------------------------------------------------- 1. Sign-off

def estimate_sign_off_blockers(version: EstimateVersion) -> list[str]:
    blockers = list(proposal_issue_blockers(version))
    if not version.estimate or not version.estimate.project:
        blockers.append("The estimate is not on a project.")
    return blockers


def sign_off_estimate(version: EstimateVersion, *, user) -> Proposal:
    """Lock the version, record who signed it off, and build its proposal."""
    if version.signed_off_at is not None:
        raise ProposalAcceptanceError("This estimate is already signed off.")
    if version.status in ("Rejected", "Superseded"):
        raise ProposalAcceptanceError(f"A {version.status.lower()} estimate cannot be signed off.")
    blockers = estimate_sign_off_blockers(version)
    if blockers:
        raise ProposalAcceptanceError("The estimate cannot be signed off yet. " + " ".join(blockers))
    estimate = version.estimate
    org_id = estimate.project.organization_id
    template = get_default_template(organization_id=org_id) or next(iter(get_active_templates(organization_id=org_id)), None)
    if template is None:
        raise ProposalAcceptanceError("Create an active proposal template before signing off an estimate.")
    version.signed_off_at = datetime.utcnow()
    version.signed_off_by_user_id = getattr(user, "id", None)
    version.signed_off_by_name = (getattr(user, "display_name", None) or getattr(user, "email", "") or "").strip()[:160]
    version.is_locked = True
    if version.status == "Draft":
        version.status = "In Review"
    db.session.flush()
    # Gate 1 (30 Oct 2026): the immutable approval record, with the frozen summary of what was approved.
    from app.services.estimate_approval import record_approval

    approval = record_approval(version, user=user, actor_name=version.signed_off_by_name)
    existing = (
        Proposal.query.filter(Proposal.estimate_version_id == version.id,
                              Proposal.status.in_(("Draft", "Ready")))
        .order_by(Proposal.id.desc()).first()
    )
    if existing is not None:
        from app.services.proposals import _require_prices_from_current_pricing

        try:
            _require_prices_from_current_pricing(existing)
        except ProposalServiceError:
            existing = None  # an early draft with old prices is left alone; a new proposal is built
    if existing is not None:
        db.session.commit()
        _file_internal_summary(version, approval, user)
        return existing
    try:
        proposal = create_proposal(estimate=estimate, version=version, template=template,
                                   status="Ready", organization_id=org_id)
    except ProposalServiceError:
        db.session.rollback()
        raise
    _file_internal_summary(version, approval, user)
    return proposal


def _file_sent_summary(version, proposal, user, number=None) -> None:
    """Every price sent to the client is kept as a numbered revision (REV1, REV2, ...) with its Internal Project
    Financial Summary filed in Documents (Joel, 2 Nov 2026). The send is already committed; filing never undoes it."""
    import logging

    from app.services.internal_financial_summary import file_sent_summary

    try:
        file_sent_summary(version, proposal, user=user, number=number)
    except Exception:  # noqa: BLE001 - filing never undoes a send
        db.session.rollback()
        logging.getLogger(__name__).exception("Sent Internal Project Financial Summary not filed for proposal %s",
                                              getattr(proposal, "id", None))


def _file_internal_summary(version, approval, user) -> None:
    """File the approved Internal Project Financial Summary in the project's Documents (2 Nov 2026). The approval
    is already committed; if filing fails, the approval stands and the summary can still be opened from the frozen
    figures (Review This Estimate), so the failure is logged rather than undoing the approval."""
    import logging

    from app.services.internal_financial_summary import file_approved_summary

    try:
        file_approved_summary(version, approval, user=user)
    except Exception:  # noqa: BLE001 - filing never undoes an approval
        db.session.rollback()
        logging.getLogger(__name__).exception("Internal Project Financial Summary not filed for version %s",
                                              getattr(version, "id", None))


# ---------------------------------------------------------------- 2. Send

def _version_signed_off(proposal: Proposal) -> bool:
    version = proposal.estimate_version
    return version is not None and version.signed_off_at is not None


def proposal_send_blockers(proposal: Proposal) -> list[str]:
    if proposal.status == "Accepted":
        return ["This proposal is already accepted."]
    if proposal.status not in ("Draft", "Ready", "Issued"):
        return [f"A {proposal.status.lower()} proposal cannot be sent."]
    blockers = []
    if not _version_signed_off(proposal):
        blockers.append("Sign off the estimate first.")
    blockers.extend(proposal_issue_blockers(proposal.estimate_version))
    from app.services.proposals import proposal_draft_wording_blockers

    blockers.extend(proposal_draft_wording_blockers(proposal))
    return blockers


def current_link(proposal: Proposal) -> Optional[ProposalClientLink]:
    return (
        ProposalClientLink.query.filter_by(proposal_id=proposal.id, revoked_at=None)
        .order_by(ProposalClientLink.id.desc()).first()
    )


def _derive_proposal_secret(proposal_id: int, lookup_key: str) -> str:
    """Derive a 256-bit URL-safe secret bound to (proposal_id, lookup_key) so superseded proposal links
    can safely redirect on GET to the active link without storing raw secrets at rest."""
    from flask import current_app

    key_raw = (current_app.config.get("SECRET_KEY") or "").encode("utf-8")
    if not key_raw:
        return secrets.token_urlsafe(32)
    digest = hmac.new(
        key_raw,
        f"proposal-link:{proposal_id}:{lookup_key}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def active_proposal_redirect_path(link: ProposalClientLink) -> Optional[str]:
    """Return the active /proposal/<credential> path if deterministically derivable, else None."""
    key = (link.lookup_key or "").strip()
    if not key or not link.token_hash:
        return None
    derived = _derive_proposal_secret(link.proposal_id, key)
    if not derived or not secrets.compare_digest(link.token_hash, _hash(derived)):
        return None
    return proposal_link_path(key, derived)


def send_proposal_to_client(proposal: Proposal, *, user, client_name: str, client_email: str,
                            days: int = DEFAULT_LINK_DAYS) -> SentProposal:
    name = (client_name or "").strip()
    email = (client_email or "").strip().lower()
    if not name:
        raise ProposalAcceptanceError("Enter the client's name.")
    if not _EMAIL_RE.match(email):
        raise ProposalAcceptanceError("Enter a valid client email.")
    blockers = proposal_send_blockers(proposal)
    if blockers:
        raise ProposalAcceptanceError("The proposal cannot be sent yet. " + " ".join(blockers))
    authorization = _customer_issue_status(proposal)  # read before anything changes; never a block
    days = days if isinstance(days, int) and 1 <= days <= 90 else DEFAULT_LINK_DAYS
    expires_at, validity_note = _issue_expiry(proposal, authorization, datetime.utcnow() + timedelta(days=days), days)
    if proposal.status != "Issued":
        update_proposal(proposal, status="Issued")
    version = proposal.estimate_version
    if version.status not in ("Issued", "Accepted"):
        version.status = "Issued"
        version.is_locked = True
    now = datetime.utcnow()
    for old in ProposalClientLink.query.filter_by(proposal_id=proposal.id, revoked_at=None):
        old.revoked_at = now
    lookup_key = secrets.token_urlsafe(16)
    while ProposalClientLink.query.filter_by(lookup_key=lookup_key).first() is not None:
        lookup_key = secrets.token_urlsafe(16)
    secret = _derive_proposal_secret(proposal.id, lookup_key)
    link = ProposalClientLink(
        organization_id=proposal.organization_id,
        proposal_id=proposal.id,
        lookup_key=lookup_key,
        token_hash=_hash(secret),
        sent_to_name=name[:160],
        sent_to_email=email[:255],
        sent_by_user_id=getattr(user, "id", None),
        sent_by_name=((getattr(user, "display_name", None) or getattr(user, "email", "")) or "Office").strip()[:160],
        sent_at=now,
        expires_at=expires_at,
        view_count=0,
    )
    db.session.add(link)
    _advance_stage(proposal, "Proposal Sent", event="proposal sent to the client")
    db.session.commit()
    # What the client receives now, against what Ben approved (re-rendered, never cached).
    authorization = _customer_issue_status(proposal, fresh=True)
    paired = authorization["revision"].revision_number if authorization and authorization.get("authorized") else None
    _file_sent_summary(version, proposal, user, number=paired)
    path = proposal_link_path(lookup_key, secret)
    message = _send_mail(proposal, link, path)
    return SentProposal(link=link, path=path, mail_message=message, authorization=authorization,
                        validity_note=validity_note if authorization and authorization.get("authorized") else "")


def _issue_expiry(proposal, authorization, requested, requested_days=None):
    """Review SF1: when the estimate is authorized, the link's expiry that makes the client read exactly the approved
    validity date (internal_approval.issue_link_expiry); otherwise the expiry asked for. Never blocks a send."""
    import logging

    if not authorization or not authorization.get("authorized"):
        return requested, ""
    from app.services.internal_approval import issue_link_expiry, revision_validity

    try:
        revision = authorization["revision"]
        approved = revision_validity(revision)
        expires_at, adjusted = issue_link_expiry(proposal, approved, requested)
    except Exception:  # noqa: BLE001 - the send goes ahead as asked; the status then reports any difference
        logging.getLogger(__name__).exception("Approved validity date not applied for proposal %s", proposal.id)
        return requested, ""
    note = ""
    if adjusted:
        # Review m-ii (a decision for Joel): the requested and the applied link length, plainly.
        from app.services.local_time import local_date, local_today

        applied_days = (local_date(expires_at) - local_today()).days
        asked = f"a {requested_days}-day link" if requested_days else "a link"
        note = (f"You asked for {asked}; the link applied is {applied_days} day{'s' if applied_days != 1 else ''}, "
                f"valid until {approved.strftime('%B %d, %Y').replace(' 0', ' ')}, the date in the estimate approved "
                f"as {revision.display_name}, so the client receives exactly the approved estimate.")
    return expires_at, note


def _customer_issue_status(proposal, fresh=False):
    """Ben's approval for customer issue (3 Nov 2026), or None if it cannot be read. Never blocks a send."""
    import logging

    from app.services.internal_approval import customer_issue_status

    try:
        return customer_issue_status(proposal, fresh=fresh)
    except Exception:  # noqa: BLE001 - the status is information; the send goes ahead as it always did
        logging.getLogger(__name__).exception("Customer issue status not read for proposal %s", proposal.id)
        return None


def reminder_context(proposal):
    """Only follow up on a delivered, still actionable invitation."""
    from app.models.transactional_message import TransactionalMessage
    from app.services.local_time import local_today
    from app.services.signing_mail import message_was_delivered

    if proposal.status != "Issued" or acceptance_for(proposal) or decline_for(proposal):
        return None
    link = current_link(proposal)
    if (not link or link.organization_id != proposal.organization_id
            or not link.expires_at or link.expires_at <= datetime.utcnow()
            or client_valid_until(proposal, link) < local_today()
            or not message_was_delivered(proposal_mail_message(link))):
        return None
    last = TransactionalMessage.query.filter_by(
        related_type="proposal_reminder", related_id=str(link.id)
    ).order_by(TransactionalMessage.id.desc()).first()
    return dict(link=link, include_link=bool(active_proposal_redirect_path(link)),
                last=last, version=f"{link.id}-{last.id if last else 0}")


def _send_mail(proposal, link, path, *, reminder=None):
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION
    from app.services.signing_mail import public_signing_url
    from app.services.transactional_email import send_transactional_message

    org = db.session.get(Organization, proposal.organization_id)
    try:
        return send_transactional_message(
            TEMPLATE_PROPOSAL_INVITATION,
            link.sent_to_email,
            variables={
                "organization_id": proposal.organization_id,
                "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None) or "Brayman Construction"),
                "client_name": link.sent_to_name,
                "project_name": (proposal.project_name or "").strip(),
                "proposal_number": (proposal.proposal_number or "").strip(),
                "total_display": f"${float(proposal.total):,.2f}" if proposal.total is not None else "",
                "document_label": f"{proposal.proposal_number} — {proposal.title}",
                "expires_display": link.expires_at.strftime("%B %d, %Y").replace(" 0", " "),
                "invitation_url": public_signing_url(path) if path else "",
                **(reminder or {}),
            },
            related_type="proposal_reminder" if reminder else "proposal_client_link",
            related_id=link.id,
        )
    except Exception:
        return None


# ---------------------------------------------------------------- 3. Client link

def resolve_link(
    credential: str,
    *,
    record_view: bool = True,
    allow_superseding: bool = False,
) -> ProposalClientLink:
    match = _CREDENTIAL_RE.fullmatch((credential or "").strip())
    if match is None:
        raise ProposalAcceptanceError(LINK_INVALID)
    link = ProposalClientLink.query.filter_by(lookup_key=match.group(1)).first()
    if link is None or not secrets.compare_digest(link.token_hash, _hash(match.group(2))):
        raise ProposalAcceptanceError(LINK_INVALID)
    # A link the client has answered (accepted or declined) keeps showing that answer.
    answered = acceptance_for(link.proposal) is not None or decline_on_link(link) is not None
    now = datetime.utcnow()
    if (link.revoked_at is not None or link.expires_at <= now) and not answered:
        active = current_link(link.proposal) if allow_superseding else None
        same_recipient = (
            active is not None
            and (active.sent_to_email or "").strip().lower() == (link.sent_to_email or "").strip().lower()
        )
        if (
            active is not None
            and active.id != link.id
            and same_recipient
            and active.expires_at > now
            and active_proposal_redirect_path(active) is not None
        ):
            link = active
        elif link.revoked_at is not None:
            raise ProposalAcceptanceError(LINK_REPLACED)
        else:
            raise ProposalAcceptanceError(LINK_EXPIRED)
    if record_view:
        now = datetime.utcnow()
        link.first_viewed_at = link.first_viewed_at or now
        link.last_viewed_at = now
        link.view_count = (link.view_count or 0) + 1
        db.session.commit()
    return link


def client_valid_until(proposal: Proposal, link: Optional[ProposalClientLink]):
    """The date the client reads as "Valid until" on their proposal link (defect 1, 21 Oct 2026).

    The link's expiry is what the code enforces: after it the client can no longer accept
    (resolve_link refuses an expired link). So the link's expiry date, on the company's calendar,
    is the governing date. When the proposal itself states an earlier validity date, that earlier
    date is the offer's own term and is shown instead.
    """
    from app.services.local_time import local_date

    dates = [d for d in (proposal.valid_until if proposal is not None else None,
                         local_date(link.expires_at) if link is not None and link.expires_at else None)
             if d is not None]
    return min(dates) if dates else None


def acceptance_for(proposal: Proposal) -> Optional[ProposalAcceptance]:
    if proposal is None:
        return None
    return ProposalAcceptance.query.filter_by(proposal_id=proposal.id).first()


def decline_for(proposal: Proposal) -> Optional[ProposalDecline]:
    if proposal is None:
        return None
    return ProposalDecline.query.filter_by(proposal_id=proposal.id).first()


def decline_on_link(link: ProposalClientLink) -> Optional[ProposalDecline]:
    """The decline given on this very link (a later, replaced link does not show it)."""
    return ProposalDecline.query.filter_by(proposal_id=link.proposal_id, link_id=link.id).first()


def decline_via_link(credential: str, *, confirmed_name: str, reason: str,
                     client_ip: Optional[str], user_agent: Optional[str]) -> ProposalDecline:
    """The client declines on the link: recorded with the acceptance evidence; no contract (21 Oct 2026)."""
    link = resolve_link(credential, record_view=False)
    proposal = link.proposal
    if acceptance_for(proposal) is not None:
        raise ProposalAcceptanceError("This proposal has already been accepted.")
    if decline_for(proposal) is not None:
        raise ProposalAcceptanceError("This proposal has already been declined.")
    if link.revoked_at is not None or proposal.status != "Issued":
        raise ProposalAcceptanceError(LINK_REPLACED)
    name = (confirmed_name or "").strip()
    if not name:
        raise ProposalAcceptanceError("Type your full name to decline the proposal.")
    now = datetime.utcnow()
    decline = ProposalDecline(
        organization_id=proposal.organization_id,
        proposal_id=proposal.id,
        link_id=link.id,
        declined_name=name[:160],
        declined_email=link.sent_to_email,
        declined_at=now,
        reason=(reason or "").strip()[:2000] or None,
        client_ip=(client_ip or "")[:64] or None,
        user_agent=(user_agent or "")[:255] or None,
        proposal_content_sha256=proposal_content_sha256(proposal),
    )
    db.session.add(decline)
    db.session.flush()
    update_proposal(proposal, status="Rejected")  # commits
    for row in ProposalClientLink.query.filter_by(proposal_id=proposal.id, revoked_at=None):
        row.revoked_at = now  # the link is used up
    db.session.commit()
    _notify_office_of_decline(proposal, decline, link)
    return decline


def _notify_office_of_decline(proposal, decline, link) -> None:
    """Email the person who sent the proposal. A notice never undoes the decline."""
    from app.models.transactional_message import TEMPLATE_DELIVERY_SCHEDULE
    from app.models.user import User
    from app.services.signing_mail import public_signing_url
    from app.services.transactional_email import send_transactional_message

    user = db.session.get(User, link.sent_by_user_id) if link.sent_by_user_id else None
    if user is None or not getattr(user, "email", None):
        return
    body = (f"{decline.declined_name} declined proposal {proposal.proposal_number} — {proposal.title}"
            + (f". Reason: {decline.reason}" if decline.reason else ". No reason given."))
    try:
        send_transactional_message(
            TEMPLATE_DELIVERY_SCHEDULE,
            user.email,
            variables={"subject": f"Proposal {proposal.proposal_number} declined", "body": body,
                       "link": public_signing_url(f"/proposals/{proposal.id}#client-acceptance")},
            related_type="proposal_decline",
            related_id=decline.id,
        )
    except Exception:
        pass


def parse_requested_start(raw) -> "date":
    """The start date the client typed, as a date. Required: Accept cannot go through without it."""
    from datetime import date as _date

    text = (raw or "").strip()
    if not text:
        raise ProposalAcceptanceError("Tell us when your project will be ready to start.")
    try:
        day = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise ProposalAcceptanceError("Enter the date as a date, for example 2027-03-15.") from None
    if day < _date.today() - timedelta(days=1):
        raise ProposalAcceptanceError("The ready-to-start date cannot be in the past.")
    return day


def accept_via_link(credential: str, *, confirmed_name: str, accepted: bool,
                    client_ip: Optional[str], user_agent: Optional[str], requested_start=None) -> ProposalAcceptance:
    link = resolve_link(credential, record_view=False)
    proposal = link.proposal
    if acceptance_for(proposal) is not None:
        raise ProposalAcceptanceError("This proposal has already been accepted.")
    if link.revoked_at is not None:
        raise ProposalAcceptanceError(LINK_REPLACED)
    if not accepted:
        raise ProposalAcceptanceError("Tick the box to accept the proposal.")
    name = (confirmed_name or "").strip()
    if not name:
        raise ProposalAcceptanceError("Type your full name to accept the proposal.")
    start = parse_requested_start(requested_start)
    if proposal.status != "Issued":
        raise ProposalAcceptanceError(LINK_REPLACED)
    return _complete_acceptance(
        proposal,
        requested_start_date=start,
        method=ACCEPTANCE_VIA_CLIENT_LINK,
        link=link,
        accepted_name=name,
        accepted_email=link.sent_to_email,
        client_ip=(client_ip or "")[:64] or None,
        user_agent=(user_agent or "")[:255] or None,
        contract_actor=f"{link.sent_by_name} (generated on client acceptance)",
    )


def record_office_acceptance(proposal: Proposal, *, user, channel: str, client_name: str,
                             note: str) -> ProposalAcceptance:
    if acceptance_for(proposal) is not None:
        raise ProposalAcceptanceError("This proposal has already been accepted.")
    if proposal.status != "Issued":
        raise ProposalAcceptanceError("Send the proposal to the client before recording an acceptance.")
    if channel not in OFFICE_ACCEPTANCE_CHANNELS:
        raise ProposalAcceptanceError("Choose how the client accepted.")
    name = (client_name or "").strip()
    if not name:
        raise ProposalAcceptanceError("Enter the name of the person who accepted.")
    detail = (note or "").strip()
    if not detail:
        raise ProposalAcceptanceError("Add a note: when and how the client accepted.")
    actor = ((getattr(user, "display_name", None) or getattr(user, "email", "")) or "Office").strip()[:160]
    link = current_link(proposal)
    return _complete_acceptance(
        proposal,
        method=ACCEPTANCE_RECORDED_BY_OFFICE,
        link=link,
        accepted_name=name,
        accepted_email=link.sent_to_email if link else None,
        office_channel=channel,
        office_note=detail,
        recorded_by_user_id=getattr(user, "id", None),
        recorded_by_name=actor,
        contract_actor=actor,
    )


def _complete_acceptance(proposal, *, method, link, accepted_name, accepted_email,
                         contract_actor, office_channel=None, office_note=None,
                         recorded_by_user_id=None, recorded_by_name=None,
                         client_ip=None, user_agent=None, requested_start_date=None) -> ProposalAcceptance:
    now = datetime.utcnow()
    acceptance = ProposalAcceptance(
        organization_id=proposal.organization_id,
        proposal_id=proposal.id,
        method=method,
        link_id=link.id if link else None,
        accepted_name=accepted_name[:160],
        accepted_email=accepted_email,
        accepted_at=now,
        office_channel=office_channel,
        office_note=office_note,
        recorded_by_user_id=recorded_by_user_id,
        recorded_by_name=recorded_by_name,
        client_ip=client_ip,
        user_agent=user_agent,
        proposal_content_sha256=proposal_content_sha256(proposal),
        requested_start_date=requested_start_date,
    )
    db.session.add(acceptance)
    db.session.flush()
    update_proposal(proposal, status="Accepted")  # commits
    version = proposal.estimate_version
    version.status = "Accepted"
    version.is_locked = True
    for row in ProposalClientLink.query.filter_by(proposal_id=proposal.id, revoked_at=None):
        if link is None or row.id != link.id:
            row.revoked_at = now
    _advance_stage(proposal, "Contracted", event="proposal accepted")
    db.session.commit()
    from app.services.accounting_project_sync import project_changed

    project_changed(proposal.estimate_version.estimate.project if proposal.estimate_version else None)
    _generate_contract(acceptance, actor=contract_actor)
    send_accepted_alert(db.session.get(ProposalAcceptance, acceptance.id))
    return acceptance


def _generate_contract(acceptance: ProposalAcceptance, *, actor: str) -> None:
    from app.services.brayman_v1_contract_presentation import brayman_v1_presentation_master
    from app.services.contract_generation import generate_project_contract

    proposal = acceptance.proposal
    version = proposal.estimate_version
    try:
        result = generate_project_contract(
            version.estimate.project_id,
            version.id,
            organization_id=proposal.organization_id,
            presentation_master=brayman_v1_presentation_master(),
            actor_identifier=actor or "Brayman Construction",
            actor_kind="HUMAN",
            proposal_id=proposal.id,
            commit=False,
        )
        acceptance = db.session.get(ProposalAcceptance, acceptance.id)
        if result.generated:  # the contract and the acceptance's pointer are saved together
            acceptance.contract_id = result.contract_id
            acceptance.contract_block_code = None
            db.session.commit()
            return
        db.session.rollback()
    except Exception:  # never undo the client's acceptance because a contract step failed
        db.session.rollback()
        acceptance = db.session.get(ProposalAcceptance, acceptance.id)
        acceptance.contract_block_code = "CONTRACT_GENERATION_ERROR"
        db.session.commit()
        return
    acceptance = db.session.get(ProposalAcceptance, acceptance.id)
    if result.generated:
        acceptance.contract_id = result.contract_id
        acceptance.contract_block_code = None
    else:
        acceptance.contract_block_code = (result.block_code or "NOT_GENERATED")[:80]
    db.session.commit()


def acceptance_for_contract(contract_id: int, organization_id: str) -> Optional[ProposalAcceptance]:
    """The acceptance a contract came from: the proposal's acceptance, so an older revision keeps its acceptance too."""
    from app.models.project_contract import GeneratedProjectContract

    contract = db.session.get(GeneratedProjectContract, contract_id)
    if contract is not None and contract.organization_id == organization_id and contract.proposal_id:
        found = ProposalAcceptance.query.filter_by(proposal_id=contract.proposal_id, organization_id=organization_id).first()
        if found is not None:
            return found
    return ProposalAcceptance.query.filter_by(contract_id=contract_id, organization_id=organization_id).first()


def withdraw_link_after_change(proposal: Proposal, *, content_before: Optional[str] = None) -> bool:
    """A sent proposal that is changed afterwards must be sent again (the client accepts what they saw)."""
    link = current_link(proposal)
    if link is None or acceptance_for(proposal) is not None:
        return False
    if content_before is not None and content_before == proposal_content_sha256(proposal):
        return False
    link.revoked_at = datetime.utcnow()
    db.session.commit()
    if proposal.status == "Issued":
        update_proposal(proposal, status="Ready")
    return True


# ---------------------------------------------------------------- Send status (Joel, 21 Dec 2026)

def proposal_mail_message(link):
    """The email record for this client link, or None when no record exists."""
    from app.models.transactional_message import TransactionalMessage

    if link is None:
        return None
    return (TransactionalMessage.query.filter_by(related_type="proposal_client_link", related_id=str(link.id))
            .order_by(TransactionalMessage.id.desc()).first())


def send_status(proposal: Proposal) -> Optional[dict]:
    """What the office sees at the top of the proposal after Send to Client: whether the email really went, to
    whom, who was copied, and whether the client has opened it. None until the proposal has been sent.
    tone: ok (green), warn (red: the email did not go, the link still works), info."""
    from app.services.signing_mail import delivery_failure_reason, message_was_delivered
    from app.services.transactional_email import office_copy_addresses
    from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION
    from app.services.local_time import local_date

    link = current_link(proposal)
    if link is None:
        return None
    row = proposal_mail_message(link)
    when = local_date(link.sent_at).strftime("%b %d, %Y").replace(" 0", " ") if link.sent_at else ""
    copies = office_copy_addresses(TEMPLATE_PROPOSAL_INVITATION, (link.sent_to_email or "").lower(), getattr(proposal, "organization_id", None))
    out = {"to_name": link.sent_to_name, "to_email": link.sent_to_email, "when": when, "copies": list(copies),
           "viewed": bool(link.first_viewed_at), "reason": ""}
    if message_was_delivered(row):
        out.update(tone="ok", headline="Proposal Emailed to Client",
                   detail=f"Sent to {link.sent_to_name} ({link.sent_to_email}) on {when}."
                          + (f" Copy to {', '.join(copies)}." if copies else " No office copy is set up."))
    else:
        reason = delivery_failure_reason(row) if row is not None else "no record of the email was kept"
        if row is not None and row.status == "SKIPPED_ALLOWLIST":
            reason = "this site only emails approved test addresses"
        out.update(tone="warn", headline="Proposal NOT emailed to Client", reason=reason or "the mail service did not accept it",
                   detail=f"The email to {link.sent_to_name} ({link.sent_to_email}) did not go out: "
                          f"{reason or 'the mail service did not accept it'}. Nobody was copied. "
                          "The client link below still works: copy it or text it to the client.")
    if link.first_viewed_at:
        out["viewed_note"] = "The client opened the proposal on " + \
            local_date(link.first_viewed_at).strftime("%b %d, %Y").replace(" 0", " ") + "."
    return out


# ---------------------------------------------------------------- Accepted: tell the office (Joel, 21 Dec 2026)

def send_accepted_alert(acceptance: ProposalAcceptance) -> list:
    """Email Ben and Joel the moment a proposal is accepted: schedule this project, and the draft contract link.
    Once per acceptance; never raises (the acceptance itself is already saved)."""
    import logging

    try:
        from flask import url_for

        from app.models.organization import Organization
        from app.models.transactional_message import TEMPLATE_PROPOSAL_ACCEPTED_ALERT, TransactionalMessage
        from app.services.signing_mail import public_signing_url, signing_alert_recipients
        from app.services.transactional_email import send_transactional_message

        existing = TransactionalMessage.query.filter_by(
            template_id=TEMPLATE_PROPOSAL_ACCEPTED_ALERT, related_type="proposal_acceptance",
            related_id=str(acceptance.id)).first()
        if existing is not None:
            return []
        proposal = acceptance.proposal
        version = proposal.estimate_version
        project_id = version.estimate.project_id
        org = db.session.get(Organization, proposal.organization_id)
        variables = {
            "organization_id": proposal.organization_id,
            "organization_name": (getattr(org, "display_name", None) or getattr(org, "name", None) or "Brayman Construction"),
            "client_name": (acceptance.accepted_name or proposal.client_name or "").strip(),
            "project_name": (proposal.project_name or "").strip(),
            "proposal_number": (proposal.proposal_number or "").strip(),
            "total_display": f"${float(proposal.total):,.2f}" if proposal.total is not None else "",
            "asset_base": public_signing_url("/static/branding/"),
            "schedule_url": public_signing_url(url_for("schedule.planning", project_id=project_id)),
            "contract_url": public_signing_url(url_for("projects.review_contract", id=project_id)),
            "contract_missing": acceptance.contract_id is None,
            "requested_start": (acceptance.requested_start_date.strftime("%B %d, %Y").replace(" 0", " ")
                                if acceptance.requested_start_date else ""),
        }
        sent = []
        for recipient in signing_alert_recipients(proposal.organization_id):
            try:
                row = send_transactional_message(
                    TEMPLATE_PROPOSAL_ACCEPTED_ALERT, recipient, variables=variables,
                    related_type="proposal_acceptance", related_id=acceptance.id)
                if row is not None:
                    sent.append(row)
            except Exception:  # noqa: BLE001 - the others still get it
                continue
        return sent
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("Accepted-proposal alert not sent for acceptance %s", getattr(acceptance, "id", None))
        return []
