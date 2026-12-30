"""FG-034 shared transactional-email service.

Owns delivery only. Password-reset and Signing consume this service.
AUTH-D activates the Postmark HTTP adapter when token and sender exist.
Missing configuration remains FAILED_CONFIG. Status is never DELIVERED.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional

from flask import current_app

from app import db
from app.services.email_delivery_state import STATUS_SENDING
from app.models.transactional_message import (
    PROVIDER_FAKE,
    PROVIDER_LOCAL,
    PROVIDER_POSTMARK,
    PROVIDER_SMTP,
    STATUS_ACCEPTED,
    STATUS_FAILED,
    STATUS_FAILED_CONFIG,
    STATUS_LOCAL_CAPTURED,
    STATUS_SKIPPED_ALLOWLIST,
    TEMPLATE_CO_REVIEW_NOTICE,
    TEMPLATE_SIGNING_ALERT,
    TEMPLATE_PROPOSAL_ACCEPTED_ALERT,
    TEMPLATE_PROPOSAL_AWAITING_APPROVAL,
    TEMPLATE_START_DATE_CONFIRMATION,
    TEMPLATE_START_REMINDER,
    TEMPLATE_DELIVERY_SCHEDULE,
    TEMPLATE_PASSWORD_RESET,
    TEMPLATE_ACCOUNT_INVITATION,
    TEMPLATE_INVITATION_SENT_CONFIRMATION,
    TEMPLATE_PROPOSAL_INVITATION,
    TEMPLATE_SIGNING_COMPLETE,
    TEMPLATE_SIGNING_INVITATION,
    TEMPLATE_SIGNING_RESEND,
    TEMPLATE_SIGNING_SUPPLIER_INVITATION,
    TEMPLATE_QUICK_QUOTE,
    TEMPLATE_SERVICE_INVOICE,
    TEMPLATE_WARRANTY_HANDOVER,
    TEMPLATE_WARRANTY_EXPIRY,
    TEMPLATE_SUPPLIER_QUOTE,
    TRANSACTIONAL_TEMPLATE_IDS,
    TransactionalMessage,
)

SECRET_VARIABLE_KEYS = {
    "secret",
    "token",
    "password",
    "raw_secret",
    "reset_url",
    "invitation_url",
    "signing_url",
    "review_url",
    "reset_secret",
    "invitation_secret",
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class TransactionalEmailError(Exception):
    """Operator-facing transactional email failure."""


@dataclass(frozen=True)
class EmailAttachment:
    filename: str
    content: bytes
    content_type: str = "application/pdf"


@dataclass(frozen=True)
class InlineImage:
    cid: str
    filename: str
    content: bytes
    content_type: str = "image/png"


@dataclass(frozen=True)
class TransportPayload:
    template_id: str
    to_email: str
    from_email: str
    from_name: str
    reply_to: str
    subject: str
    text_body: str
    variables: Mapping[str, Any]
    cc_emails: tuple = ()  # office copies of customer documents (14 Dec 2026)
    html_body: Optional[str] = None  # CaliSIGN invitations (28 Oct 2026); the text body is always sent too
    attachments: tuple = ()  # EmailAttachment items (e.g. executed signed PDF on SIGNING_COMPLETE)
    inline_images: tuple = ()  # InlineImage items referenced via cid:<cid> in html_body


@dataclass
class TransportResult:
    status: str
    provider: str
    provider_message_id: Optional[str] = None
    error_code: Optional[str] = None
    capture_path: Optional[str] = None


def _normalize_email(value: Optional[str]) -> str:
    email = (value or "").strip().lower()
    if not email or not _EMAIL_RE.match(email):
        raise TransactionalEmailError("A valid recipient email is required.")
    return email


def _config_str(name: str, default: str = "") -> str:
    value = current_app.config.get(name)
    if value is None or value == "":
        value = os.environ.get(name, default)
    return (value or default).strip()


def public_base_url() -> str:
    configured = _config_str("PUBLIC_BASE_URL")
    if configured:
        return configured.rstrip("/")
    provider = _config_str("TRANSACTIONAL_EMAIL_PROVIDER", PROVIDER_LOCAL).lower()
    if current_app.config.get("TESTING") or provider == PROVIDER_LOCAL:
        return "http://localhost"
    return ""


def redact_variables(variables: Optional[Mapping[str, Any]]) -> dict:
    redacted = {}
    for key, value in dict(variables or {}).items():
        if str(key).strip().lower() in SECRET_VARIABLE_KEYS or key in ("reminder_subject", "reminder_body"):
            redacted[str(key)] = "[REDACTED]"
        else:
            redacted[str(key)] = value
    return redacted


def _allowlist() -> set[str]:
    raw = _config_str("TRANSACTIONAL_UAT_ALLOWLIST")
    if not raw:
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


# Customer-facing document emails: the invitation to review or sign a change order, contract or proposal, its resend,
# and the signed confirmation. Joel (14 Dec 2026): Ben and Joel are copied on every one that goes out.
# Who is copied is the OUTGOING_DOCUMENT_CC setting (comma-separated addresses). Empty means nobody is copied.
OFFICE_COPY_TEMPLATES = frozenset({
    TEMPLATE_SIGNING_INVITATION,
    TEMPLATE_SIGNING_RESEND,
    TEMPLATE_SIGNING_COMPLETE,
    TEMPLATE_PROPOSAL_INVITATION,
    TEMPLATE_START_DATE_CONFIRMATION,
    TEMPLATE_START_REMINDER,
})


def _is_brayman_scope(organization_id=None) -> bool:
    """The OUTGOING_DOCUMENT_CC list (Joel and Ben) belongs to ORG-001 only (V2-002). With no company given, the signed-in
    company decides; with none of that, the legacy default stands."""
    from app.services.organizations import DEFAULT_ORGANIZATION_ID, get_current_organization_id

    org = str(organization_id or "").strip()
    if not org:
        try:
            org = get_current_organization_id()
        except Exception:  # noqa: BLE001 - no request: the single-tenant default
            org = DEFAULT_ORGANIZATION_ID
    return org == DEFAULT_ORGANIZATION_ID


def office_copy_addresses(template_id: str, recipient: str, organization_id=None) -> tuple:
    """Addresses copied on this message, de-duplicated, never the recipient. On a test (allowlist) site, only
    allowlisted addresses are copied, so a practice send never reaches a real inbox. Only ORG-001's own messages copy
    its office list; another company's customers are never copied to Brayman's people."""
    if template_id not in OFFICE_COPY_TEMPLATES or not _is_brayman_scope(organization_id):
        return ()
    allowlist = _allowlist()
    out = []
    for part in _config_str("OUTGOING_DOCUMENT_CC").split(","):
        addr = part.strip().lower()
        if not addr or addr == recipient or addr in out or not _EMAIL_RE.match(addr):
            continue
        if allowlist and addr not in allowlist:
            continue
        out.append(addr)
    return tuple(out)


def _uses_default_brand(variables: Mapping[str, Any]) -> bool:
    """Use the message's company even outside a request. Preserve unscoped legacy mail."""
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    org_id = str(variables.get("organization_id") or "").strip()
    return not org_id or org_id == DEFAULT_ORGANIZATION_ID


def _display_company(variables: Mapping[str, Any]) -> str:
    return str(variables.get("organization_name") or "").strip() or (
        "Brayman Construction" if _uses_default_brand(variables) else "Your contractor"
    )


def _render(template_id: str, variables: Mapping[str, Any]) -> tuple[str, str]:
    expires = str(variables.get("expires_minutes") or "60")
    if template_id == TEMPLATE_PASSWORD_RESET:
        url = str(variables.get("reset_url") or "")
        subject = "Reset your CalibraytAI password"
        body = (
            "CalibraytAI received a password-reset request.\n\n"
            f"Use this link to choose a new password. It expires in {expires} minutes.\n"
            f"{url}\n\n"
            "If you did not request this, ignore this message. "
            "Your password will not change."
        )
        return subject, body
    if template_id == TEMPLATE_ACCOUNT_INVITATION:
        url = str(variables.get("reset_url") or "")
        company = str(variables.get("company_name") or "Your company")
        inviter = str(variables.get("invited_by") or "")
        hours = str(variables.get("expires_hours") or "72")
        subject = f"{company} invited you to CalibraytAI"
        body = (
            f"{company} has set up a CalibraytAI sign-in for you"
            + (f" ({inviter} invited you)" if inviter else "") + ".\n\n"
            f"Use this link to choose your password and sign in. It works for {hours} hours.\n"
            f"{url}\n\n"
            "On an iPhone: open the link in Safari, choose your password, then tap Share and Add to Home Screen.\n\n"
            "If you were not expecting this, ignore this message."
        )
        return subject, body
    if template_id == "DELIVERY_TEST":
        code = str(variables.get("code") or "")
        site = str(variables.get("site") or "CalibraytAI")
        subject = f"CalibraytAI email test {code}"
        body = (
            f"This is a test from {site} to check that its sign-in emails reach this inbox.\n\n"
            f"Test code: {code}\n\n"
            "Nothing to do; you can delete it. It contains no link."
        )
        return subject, body
    if template_id == TEMPLATE_INVITATION_SENT_CONFIRMATION:
        # Built only from a name, an address, a kind and two times: there is no link variable to render.
        kind = "invitation" if variables.get("kind") == "invitation" else "set-password link"
        name = str(variables.get("person_name") or "")
        email = str(variables.get("person_email") or "")
        subject = f"Your CalibraytAI {kind} to {name} was sent"
        body = (
            f"Your CalibraytAI {kind} to {name} ({email}) was sent at {variables.get('sent_at') or ''}. "
            f"It works once and expires {variables.get('expires') or ''}.\n\n"
            "This note does not contain the link. If the person did not get the email, send a new link from "
            "Company \u2192 People & Access."
        )
        return subject, body
    if template_id == TEMPLATE_DELIVERY_SCHEDULE:
        subject = str(variables.get("subject") or "Delivery schedule update")
        body = str(variables.get("body") or "")
        url = str(variables.get("link") or "")
        return subject, body + (f"\n\nOpen it: {url}\n" if url else "\n")
    if template_id == TEMPLATE_QUICK_QUOTE:
        company = str(variables.get("company_name") or "Your contractor")
        number = str(variables.get("quote_number") or "")
        total = str(variables.get("total") or "")
        subject = f"{company}: quotation {number}"
        body = (f"{company} has prepared quotation {number} for you" + (f", total ${total} including tax" if total else "")
                + ".\n\nOpen the link to read it, download the PDF, and accept or decline by typing your name.\n"
                + f"{variables.get('link') or ''}\n\nThe quotation is also attached.\n")
        return subject, body
    if template_id == TEMPLATE_SERVICE_INVOICE:
        company = str(variables.get("company_name") or "Your contractor")
        number = str(variables.get("invoice_number") or "")
        total = str(variables.get("total") or "")
        due = str(variables.get("balance_due") or "")
        if variables.get("reminder"):
            return (f"{company}: reminder, invoice {number} is still unpaid",
                    f"This is a reminder from {company} that invoice {number} still has a balance of ${due or total}.\n\n"
                    "The invoice is attached as a PDF. If you have already paid it, thank you, and please disregard this message.\n")
        subject = f"{company}: invoice {number}"
        body = (f"{company} has sent invoice {number}" + (f", total ${total} including tax" if total else "")
                + (f", balance due ${due}" if due else "") + ".\n\nThe invoice is attached as a PDF.\n"
                "Reply to this message if anything looks wrong.\n")
        return subject, body
    if template_id == TEMPLATE_WARRANTY_HANDOVER:
        company = str(variables.get("company_name") or "Your contractor")
        site = str(variables.get("site") or "")
        subject = f"{company}: handover for your project" + (f" at {site}" if site else "")
        body = (f"{company} has finished your project{(' at ' + site) if site else ''}.\n\n"
                "The handover summary is attached as a PDF. It lists each warranty, what it covers and when it ends"
                + (f", and {variables.get('open_punch')} item(s) still to finish" if str(variables.get("open_punch") or "0") != "0" else "")
                + ".\n\nReply to this message to report a problem under warranty.\n")
        return subject, body
    if template_id == TEMPLATE_WARRANTY_EXPIRY:
        company = str(variables.get("company_name") or "Your contractor")
        what = str(variables.get("description") or "your warranty")
        ends = str(variables.get("expires_on") or "")
        subject = f"{company}: {what} ends {ends}"
        body = (f"This is a reminder from {company} that {what} ends on {ends}.\n\n"
                "If something is not right, tell us before then so it can be looked at under the warranty.\n"
                "Reply to this message to report a problem.\n")
        return subject, body
    if template_id == TEMPLATE_SUPPLIER_QUOTE:
        supplier = str(variables.get("supplier_name") or "Your building supplier")
        number = str(variables.get("quote_number") or "")
        total = str(variables.get("total") or "")
        valid = str(variables.get("valid_until") or "")
        subject = f"{supplier}: material quotation {number}"
        body = (
            f"{supplier} has prepared material quotation {number} for you"
            + (f", total ${total} including tax" if total else "") + ".\n\n"
            "Open the link to review it and the preliminary drawing. If you agree, type your name and select Accept.\n"
            + (f"The quotation is valid until {valid}.\n" if valid else "")
            + f"{variables.get('link') or ''}\n\n"
            "This is a materials-only quotation. The drawing is a preliminary sales drawing, not for construction.\n"
        )
        return subject, body
    if template_id == TEMPLATE_PROPOSAL_INVITATION:
        url = str(variables.get("invitation_url") or "")
        org = _display_company(variables)
        document = str(variables.get("document_label") or "your proposal")
        expiry = str(variables.get("expires_display") or "").strip()
        expiry_line = f"The link is valid until {expiry}.\n" if expiry else ""
        if variables.get("reminder_body"):
            action = f"Review proposal: {url}" if url else "Please use the link in your original proposal email."
            return variables["reminder_subject"], f"{variables['reminder_body']}\n\n{document}\n{action}\n"
        subject = f"{org}: your proposal is ready to review"
        body = (
            f"{org} has prepared a proposal for you: {document}.\n\n"
            "Open the link to review it. If you agree, tick the box and select Accept Proposal.\n"
            f"{expiry_line}"
            f"{url}\n"
        )
        return subject, body
    if template_id == TEMPLATE_SIGNING_INVITATION:
        url = str(variables.get("invitation_url") or "")
        org = str(variables.get("organization_name") or "CalibraytAI")
        document = str(variables.get("document_label") or "a document")
        kind = str(variables.get("document_kind") or "document")
        project = str(variables.get("project_name") or "").strip()
        expiry = str(variables.get("expires_display") or "").strip()
        expiry_line = f"This invitation expires {expiry}.\n" if expiry else ""
        subject = f"{org}: {kind} ready to Review & Sign"
        body = (
            f"{org} has a {kind} ready for your signature: {document}"
            + (f" (project: {project})" if project else "") + ".\n\n"
            "Review & Sign — open the secure link below to review the document and sign it electronically "
            "(CaliSIGN by CalibraytAI). No CalibraytAI account is needed.\n"
            + (f"The {variables.get('attachment_kind') or 'document'} is attached ({variables.get('attached_filename')}) "
               "so you can see exactly what you are approving.\n" if variables.get("has_attachment") else "")
            + f"{expiry_line}"
            f"Review and Sign Document: {url}\n"
        )
        return subject, body
    if template_id == TEMPLATE_SIGNING_RESEND:
        url = str(variables.get("invitation_url") or "")
        org = str(variables.get("organization_name") or "CalibraytAI")
        document = str(variables.get("document_label") or "a document")
        kind = str(variables.get("document_kind") or "document")
        expiry = str(variables.get("expires_display") or "").strip()
        expiry_line = f"This invitation expires {expiry}.\n" if expiry else ""
        subject = f"{org}: current {kind} signing link"
        body = (
            f"{org} sent the current signing link for {document}. Any earlier link no longer works.\n\n"
            "Review & Sign using this current signing link. No CalibraytAI account is needed.\n"
            f"{expiry_line}"
            f"Review and Sign Document: {url}\n"
        )
        return subject, body
    if template_id == TEMPLATE_SIGNING_SUPPLIER_INVITATION:
        url = str(variables.get("link") or "")
        org = str(variables.get("organization_name") or "The contractor")
        document = str(variables.get("document_label") or "a purchase order")
        kind = str(variables.get("document_kind") or "purchase order")
        reason = str(variables.get("reason") or "").strip()
        subject = f"{org}: {kind} {document} ready for your signature"
        project = str(variables.get("project_name") or "").strip()
        body = (
            f"{org} sent {kind} {document} for your signature.\n"
            + (f"Project: {project}\n" if project else "")
            + (f"{reason}\n" if reason else "") + "\n"
            "Sign in to the Supplier Hub to review the document and sign it (CaliSIGN by CalibraytAI).\n"
            f"Review and Sign Document: {url}\n"
        )
        return subject, body
    if template_id == TEMPLATE_SIGNING_ALERT:
        org = _display_company(variables)
        document = str(variables.get("document_label") or "the document")
        signer = str(variables.get("signer_name") or "The customer").strip() or "The customer"
        project = str(variables.get("project_name") or "").strip()
        declined = str(variables.get("outcome") or "") == "declined"
        needs_countersign = bool(variables.get("needs_countersignature"))
        url = str(variables.get("record_url") or "")
        if declined:
            subject = f"{org}: {signer} DECLINED {document}"
            lead = f"{signer} declined to sign {document}."
            nxt = "Nothing was signed. Open it to see the history and decide what to do."
        elif needs_countersign:
            subject = f"{org}: {signer} signed {document} - your countersignature is needed"
            lead = f"{signer} signed {document}."
            nxt = f"It is not final until {org} countersigns. Open it and press Countersign & Execute."
        else:
            subject = f"{org}: {signer} signed {document}"
            lead = f"{signer} signed {document}, and it is complete."
            nxt = "The signed copy is kept on the record and can be downloaded there."
        body = (
            f"{lead}\n"
            + (f"Project: {project}\n" if project else "")
            + f"\n{nxt}\n"
            + (f"Open it: {url}\n" if url else "")
        )
        return subject, body
    if template_id == TEMPLATE_START_DATE_CONFIRMATION:
        org = _display_company(variables)
        first = str(variables.get("client_name") or "").strip().split(" ")[0]
        project = str(variables.get("project_name") or "").strip()
        date_text = str(variables.get("start_date_display") or "").strip()
        changed = bool(variables.get("changed"))
        subject = (f"{org}: your project start date has changed to {date_text}" if changed
                   else f"{org}: your project start date is {date_text}")
        body = (
            (f"Hi {first},\n\n" if first else "Hello,\n\n")
            + (f"Your start date has changed. " if changed else "Good news: your project is on our schedule. ")
            + f"{org} will begin{' ' + project if project else ' your project'} on {date_text}.\n\n"
            "If anything changes on your side, for example site access, permits, materials or your own plans, "
            f"please let {org} know as soon as possible by replying to this email"
            + (f" or calling {variables.get('contact_phone')}" if variables.get("contact_phone") else "") + ".\n"
        )
        return subject, body
    if template_id == TEMPLATE_START_REMINDER:
        org = _display_company(variables)
        first = str(variables.get("client_name") or "").strip().split(" ")[0]
        project = str(variables.get("project_name") or "").strip()
        date_text = str(variables.get("start_date_display") or "").strip()
        subject = f"{org}: your project is scheduled to start in one week ({date_text})"
        body = (
            (f"Hi {first},\n\n" if first else "Hello,\n\n")
            + f"This is a reminder that {project if project else 'your project'} is scheduled to start in one week, on {date_text}.\n\n"
            "If anything changes, please let us know as soon as possible by replying to this email"
            + (f" or calling {variables.get('contact_phone')}" if variables.get("contact_phone") else "") + ".\n\n"
            f"{org} retains the option to re-schedule based on weather or changing circumstances. "
            "If this becomes necessary, we will let you know.\n"
        )
        return subject, body
    if template_id == TEMPLATE_PROPOSAL_ACCEPTED_ALERT:
        org = _display_company(variables)
        client = str(variables.get("client_name") or "The customer").strip() or "The customer"
        project = str(variables.get("project_name") or "").strip()
        number = str(variables.get("proposal_number") or "the proposal").strip()
        total = str(variables.get("total_display") or "").strip()
        subject = f"{org}: {client} accepted {number} - schedule this project"
        body = (
            f"{client} has accepted {number}"
            + (f" for {project}" if project else "") + (f" ({total})" if total else "") + ".\n\n"
            "It needs to be scheduled.\n"
            + (f"The project will be ready to start on: {variables.get('requested_start')}\n" if variables.get("requested_start") else "")
            + (f"Schedule this project: {variables.get('schedule_url')}\n" if variables.get("schedule_url") else "")
            + (f"Review the draft contract: {variables.get('contract_url')}\n" if variables.get("contract_url") else "")
            + ("\nThe draft contract could not be generated automatically. Open the contract page to see what is missing.\n"
               if variables.get("contract_missing") else "")
        )
        return subject, body
    if template_id == TEMPLATE_PROPOSAL_AWAITING_APPROVAL:
        org = _display_company(variables)
        approver = str(variables.get("approver_name") or "The owner").strip() or "The owner"
        project = str(variables.get("project_name") or "").strip()
        number = str(variables.get("proposal_number") or "The proposal").strip()
        total = str(variables.get("total_display") or "").strip()
        subject = f"{org}: {number} is ready for review" + (f" - {project}" if project else "")
        body = (
            f"{approver} approved the estimate" + (f" for {project}" if project else "")
            + (f" ({total} before tax)" if total else "") + ". The pricing is locked and the proposal has been built.\n\n"
            f"{number} is waiting for your review. Once one of you approves it, it can be emailed to the client.\n"
            + (f"Review the proposal: {variables.get('proposal_url')}\n" if variables.get("proposal_url") else "")
        )
        return subject, body
    if template_id == TEMPLATE_CO_REVIEW_NOTICE:
        url = str(variables.get("review_url") or "")
        org = _display_company(variables)
        reviewer = str(variables.get("reviewer_name") or "").strip()
        greeting = f"Hi {reviewer}," if reviewer and reviewer.lower() != "the reviewer" else "Hello,"
        co_number = str(variables.get("co_number") or "Change Order").strip()
        co_title = str(variables.get("co_title") or "").strip()
        project = str(variables.get("project_name") or "").strip()
        client = str(variables.get("client_name") or "the customer").strip()
        total = str(variables.get("total_display") or "").strip()
        subject = f"{org}: Review & Send {co_number}" + (f" ({project})" if project else "")
        reminder_days = variables.get("reminder_days")
        if reminder_days is not None:
            subject = f"Reminder: {subject}"
        body = (
            f"{greeting}\n\n"
            + (f"Reminder: this Change Order has been waiting {int(reminder_days)} day(s) for your review and approval. "
               "You will get this reminder every 2 days until it is approved and sent.\n\n"
               if reminder_days is not None else "")
            + f"A new Change Order is ready for you to check and send to {client}:\n"
            f"- Change Order: {co_number}" + (f" — {co_title}" if co_title else "") + "\n"
            + (f"- Project: {project}\n" if project else "")
            + f"- Customer: {client}\n"
            + (f"- Total: {total}\n" if total else "")
            + "\nHow to review and send it (4 easy steps):\n"
            "1. Open the link below. No password is needed.\n"
            "2. Read the scope, line items, and total (tap View PDF if you want to see the full PDF).\n"
            "3. Check the customer's name and email address.\n"
            f"4. Tick \"Confirm this is ready to send to {client}\" and tap Approve & Send to Customer.\n\n"
            "CaliSIGN will email the Change Order to the customer to sign.\n\n"
            f"Open Change Order: {url}\n"
        )
        return subject, body
    if template_id == TEMPLATE_SIGNING_COMPLETE:
        org = str(variables.get("organization_name") or "CalibraytAI")
        document = str(variables.get("document_label") or "the document")
        kind = str(variables.get("document_kind") or "document")
        attached_filename = str(variables.get("attached_filename") or "").strip()
        subject = f"{org}: {kind} signing is complete"
        if variables.get("has_attachment"):
            copy_line = (
                f"A copy of your signed {kind.lower()}"
                + (f" ({attached_filename})" if attached_filename else "")
                + " is attached to this email for your records. "
            )
        else:
            copy_line = "Contact the office if you need a copy of the completed document. "
        body = (
            f"{org}: signing is complete for {document}.\n"
            f"{copy_line}"
            "This message does not include a new signing link."
        )
        return subject, body
    raise TransactionalEmailError("Unsupported transactional template.")


# CaliSIGN (28 Oct 2026): the signing emails also go as HTML in the approved CaliSIGN treatment
# (templates/emails/calisign_message.html). The plain-text body above is unchanged in meaning and always sent.
_CALISIGN_HTML_TEMPLATES = None


def _calisign_templates():
    global _CALISIGN_HTML_TEMPLATES
    if _CALISIGN_HTML_TEMPLATES is None:
        from app.models.transactional_message import (
            TEMPLATE_SIGNING_COMPLETE as _C,
            TEMPLATE_SIGNING_INVITATION as _I,
            TEMPLATE_SIGNING_RESEND as _R,
            TEMPLATE_SIGNING_SUPPLIER_INVITATION as _S,
        )

        _CALISIGN_HTML_TEMPLATES = {_I, _R, _C, _S}
    return _CALISIGN_HTML_TEMPLATES


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _safe_color(value: Optional[str], default: str) -> str:
    candidate = (value or "").strip()
    return candidate if _HEX_COLOR_RE.fullmatch(candidate) else default


def _brand_context(variables: Mapping[str, Any], *, include_contact: bool = True) -> dict:
    """Resolve current OrganizationBrandProfile styling & contact details for branded client emails."""
    default_brand = _uses_default_brand(variables)
    org_name = _display_company(variables)
    if default_brand and not variables.get("organization_name"):
        org_name = _config_str("TRANSACTIONAL_FROM_NAME", org_name).strip() or org_name
    org_id = str(variables.get("organization_id") or "").strip()
    is_brayman = default_brand and "brayman" in org_name.lower()
    ctx = {
        "name": org_name or "Brayman Construction",
        "tagline": "Built on Trust. Defined by Quality." if is_brayman else "",
        "primary_color": "#1f3a5f",
        "accent_color": "#c79a2b",
        "phone": "",
        "email": (_config_str("TRANSACTIONAL_REPLY_TO") or _config_str("TRANSACTIONAL_FROM_EMAIL") or "") if include_contact and default_brand else "",
        "address": "",
        "website": "",
        "asset_base": str(variables.get("asset_base") or "").strip() or (
            f"{public_base_url()}/static/branding/" if public_base_url() else "/static/branding/"
        ),
    }
    try:
        from app.models.brand_profile import OrganizationBrandProfile

        profile = (
            OrganizationBrandProfile.query.filter_by(status="CURRENT", organization_id=org_id).first()
            if org_id
            else None
        )
        if profile is not None:
            ctx["name"] = (profile.customer_facing_name or profile.legal_name or ctx["name"]).strip()
            ctx["tagline"] = (getattr(profile, "tagline", None) or "").strip()
            ctx["primary_color"] = _safe_color(profile.primary_color, ctx["primary_color"])
            ctx["accent_color"] = _safe_color(profile.accent_color, ctx["accent_color"])
            if include_contact:
                ctx["phone"] = (profile.phone or "").strip()
                ctx["email"] = (profile.email or ctx["email"]).strip()
                ctx["address"] = (profile.address or "").strip()
                ctx["website"] = (profile.website or "").strip()
    except Exception:  # noqa: BLE001 - fallback defaults always render cleanly
        pass
    return ctx


def _image_dimensions(data: bytes) -> Optional[tuple[int, int]]:
    """Read pixel (width, height) from PNG, GIF, or JPEG headers without external dependencies."""
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return (w, h) if w > 0 and h > 0 else None
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        w = int.from_bytes(data[6:8], "little")
        h = int.from_bytes(data[8:10], "little")
        return (w, h) if w > 0 and h > 0 else None
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                h = int.from_bytes(data[i + 5 : i + 7], "big")
                w = int.from_bytes(data[i + 7 : i + 9], "big")
                return (w, h) if w > 0 and h > 0 else None
            seg_len = int.from_bytes(data[i + 2 : i + 4], "big")
            if seg_len < 2:
                break
            i += 2 + seg_len
    return None


def _fit_logo_box(data: bytes, max_w: int = 190, max_h: int = 68) -> tuple[int, Optional[int]]:
    """Compute exact aspect-preserving (width, height) fitting inside max_w x max_h."""
    dims = _image_dimensions(data)
    if not dims:
        return (max_w, None)
    w, h = dims
    scale = min(max_w / w, max_h / h)
    return (max(1, round(w * scale)), max(1, round(h * scale)))


def _brand_logo_inline(brand: dict, variables: Mapping[str, Any]) -> Optional[InlineImage]:
    """Load the organization's logo bytes for CID inline embedding so Outlook/Gmail display it cleanly."""
    logo_path = None
    content_type = "image/png"
    org_id = str(variables.get("organization_id") or "").strip()
    if org_id:
        try:
            from app.models.brand_profile import OrganizationBrandProfile
            from app.services.brand_profile import (
                brand_logo_filesystem_path,
                brand_logo_mimetype,
                brand_render_context_from_profile,
            )

            profile = OrganizationBrandProfile.query.filter_by(status="CURRENT", organization_id=org_id).first()
            if profile is not None:
                brand_ctx = brand_render_context_from_profile(profile)
                candidate = brand_logo_filesystem_path(brand_ctx)
                if candidate and os.path.isfile(candidate):
                    logo_path = candidate
                    content_type = brand_logo_mimetype(brand_ctx) or "image/png"
        except Exception:  # noqa: BLE001
            logo_path = None
    if logo_path is None and _uses_default_brand(variables) and "brayman" in (brand.get("name") or "").lower():
        static_logo = os.path.join(current_app.root_path, "static", "branding", "brayman-construction-logo.png")
        if os.path.isfile(static_logo):
            logo_path = static_logo
            content_type = "image/png"
    if not logo_path:
        return None
    try:
        with open(logo_path, "rb") as fh:
            data = fh.read()
        if not data or len(data) > 512 * 1024:
            return None
        logo_w, logo_h = _fit_logo_box(data)
        brand["logo_width"] = logo_w
        brand["logo_height"] = logo_h
        ext = "jpg" if "jpeg" in content_type else "png"
        return InlineImage(
            cid="company-logo",
            filename=f"company-logo.{ext}",
            content=data,
            content_type=content_type,
        )
    except OSError:
        return None


def _render_html(template_id: str, variables: Mapping[str, Any], subject: str) -> tuple[Optional[str], tuple]:
    """Render HTML via Jinja environment directly (works both inside and outside HTTP request context)."""
    if not _uses_default_brand(variables):
        variables = dict(variables, organization_name=_display_company(variables))
    if template_id == TEMPLATE_CO_REVIEW_NOTICE:
        try:
            tmpl = current_app.jinja_env.get_template("emails/co_review_notice.html")
            return tmpl.render(v=variables, subject=subject), ()
        except Exception:  # noqa: BLE001 - the text email still goes if the HTML cannot be made
            return None, ()
    if template_id in (TEMPLATE_START_DATE_CONFIRMATION, TEMPLATE_START_REMINDER):
        page = ("emails/start_reminder.html" if template_id == TEMPLATE_START_REMINDER
                else "emails/start_date_confirmation.html")
        try:
            brand = _brand_context(variables)
            logo = _brand_logo_inline(brand, variables)
            brand["has_logo"] = logo is not None
            tmpl = current_app.jinja_env.get_template(page)
            return tmpl.render(v=variables, brand=brand, subject=subject), ((logo,) if logo is not None else ())
        except Exception:  # noqa: BLE001
            return None, ()
    if template_id == TEMPLATE_PROPOSAL_AWAITING_APPROVAL:
        try:
            tmpl = current_app.jinja_env.get_template("emails/proposal_awaiting_approval.html")
            return tmpl.render(v=variables, subject=subject), ()
        except Exception:  # noqa: BLE001 - the text email still goes
            return None, ()
    if template_id == TEMPLATE_PROPOSAL_ACCEPTED_ALERT:
        try:
            tmpl = current_app.jinja_env.get_template("emails/proposal_accepted_alert.html")
            return tmpl.render(v=variables, subject=subject), ()
        except Exception:  # noqa: BLE001 - the text email still goes
            return None, ()
    if template_id == TEMPLATE_PROPOSAL_INVITATION:
        try:
            brand = _brand_context(variables)
            logo = _brand_logo_inline(brand, variables)
            brand["has_logo"] = logo is not None
            tmpl = current_app.jinja_env.get_template("emails/client_proposal.html")
            html = tmpl.render(v=variables, brand=brand, subject=subject)
            return html, ((logo,) if logo is not None else ())
        except Exception:  # noqa: BLE001
            return None, ()
    if template_id not in _calisign_templates():
        return None, ()
    try:
        include_contact = template_id != TEMPLATE_SIGNING_SUPPLIER_INVITATION
        brand = _brand_context(variables, include_contact=include_contact)
        logo = _brand_logo_inline(brand, variables)
        brand["has_logo"] = logo is not None
        tmpl = current_app.jinja_env.get_template("emails/calisign_message.html")
        html = tmpl.render(
            template_id=template_id,
            v=variables,
            brand=brand,
            subject=subject,
        )
        return html, ((logo,) if logo is not None else ())
    except Exception:  # noqa: BLE001 - the text email still goes if the HTML cannot be made
        return None, ()


class LocalCaptureTransport:
    def send(self, payload: TransportPayload) -> TransportResult:
        root = current_app.config.get("MAIL_CAPTURE_ROOT")
        if not root:
            root = os.path.join(current_app.instance_path, "mail_capture")
        os.makedirs(root, exist_ok=True)
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%f")
        path = os.path.join(root, f"{stamp}-{payload.template_id}.txt")
        redacted = redact_variables(payload.variables)
        content = (
            f"From: {payload.from_name} <{payload.from_email}>\n"
            f"To: {payload.to_email}\n"
            + (f"Cc: {', '.join(payload.cc_emails)}\n" if payload.cc_emails else "")
            + (f"Attachments: {', '.join(a.filename for a in payload.attachments)}\n" if payload.attachments else "")
            + f"Reply-To: {payload.reply_to}\n"
            f"Subject: {payload.subject}\n"
            f"Template: {payload.template_id}\n"
            f"Variables-redacted: {json.dumps(redacted, sort_keys=True)}\n"
            "\n"
            f"{payload.text_body}\n"
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        if payload.html_body:
            with open(path[:-4] + ".html", "w", encoding="utf-8") as handle:
                handle.write(payload.html_body)
        for idx, att in enumerate(payload.attachments):
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", att.filename or f"attachment-{idx}.bin")
            with open(f"{path[:-4]}-{safe_name}", "wb") as handle:
                handle.write(att.content)
        return TransportResult(
            status=STATUS_LOCAL_CAPTURED,
            provider=PROVIDER_LOCAL,
            provider_message_id=None,
            capture_path=path,
        )


POSTMARK_EMAIL_ENDPOINT = "https://api.postmarkapp.com/email"


def postmark_request_payload(payload: TransportPayload) -> dict[str, str]:
    """Build the Postmark /email JSON body. Never includes the server token."""
    from_value = payload.from_email
    if payload.from_name:
        from_value = f"{payload.from_name} <{payload.from_email}>"
    body = {
        "From": from_value,
        "To": payload.to_email,
        "Subject": payload.subject,
        "TextBody": payload.text_body,
    }
    if payload.cc_emails:
        body["Cc"] = ", ".join(payload.cc_emails)
    if payload.html_body:
        body["HtmlBody"] = payload.html_body
    if payload.reply_to:
        body["ReplyTo"] = payload.reply_to
    if payload.attachments or payload.inline_images:
        import base64

        pm_attachments = [
            {
                "Name": att.filename,
                "Content": base64.b64encode(att.content).decode("ascii"),
                "ContentType": att.content_type or "application/octet-stream",
            }
            for att in payload.attachments
        ]
        for img in payload.inline_images:
            pm_attachments.append(
                {
                    "Name": img.filename,
                    "Content": base64.b64encode(img.content).decode("ascii"),
                    "ContentType": img.content_type or "image/png",
                    "ContentID": f"cid:{img.cid}",
                }
            )
        body["Attachments"] = pm_attachments
    return body


def postmark_http_send(payload: TransportPayload) -> TransportResult:
    """AUTH-D production Postmark HTTP. Tests inject POSTMARK_URLOPEN or POSTMARK_HTTP_SEND."""
    token = _config_str("POSTMARK_SERVER_TOKEN")
    if not token or not payload.from_email:
        return TransportResult(
            status=STATUS_FAILED_CONFIG,
            provider=PROVIDER_POSTMARK,
            error_code="POSTMARK_CONFIG",
        )
    opener = current_app.config.get("POSTMARK_URLOPEN") or urllib.request.urlopen
    request = urllib.request.Request(
        POSTMARK_EMAIL_ENDPOINT,
        data=json.dumps(postmark_request_payload(payload)).encode("utf-8"),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Postmark-Server-Token": token,
        },
    )
    try:
        with opener(request, timeout=15) as response:
            raw = response.read() or b"{}"
        parsed = json.loads(raw.decode("utf-8"))
        message_id = parsed.get("MessageID")
        return TransportResult(
            status=STATUS_ACCEPTED,
            provider=PROVIDER_POSTMARK,
            provider_message_id=str(message_id) if message_id else None,
        )
    except urllib.error.HTTPError as exc:
        error_code = f"POSTMARK_HTTP_{exc.code}"
        try:
            parsed = json.loads((exc.read() or b"").decode("utf-8") or "{}")
            provider_code = parsed.get("ErrorCode")
            if provider_code is not None:
                error_code = f"POSTMARK_{provider_code}"
        except Exception:
            pass
        return TransportResult(
            status=STATUS_FAILED,
            provider=PROVIDER_POSTMARK,
            error_code=str(error_code)[:40],
        )
    except Exception:
        return TransportResult(
            status=STATUS_FAILED,
            provider=PROVIDER_POSTMARK,
            error_code="POSTMARK_TRANSPORT",
        )


class PostmarkTransport:
    """AUTH-D Postmark adapter. Missing config is FAILED_CONFIG. Never DELIVERED."""

    def send(self, payload: TransportPayload) -> TransportResult:
        token = _config_str("POSTMARK_SERVER_TOKEN")
        from_email = payload.from_email
        http_send = current_app.config.get("POSTMARK_HTTP_SEND")
        if not token or not from_email:
            return TransportResult(
                status=STATUS_FAILED_CONFIG,
                provider=PROVIDER_POSTMARK,
                error_code="POSTMARK_CONFIG",
            )
        if http_send is None:
            http_send = postmark_http_send
        result = http_send(payload)
        if isinstance(result, TransportResult):
            return result
        return TransportResult(
            status=STATUS_ACCEPTED,
            provider=PROVIDER_POSTMARK,
            provider_message_id=str(result),
        )


class SmtpTransport:
    """Hands the message to an SMTP server (22 Oct 2026): on the HostPapa server, its own mail system on
    localhost:25. SMTP_HOST, SMTP_PORT, SMTP_STARTTLS, SMTP_USERNAME and SMTP_PASSWORD configure it; the
    password is read from the environment only and never logged. Tests inject SMTP_FACTORY."""

    def send(self, payload: TransportPayload) -> TransportResult:
        import smtplib
        from email.message import EmailMessage
        from email.utils import formataddr, make_msgid

        host = _config_str("SMTP_HOST", "localhost")
        try:
            port = int(_config_str("SMTP_PORT", "25") or 25)
        except ValueError:
            port = 25
        if not host or not payload.from_email or payload.from_email.endswith("@localhost"):
            return TransportResult(status=STATUS_FAILED_CONFIG, provider=PROVIDER_SMTP, error_code="SMTP_CONFIG")
        message = EmailMessage()
        message["From"] = formataddr((payload.from_name or "", payload.from_email))
        message["To"] = payload.to_email
        if payload.cc_emails:
            message["Cc"] = ", ".join(payload.cc_emails)
        if payload.reply_to:
            message["Reply-To"] = payload.reply_to
        message["Subject"] = payload.subject
        message_id = make_msgid(domain=payload.from_email.rsplit("@", 1)[-1])
        message["Message-ID"] = message_id
        message.set_content(payload.text_body)
        if payload.html_body:
            message.add_alternative(payload.html_body, subtype="html")
            if payload.inline_images:
                html_part = message.get_payload()[-1]
                for img in payload.inline_images:
                    maintype, _, subtype = (img.content_type or "image/png").partition("/")
                    html_part.add_related(
                        img.content,
                        maintype=maintype or "image",
                        subtype=subtype or "png",
                        cid=f"<{img.cid}>",
                        disposition="inline",
                        filename=img.filename,
                    )
        for att in payload.attachments:
            maintype, _, subtype = (att.content_type or "application/octet-stream").partition("/")
            message.add_attachment(
                att.content,
                maintype=maintype or "application",
                subtype=subtype or "octet-stream",
                filename=att.filename,
            )
        factory = current_app.config.get("SMTP_FACTORY") or smtplib.SMTP
        try:
            with factory(host, port, timeout=20) as client:
                if _config_str("SMTP_STARTTLS").lower() in ("1", "true", "yes"):
                    client.starttls()
                user = _config_str("SMTP_USERNAME")
                if user:
                    client.login(user, _config_str("SMTP_PASSWORD"))
                refused = client.send_message(message)
        except (OSError, smtplib.SMTPException):
            return TransportResult(status=STATUS_FAILED, provider=PROVIDER_SMTP, error_code="SMTP_TRANSPORT")
        if refused:
            return TransportResult(status=STATUS_FAILED, provider=PROVIDER_SMTP, error_code="SMTP_REFUSED")
        return TransportResult(status=STATUS_ACCEPTED, provider=PROVIDER_SMTP, provider_message_id=message_id[:120])


def email_delivery_configured() -> bool:
    """True when this site hands email to a real mail service (Postmark with a server token).

    Without it, forgot-password and invitation emails are only written to a file on the server, so the
    sign-in pages say so instead of telling people to wait for an email that will never come
    (training sign-in fix, 21 Oct 2026). Says nothing about any account."""
    if current_app.config.get("TRANSACTIONAL_EMAIL_TRANSPORT") is not None:
        return True
    provider = _config_str("TRANSACTIONAL_EMAIL_PROVIDER", PROVIDER_LOCAL).lower()
    if provider == PROVIDER_SMTP:
        return True
    if provider == PROVIDER_POSTMARK:
        # Postmark chosen: a missing token is an operator error, recorded on each message (FAILED_CONFIG);
        # the public pages stay generic for it.
        return True
    # Captured mail is the delivery on a development or test office (the file is read there), never on a
    # hosted office or the training site: the same rule as password_reset._delivered.
    from app import _is_hosted
    from app.training.service import enabled as training_site

    return not _is_hosted(current_app) and not training_site(current_app)


def link_base_url() -> str:
    """The address for a link shown on screen: PUBLIC_BASE_URL when set, else the address the person is
    using now. (public_base_url() falls back to http://localhost for captured mail, which is wrong for a
    link someone will open on another device.)"""
    from flask import has_request_context, request

    configured = _config_str("PUBLIC_BASE_URL")
    if configured:
        return configured.rstrip("/")
    return request.url_root.rstrip("/") if has_request_context() else ""


def _resolve_transport() -> Any:
    injected = current_app.config.get("TRANSACTIONAL_EMAIL_TRANSPORT")
    if injected is not None:
        return injected
    provider = _config_str("TRANSACTIONAL_EMAIL_PROVIDER", PROVIDER_LOCAL).lower()
    if provider == PROVIDER_POSTMARK:
        return PostmarkTransport()
    if provider == PROVIDER_SMTP:
        return SmtpTransport()
    return LocalCaptureTransport()


def send_transactional_message(
    template_id: str,
    to_email: str,
    variables: Optional[Mapping[str, Any]] = None,
    related_type: Optional[str] = None,
    related_id: Optional[Any] = None,
    attachments: Optional[tuple] = None,
) -> TransactionalMessage:
    if template_id not in TRANSACTIONAL_TEMPLATE_IDS:
        raise TransactionalEmailError("Unsupported transactional template.")
    recipient = _normalize_email(to_email)
    from_email = _config_str("TRANSACTIONAL_FROM_EMAIL", "noreply@localhost")
    from_name = _config_str("TRANSACTIONAL_FROM_NAME", "CalibraytAI")
    reply_to = _config_str("TRANSACTIONAL_REPLY_TO", from_email)
    vars_map = dict(variables or {})
    att_tuple = tuple(attachments or ())
    if att_tuple:
        vars_map.setdefault("has_attachment", True)
        vars_map.setdefault("attached_filename", att_tuple[0].filename)
    subject, text_body = _render(template_id, vars_map)
    html_body, inline_images = _render_html(template_id, vars_map, subject)
    payload = TransportPayload(
        template_id=template_id,
        to_email=recipient,
        from_email=from_email,
        from_name=from_name,
        reply_to=reply_to,
        cc_emails=office_copy_addresses(template_id, recipient, vars_map.get("organization_id")),
        subject=subject,
        text_body=text_body,
        variables=vars_map,
        html_body=html_body,
        attachments=att_tuple,
        inline_images=inline_images,
    )
    allowlist = _allowlist()
    provider_name = _config_str("TRANSACTIONAL_EMAIL_PROVIDER", PROVIDER_LOCAL).lower()
    if current_app.config.get("TRANSACTIONAL_EMAIL_TRANSPORT") is not None:
        provider_name = PROVIDER_FAKE
    if allowlist and recipient not in allowlist:
        row = TransactionalMessage(
            template_id=template_id,
            to_email=recipient,
            from_email=from_email or "noreply@localhost",
            provider=provider_name or PROVIDER_LOCAL,
            status=STATUS_SKIPPED_ALLOWLIST,
            error_code="ALLOWLIST",
            related_type=(related_type or "")[:40] or None,
            related_id=None if related_id is None else str(related_id)[:80],
        )
        db.session.add(row)
        db.session.commit()
        return row
    transport = _resolve_transport()
    # The start-date service holds the project claim. Persist the attempt before
    # the network call so a second tab sees it without locking SQLite during delivery.
    reserved = None
    if template_id == TEMPLATE_START_DATE_CONFIRMATION:
        reserved = TransactionalMessage(
            template_id=template_id, to_email=recipient, from_email=from_email or "noreply@localhost",
            provider=provider_name or PROVIDER_LOCAL, status=STATUS_SENDING,
            related_type=(related_type or "")[:40] or None,
            related_id=None if related_id is None else str(related_id)[:80],
        )
        db.session.add(reserved)
        db.session.commit()
    try:
        result = transport.send(payload)
    except Exception:
        result = TransportResult(
            status=STATUS_FAILED,
            provider=provider_name or PROVIDER_LOCAL,
            error_code="TRANSPORT_ERROR",
        )
    if reserved is not None:
        reserved.status = result.status
        reserved.provider = result.provider or provider_name or PROVIDER_LOCAL
        reserved.provider_message_id = result.provider_message_id
        reserved.error_code = result.error_code
        db.session.commit()
        return reserved
    row = TransactionalMessage(
        template_id=template_id,
        to_email=recipient,
        from_email=from_email or "noreply@localhost",
        provider=result.provider or provider_name or PROVIDER_LOCAL,
        provider_message_id=result.provider_message_id,
        status=result.status,
        error_code=result.error_code,
        related_type=(related_type or "")[:40] or None,
        related_id=None if related_id is None else str(related_id)[:80],
    )
    db.session.add(row)
    db.session.commit()
    return row
