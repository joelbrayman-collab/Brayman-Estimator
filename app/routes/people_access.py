"""People & Access office pages (V1 defect, Joel 21 Oct 2026). Owner or System Administrator only.

/settings/people              list of sign-ins in this company, their status and access
/settings/people/new          add a person (name, email) and email them a set-password link
/settings/people/<id>         one person: deactivate / reactivate, send the link again, access, role

``<id>`` is the person's membership in the current organization; another company's id answers 404.
Everyone else is refused (403) by require_instance_owner_or_system_administrator before any view runs.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError

from app.services.local_time import local_today
from app.models.user import UserMembership
from app.services.access_domains import (
    RECOGNIZED_STORED_DOMAINS,
    AccessDomainError,
    membership_is_field_only,
    set_field_only,
)
from app.services.instance_authority import (
    is_instance_owner,
    require_instance_owner_or_system_administrator,
)
from app.services.organizations import get_current_organization_id
from app.services.password_reset import BLOCK_RATE_LIMITED, PasswordResetServiceError, send_set_password_link
from app.services.people_access import (
    ROLE_PRESETS,
    preset_of,
    people_history,
    ACCESS_DOMAIN_LABELS,
    PERSON_NOT_FOUND,
    PeopleAccessError,
    add_person,
    deactivate_person,
    get_person_access,
    list_people_access,
    membership_user,
    reactivate_person,
    set_access_domain,
    set_system_administrator,
)

people_access_bp = Blueprint("people_access", __name__, url_prefix="/settings/people")

LINK_SENT = ("A link to choose a password was emailed to {email}. It works once and expires in {expires}. The same "
             "link is below, so you can text it if the email does not arrive; Email history shows when the mail "
             "service confirms delivery.")
LINK_NOT_EMAILED = ("The email to {email} was not delivered ({reason}). Give {name} the one-time link shown "
                    "below yourself, in person or by text. It works once and expires in {expires}.")
NOT_DELIVERED_REASONS = {
    "SKIPPED_ALLOWLIST": "this address is not approved for test email",
    "FAILED_CONFIG": "email delivery is not set up",
    "FAILED": "the mail service refused or could not be reached",
    "LOCAL_CAPTURED": "test mode saved a copy without sending it",
}
LINK_RATE_LIMITED = "Several links were already sent to {email} in the last hour. Try again later."


@people_access_bp.before_request
def _owner_or_system_administrator_only():
    return require_instance_owner_or_system_administrator()


def _org() -> str:
    return get_current_organization_id()


def _person_or_404(membership_id):
    try:
        return get_person_access(organization_id=_org(), membership_id=membership_id, actor=current_user)
    except PeopleAccessError as exc:
        if str(exc) == PERSON_NOT_FOUND:
            abort(404)
        abort(403)


def _invited_not_activated(membership) -> bool:
    from app.models.people_access_event import PeopleAccessEvent

    events = PeopleAccessEvent.query.filter_by(membership_id=membership.id)
    return bool(events.filter_by(action="ADDED").count()) and not events.filter_by(action="ACTIVATED").count()


def _expires_phrase(outcome) -> str:
    from datetime import datetime

    seconds = max(0, (outcome.expires_at - datetime.utcnow()).total_seconds())
    hours = round(seconds / 3600)
    return f"{hours} hours" if hours >= 2 else "an hour"


def _send_link(user):
    """Send the set-password link. Returns the link to show the owner once, whether or not the email went
    (sign-in reliability, Joel, 26 Oct 2026; defect 9), or None when no link was made. The link is never
    flashed, stored in the session or logged."""
    from app.models.organization import Organization
    from app.models.user import UserMembership
    from app.services.people_access import record_people_event

    membership = UserMembership.query.filter_by(user_id=user.id, organization_id=_org()).first()
    invitation = None
    if membership is not None and _invited_not_activated(membership):
        org = db_session_get(Organization, _org())
        invitation = {"company_name": (getattr(org, "display_name", None) or getattr(org, "legal_name", None) or "Your company"),
                      "invited_by": getattr(current_user, "display_name", "") or ""}
    from app.services.identity import federated

    if federated(user.email):
        return _send_link_via_identity(user, membership, invitation)
    try:
        outcome = send_set_password_link(user, client_ip=request.remote_addr, invitation=invitation)
    except PasswordResetServiceError as exc:
        if exc.code == BLOCK_RATE_LIMITED:
            flash(LINK_RATE_LIMITED.format(email=user.email), "error")
        else:
            flash("This sign-in is deactivated. Reactivate it before sending a link.", "error")
        return None
    action = "INVITATION_SENT" if invitation is not None else "PASSWORD_LINK_SENT"
    from app.services.transactional_email import link_base_url

    link = {"url": f"{link_base_url()}{outcome.path}", "expires_at": outcome.expires_at, "email": user.email,
            "name": user.display_name, "emailed": outcome.delivered, "place": "CalibraytAI"}
    if outcome.delivered:
        if membership is not None:
            record_people_event(organization_id=_org(), membership=membership, action=action, actor=current_user,
                                detail="Emailed; the same one-time link was also shown to "
                                       f"{getattr(current_user, 'display_name', '') or 'the owner'}")
        _confirm_to_sender(user, invitation is not None, outcome)
        flash(LINK_SENT.format(email=user.email, expires=_expires_phrase(outcome)), "success")
        return link
    reason = NOT_DELIVERED_REASONS.get(outcome.status, "the email could not be sent")
    if membership is not None:
        actor = getattr(current_user, "display_name", "") or "the owner"
        record_people_event(organization_id=_org(), membership=membership, action=action, actor=current_user,
                            detail=f"Not emailed ({outcome.status}); one-time link shown to {actor} to give in person")
    flash(LINK_NOT_EMAILED.format(email=user.email, reason=reason, name=user.display_name,
                                  expires=_expires_phrase(outcome)), "error")
    return link


def _send_link_via_identity(user, membership, invitation):
    """One CalibraytAI identity (26 Oct 2026): on the Training Centre a real person's password lives on Production.
    A new person gets their one identity there (an existing identity is never changed: they already have their
    email and password). Pressing Email a link asks Production for a new set-password link. Either way the owner
    gets Production's link to Copy or Text, emailed or not."""
    from app.services.identity import IdentityRefused, IdentityUnavailable, provider_url, remote_issue_link, remote_provision
    from app.services.people_access import record_people_event

    from app.models.organization import Organization

    actor = getattr(current_user, "display_name", "") or "the owner"
    org = db_session_get(Organization, _org())
    company = (getattr(org, "display_name", None) or "the Training Centre") if org else "the Training Centre"
    try:
        if invitation is not None:
            answer = remote_provision(user.email, user.display_name, invited_by=actor, company=company)
            if answer.get("existing"):
                if membership is not None:
                    record_people_event(organization_id=_org(), membership=membership, action="INVITATION_SENT",
                                        actor=current_user, detail="Already has a CalibraytAI sign-in; no link needed")
                flash(f"{user.display_name} already has a CalibraytAI sign-in. They sign in here with the same email "
                      "and password they already use. If they have forgotten it, press Email a link to choose a "
                      "password.", "success")
                return None
        else:
            answer = remote_issue_link(user.email, invited_by=actor, company=company)
    except IdentityRefused as exc:
        flash(str(exc), "error")
        return None
    except IdentityUnavailable:
        flash("CalibraytAI sign-in is not answering right now, so no link was made. Try again in a minute.", "error")
        return None
    if not answer.get("link_path"):
        flash(f"{user.display_name}'s CalibraytAI sign-in was created, but no link could be made just now. "
              "Press Email a link to choose a password in a minute.", "error")
        return None
    emailed = bool(answer.get("emailed"))
    if membership is not None:
        record_people_event(organization_id=_org(), membership=membership,
                            action="INVITATION_SENT" if invitation is not None else "PASSWORD_LINK_SENT",
                            actor=current_user,
                            detail=("Emailed by CalibraytAI sign-in; the same one-time link was also shown to "
                                    f"{actor}") if emailed else
                                   f"Not emailed ({answer.get('email_state')}); one-time link shown to {actor} to give in person")
    from datetime import datetime

    expires_at = datetime.fromisoformat(str(answer["expires_at"]).rstrip("Z")) if answer.get("expires_at") else None
    if emailed:
        flash(f"A link to choose a password was emailed to {user.email}. The same link is below, so you can text it "
              "if the email does not arrive. It sets their one CalibraytAI password, for here and anywhere else they "
              "have access.", "success")
    else:
        flash(f"The email to {user.email} was not sent ({answer.get('email_state')}). Give {user.display_name} the "
              "one-time link below yourself.", "error")
    return {"url": f"{provider_url()}{answer['link_path']}", "expires_at": expires_at, "email": user.email,
            "name": user.display_name, "emailed": emailed, "place": "CalibraytAI"}


def _confirm_to_sender(user, is_invitation, outcome):
    """People & Access (Joel, 23 Oct 2026): tell the person who pressed the button that the invitation or
    set-password link was accepted by the mail service. A separate email to them, never a copy of the real one:
    it has the person's name and address, the kind and the times only, never the link or any part of its token.
    The same transactional service and allowlist as every other send. If it is not delivered, the invitation's
    own outcome is unchanged."""
    from datetime import datetime

    from app.models.transactional_message import TEMPLATE_INVITATION_SENT_CONFIRMATION
    from app.services.local_time import format_local
    from app.services.transactional_email import send_transactional_message

    sender = (getattr(current_user, "email", "") or "").strip()
    if not sender:
        return None
    try:
        return send_transactional_message(
            TEMPLATE_INVITATION_SENT_CONFIRMATION,
            sender,
            {"kind": "invitation" if is_invitation else "password_link",
             "person_name": user.display_name or user.email, "person_email": user.email,
             "sent_at": format_local(datetime.utcnow(), "%b %-d, %Y at %-I:%M %p"),
             "expires": format_local(outcome.expires_at, "%b %-d, %Y at %-I:%M %p")},
            related_type="user",
            related_id=getattr(current_user, "id", None),
        )
    except Exception:  # pragma: no cover - a confirmation never changes the invitation's outcome
        from flask import current_app

        current_app.logger.warning("People & Access: the sender's confirmation email could not be sent")
        return None


EMAIL_KINDS = {
    "ACCOUNT_INVITATION": "Invitation",
    "PASSWORD_RESET": "Set-password link",
}


def _email_rows(email, limit=5):
    from app import db
    from app.models.transactional_message import TransactionalMessage

    address = (email or "").strip().lower()
    if not address:
        return []
    # Sign-in is shared across sites. A matching recipient alone never proves
    # ownership of a proposal, signature or any other company's correspondence.
    from app.models.user import User

    identity = User.query.filter(db.func.lower(User.email) == address).first()
    if identity is None:
        return []
    return (TransactionalMessage.query.filter(
                db.func.lower(TransactionalMessage.to_email) == address,
                TransactionalMessage.template_id.in_(tuple(EMAIL_KINDS)),
                db.or_(
                    db.and_(TransactionalMessage.related_type == "user",
                            TransactionalMessage.related_id == str(identity.id)),
                    # Legacy sign-in messages predate user references.
                    db.and_(TransactionalMessage.related_type.is_(None),
                            TransactionalMessage.related_id.is_(None)),
                ))
            .order_by(TransactionalMessage.created_at.desc(), TransactionalMessage.id.desc()).limit(limit).all())


def _remote_email_history(email, check=False):
    """A real person's sign-in emails on the Training Centre are sent by Production (one identity, 26 Oct 2026)."""
    from datetime import datetime
    from types import SimpleNamespace

    from app.services.identity import IdentityRefused, IdentityUnavailable, remote_email_history

    try:
        answer = remote_email_history(email, check=check)
    except (IdentityUnavailable, IdentityRefused):
        return []
    out = []
    for e in answer.get("emails") or []:
        if e.get("kind") not in EMAIL_KINDS.values():
            continue
        at = datetime.fromisoformat(str(e["at"]).rstrip("Z")) if e.get("at") else None
        state = SimpleNamespace(code=e.get("state"), label=e.get("label"), at=None, detail="",
                                checkable=bool(e.get("checkable")))
        sent = e.get("state") != "NOT_SENT"
        out.append({"at": at, "kind": e.get("kind"), "sent": sent, "state": state, "captured": False,
                    "reason": "" if sent else (e.get("label") or "").replace("Not sent: ", "")})
    return out


def email_history(email, limit=5):
    """The last emails to this person (transactional_messages): when, what kind, and what the mail service
    reported: Delivered, Bounced with its reason, Waiting, or Not sent with a plain reason (sign-in reliability,
    26 Oct 2026: accepted is never shown as delivered). Never a link: the table keeps no link, token or body."""
    from app.services.email_delivery import STATE_CAPTURED, STATE_NOT_SENT, state_of
    from app.services.identity import federated

    if federated(email):
        return _remote_email_history(email)
    out = []
    for row in _email_rows(email, limit):
        state = state_of(row)
        sent = state.code not in (STATE_NOT_SENT,)
        out.append({"at": row.created_at, "kind": EMAIL_KINDS.get(row.template_id, row.template_id.replace("_", " ").title()),
                    "sent": sent, "state": state, "captured": state.code == STATE_CAPTURED,
                    "reason": "" if sent else NOT_DELIVERED_REASONS.get(row.status, "the email could not be sent")})
    return out


def db_session_get(model, ident):
    from app import db

    return db.session.get(model, ident)


def _record(membership, action, detail=""):
    from app.services.people_access import record_people_event

    record_people_event(organization_id=_org(), membership=membership, action=action, actor=current_user, detail=detail)


def _crews_of(membership_id):
    """The person's current crew memberships (read-only here; crews are managed under Crews)."""
    from datetime import date

    from app.models.organization_crew import OrganizationCrew, OrganizationCrewMember
    from app.models.user import UserMembership

    membership = UserMembership.query.get(membership_id)
    if membership is None:
        return []
    rows = (OrganizationCrewMember.query.filter_by(organization_id=_org(), user_id=membership.user_id).all())
    out = []
    for m in rows:
        crew = OrganizationCrew.query.get(m.crew_id)
        ends = m.effective_to
        if crew is not None and (ends is None or ends >= local_today()):
            out.append({"crew": crew, "member": m})
    return out


def _texts_of(membership_id):
    """The person's schedule-text number, consent and consent history (SMS notices, 22 Oct 2026)."""
    from app.services.text_messages import consent_history, contact_for

    membership = UserMembership.query.get(membership_id)
    if membership is None or membership.user is None:
        return {"contact": None, "history": []}
    return {"contact": contact_for(membership.user), "history": consent_history(membership.user_id, limit=10)}


@people_access_bp.route("")
def index():
    from app.services.labour_cost_profile import employees as cost_rows

    people = list_people_access(organization_id=_org(), actor=current_user)
    rows = cost_rows(_org())
    missing = sum(1 for r in rows if r["person"].is_active and not r["complete"])
    return render_template(
        "settings/people/index.html",
        people=people,
        domain_labels=ACCESS_DOMAIN_LABELS,
        employee_cost_state=lambda: {"missing": missing, "count": len(rows)},
    )


@people_access_bp.route("/new", methods=["GET", "POST"])
def new():
    values = {"display_name": "", "email": ""}
    if request.method == "POST":
        values = {
            "display_name": (request.form.get("display_name") or "").strip(),
            "email": (request.form.get("email") or "").strip(),
            "field_only": request.form.get("field_only") == "yes",
        }
        try:
            membership = add_person(
                organization_id=_org(),
                actor=current_user,
                display_name=values["display_name"],
                email=values["email"],
            )
        except PeopleAccessError as exc:
            flash(str(exc), "error")
            return render_template("settings/people/new.html", values=values), 400
        if request.form.get("field_only") == "yes":
            try:
                set_field_only(membership, True, current_user)
                _record(membership, "FIELD_ONLY_MARKED")
            except AccessDomainError as exc:
                flash(f"Added, but not marked Field only: {exc}", "error")
        flash(f"{membership.user.display_name} was added.", "success")
        one_time = _send_link(membership.user)
        if one_time is not None:
            return _detail_page(membership.id, one_time_link=one_time)
        return redirect(url_for("people_access.detail", membership_id=membership.id))
    return render_template("settings/people/new.html", values=values)


@people_access_bp.route("/<int:membership_id>")
def detail(membership_id):
    return _detail_page(membership_id)


def _detail_page(membership_id, one_time_link=None):
    """The person's page. ``one_time_link`` is shown only in this one response, to the owner who just
    made it (emailed or not); the response is never cached."""
    person = _person_or_404(membership_id)
    texts = _texts_of(membership_id)
    page = render_template(
        "settings/people/detail.html",
        person=person,
        domains=sorted(RECOGNIZED_STORED_DOMAINS),
        domain_labels=ACCESS_DOMAIN_LABELS,
        viewer_is_owner=is_instance_owner(current_user, _org()),
        field_only=membership_is_field_only(UserMembership.query.get(membership_id)),
        role_presets=ROLE_PRESETS,
        current_preset=preset_of(UserMembership.query.get(membership_id)),
        history=people_history(organization_id=_org(), membership_id=membership_id),
        crews=_crews_of(membership_id),
        one_time_link=one_time_link,
        texts=texts,
        emails=email_history(person.email),
    )
    if one_time_link is None:
        return page
    return page, 200, {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "same-origin"}


def _act(membership_id, action):
    _person_or_404(membership_id)
    try:
        message = action()
        if message:
            flash(message, "success")
    except PeopleAccessError as exc:
        flash(str(exc), "error")
    return redirect(url_for("people_access.detail", membership_id=membership_id))


@people_access_bp.route("/<int:membership_id>/deactivate", methods=["POST"])
def deactivate(membership_id):
    def run():
        user = deactivate_person(organization_id=_org(), membership_id=membership_id, actor=current_user)
        return f"{user.display_name} is deactivated and signed out. They cannot sign in."

    return _act(membership_id, run)


@people_access_bp.route("/<int:membership_id>/reactivate", methods=["POST"])
def reactivate(membership_id):
    def run():
        user = reactivate_person(organization_id=_org(), membership_id=membership_id, actor=current_user)
        return f"{user.display_name} can sign in again with their password."

    return _act(membership_id, run)


@people_access_bp.route("/<int:membership_id>/check-email", methods=["POST"])
def check_email(membership_id):
    """Ask the mail service what happened to this person's recent emails (sign-in reliability, 26 Oct 2026)."""
    from app.services.email_delivery import check_waiting

    person = _person_or_404(membership_id)
    from app.services.identity import federated

    if federated(person.email):
        _remote_email_history(person.email, check=True)
        flash("Delivery checked with the mail service.", "success")
        return redirect(url_for("people_access.detail", membership_id=membership_id) + "#email-history-heading")
    added, problem = check_waiting(_email_rows(person.email))
    if problem:
        flash(f"Could not ask the mail service: {problem}", "error")
    else:
        flash("Delivery checked with the mail service." if added else
              "Delivery checked: nothing new from the mail service yet.", "success")
    return redirect(url_for("people_access.detail", membership_id=membership_id) + "#email-history-heading")


@people_access_bp.route("/<int:membership_id>/send-link", methods=["POST"])
def send_link(membership_id):
    _person_or_404(membership_id)
    user = membership_user(organization_id=_org(), membership_id=membership_id, actor=current_user)
    one_time = _send_link(user)
    if one_time is not None:
        return _detail_page(membership_id, one_time_link=one_time)
    return redirect(url_for("people_access.detail", membership_id=membership_id))


@people_access_bp.route("/<int:membership_id>/access", methods=["POST"])
def access(membership_id):
    domain = (request.form.get("domain") or "").strip()
    granted = request.form.get("action") == "grant"
    label = ACCESS_DOMAIN_LABELS.get(domain, domain)

    def run():
        set_access_domain(
            organization_id=_org(), membership_id=membership_id, actor=current_user, domain_key=domain, granted=granted
        )
        return f"{label}: {'given' if granted else 'removed'}."

    return _act(membership_id, run)


@people_access_bp.route("/<int:membership_id>/role", methods=["POST"])
def role(membership_id):
    """V2-006: give the person one named role (a bundle of the existing controls; see ROLE_PRESETS)."""
    from app.services.people_access import apply_role_preset

    def run():
        return apply_role_preset(organization_id=_org(), membership_id=membership_id, actor=current_user,
                                 preset_key=request.form.get("preset"))

    return _act(membership_id, run)


@people_access_bp.route("/<int:membership_id>/administrator", methods=["POST"])
def administrator(membership_id):
    appointed = request.form.get("action") == "appoint"

    def run():
        if appointed and membership_is_field_only(UserMembership.query.get(membership_id)):
            raise PeopleAccessError("Remove Field only first: a System Administrator needs the office.")
        set_system_administrator(
            organization_id=_org(), membership_id=membership_id, actor=current_user, appointed=appointed
        )
        return "Appointed System Administrator." if appointed else "No longer a System Administrator."

    return _act(membership_id, run)


@people_access_bp.route("/<int:membership_id>/field-only", methods=["POST"])
def field_only(membership_id):
    """Mark or clear Field only (crew: Field pages and their own account, no office pages)."""
    marked = request.form.get("action") == "mark"

    def run():
        try:
            before = membership_is_field_only(UserMembership.query.get(membership_id))
            set_field_only(membership_id, marked, current_user)
        except AccessDomainError as exc:
            raise PeopleAccessError(str(exc))
        if before != marked:
            _record(membership_id, "FIELD_ONLY_MARKED" if marked else "FIELD_ONLY_CLEARED")
        return ("Marked Field only: Field pages and their own account, no office pages or costs."
                if marked else "Field only removed: office access as before.")

    return _act(membership_id, run)


# ================================================================================================ Employees
# Employee cost profiles and Loaded Labour Rates (Joel, 2 Nov 2026). The same owner / System Administrator wall as
# the rest of People & Access (wages are theirs only). Every employee must have a complete cost profile; one without
# cannot be put on an estimate crew. Sign-in and time entry are not affected.
COST_FIELDS = ("hourly_wage", "paid_hours_per_year", "vacation_weeks", "paid_holidays", "truck_monthly",
               "fuel_monthly", "tool_allowance_annual", "rrsp_percent", "health_premium_monthly",
               "wsib_rate_per_100", "other_employment_cost_annual", "other_employment_cost_note")
IDENTITY_FIELDS = ("full_name", "address", "mobile_number", "email_address")


def _require_employee_cost():
    """Ruling 1 (2 Nov 2026): compensation and loaded labour rates are their own permission (financial_access),
    checked here as well as by this blueprint's owner / System Administrator wall."""
    from app.services.financial_access import can_view_employee_cost

    if not can_view_employee_cost(current_user, _org()):
        abort(403)


@people_access_bp.before_request
def _employee_cost_pages():
    if (request.endpoint or "").startswith("people_access.employee"):
        _require_employee_cost()


def _employee_or_404(person_id):
    from app.models.person import OrganizationPerson

    person = OrganizationPerson.query.filter_by(id=person_id, organization_id=_org()).first()
    if person is None:
        abort(404)
    return person


def _profile_values(profile):
    if profile is None:
        return {}
    values = {f: ("" if getattr(profile, f) is None else str(getattr(profile, f)))
              for f in COST_FIELDS if f != "wsib_rate_per_100"}
    values["wsib_rate_per_100"] = str(profile.wsib_rate_per_100) if profile.wsib_is_override else ""
    return values


def _recover_employee_save(exc, guidance):
    from flask import current_app
    from app import db

    db.session.rollback()
    current_app.logger.error("Save failed on %s (%s)", request.endpoint, type(exc).__name__)
    flash("We couldn’t confirm the save. " + guidance, "error")


def _wsib_display():
    from app.services import labour_cost_profile as LCP

    wsib = LCP.company_wsib(_org())
    wsib["display"] = format(wsib["rate"], ".3f" if wsib["rate"] % Decimal("0.01") else ".2f")
    return wsib


@people_access_bp.route("/employees")
def employees():
    from app.services import labour_cost_profile as LCP

    rows = LCP.employees(_org())
    return render_template("settings/people/employees.html", rows=rows, wsib=_wsib_display(),
                           missing=sum(1 for r in rows if r["person"].is_active and not r["complete"]))


@people_access_bp.route("/employees/wsib", methods=["POST"])
def employees_wsib():
    from app.services import labour_cost_profile as LCP

    try:
        LCP.set_company_wsib(_org(), rate=request.form.get("wsib_rate_per_100"),
                             label=request.form.get("wsib_class_label", ""), actor_user=current_user)
        flash("Company WSIB rate saved. Each employee's loaded rate uses it the next time their cost profile is saved.",
              "success")
    except LCP.CostProfileError as exc:
        flash(str(exc), "error")
        return employees(), 400
    except SQLAlchemyError as exc:
        _recover_employee_save(exc, "Check the company rate above the form before trying again.")
        return employees(), 503
    return redirect(url_for("people_access.employees"))


def _employee_form(person=None, *, values=None, preview=None, status=200):
    from app.services import labour_cost_profile as LCP

    profile = LCP.current_profile(person.id) if person is not None else None
    current = LCP.calculate(LCP.inputs_of(profile)) if profile is not None else None
    if values is None:
        values = _profile_values(profile)
        if person is not None and not values.get("hourly_wage"):
            values["hourly_wage"] = str(person.hourly_wage)
    from app.models.person import OrganizationPerson
    from app.models.user import User, UserMembership

    candidates = []
    linked_user = None
    if person is not None:
        taken = {p.user_id for p in OrganizationPerson.query.filter_by(organization_id=_org()).all()
                 if p.user_id and p.id != person.id}
        for m in UserMembership.query.filter_by(organization_id=_org(), is_active=True).all():
            user = User.query.get(m.user_id)
            if user is not None and user.id not in taken:
                candidates.append(user)
        linked_user = User.query.get(person.user_id) if person.user_id else None
    page = render_template("settings/people/employee.html", person=person, values=values, preview=preview,
                           link_candidates=candidates, linked_user=linked_user,
                           profile=profile, current=current, complete=LCP.is_complete(profile, person),
                           history=LCP.profile_history(person.id) if person is not None else [],
                           wsib=_wsib_display(), defaults=LCP.DEFAULTS)
    return page, status


def _cost_inputs(values, effective_from=None):
    from app.services import labour_cost_profile as LCP
    from app.services.local_time import local_today
    from app.services.payroll_statutory import StatutoryYearError

    year = (effective_from or local_today()).year
    try:
        wsib = LCP.company_wsib(_org(), year=year)
    except StatutoryYearError as exc:
        raise LCP.CostProfileError(f"Payroll rates for {year} are unavailable. Check the work date before saving.") from exc
    return LCP.parse_inputs(values, company_wsib=wsib["rate"], year=year)


@people_access_bp.route("/employees/new", methods=["GET", "POST"])
def employee_new():
    from app.services import labour_cost_profile as LCP
    from app.services.organization_people import PersonAuthorityError, create_person

    if request.method == "GET":
        return _employee_form(values={})
    values = {f: (request.form.get(f) or "").strip() for f in COST_FIELDS + IDENTITY_FIELDS}
    try:
        inputs = _cost_inputs(values)
    except LCP.CostProfileError as exc:
        flash(str(exc), "error")
        return _employee_form(values=values, status=400)
    if request.form.get("action") == "calculate":
        return _employee_form(values=values, preview=LCP.calculate(inputs))
    try:
        identity = create_person(organization_id=_org(), actor=current_user, full_name=values["full_name"],
                                 address=values["address"], mobile_number=values["mobile_number"],
                                 email_address=values["email_address"], hourly_wage=inputs.hourly_wage,
                                 require_contact=False, commit=False)
        person = _employee_or_404(identity.id)
        LCP.save_profile(person, inputs, actor_user=current_user, wsib_override=bool(values["wsib_rate_per_100"]),
                         reason="First cost profile")
    except SQLAlchemyError as exc:
        _recover_employee_save(exc, "Check Employees before trying again. Your entries are still here.")
        return _employee_form(values=values, preview=LCP.calculate(inputs), status=503)
    except PersonAuthorityError as exc:
        flash(str(exc), "error")
        return _employee_form(values=values, preview=LCP.calculate(inputs), status=400)
    flash(f"{person.full_name} added. Loaded labour rate {LCP._money(LCP.calculate(inputs)['loaded_rate'])} per "
          "working hour.", "success")
    return redirect(url_for("people_access.employee", person_id=person.id))


@people_access_bp.route("/employees/<int:person_id>", methods=["GET", "POST"])
def employee(person_id):
    from app.services import labour_cost_profile as LCP

    person = _employee_or_404(person_id)
    if request.method == "GET":
        return _employee_form(person)
    values = {f: (request.form.get(f) or "").strip() for f in COST_FIELDS}
    effective_text = (request.form.get("effective_from") or "").strip()
    effective_from = None
    if effective_text:
        try:
            effective_from = datetime.strptime(effective_text, "%Y-%m-%d").date()
        except ValueError:
            flash("Effective from must be a date (YYYY-MM-DD).", "error")
            return _employee_form(person, values=values, status=400)
    try:
        inputs = _cost_inputs(values, effective_from)
    except LCP.CostProfileError as exc:
        flash(str(exc), "error")
        return _employee_form(person, values=values, status=400)
    if request.form.get("action") == "calculate":
        return _employee_form(person, values=values, preview=LCP.calculate(inputs))
    try:
        _profile, result = LCP.save_profile(
            person, inputs, actor_user=current_user, wsib_override=bool(values["wsib_rate_per_100"]),
            reason=request.form.get("reason", ""), effective_from=effective_from)
    except SQLAlchemyError as exc:
        _recover_employee_save(exc, "Check the cost history below before trying again. Your entries are still here.")
        return _employee_form(person, values=values, status=503)
    flash(f"Cost profile saved for {person.full_name}: loaded labour rate {LCP._money(result['loaded_rate'])} per "
          "working hour. The earlier profile is kept in the history.", "success")
    return redirect(url_for("people_access.employee", person_id=person.id))


@people_access_bp.route("/employees/<int:person_id>/user-link", methods=["POST"])
def employee_user_link(person_id):
    """FG-042 S2: link this employee to the sign-in user who enters their time (or remove the link)."""
    from app.services.employee_rates import EmployeeLinkError, link_person_to_user

    person = _employee_or_404(person_id)
    raw = (request.form.get("user_id") or "").strip()
    try:
        link_person_to_user(_org(), person.id, int(raw) if raw else None, actor=current_user)
        flash("The sign-in account was linked to this employee." if raw
              else "The sign-in link was removed.", "success")
    except SQLAlchemyError as exc:
        _recover_employee_save(exc, "Check the sign-in user below before trying again.")
        return redirect(url_for("people_access.employee", person_id=person_id), code=303)
    except (EmployeeLinkError, ValueError) as exc:
        flash(str(exc) if isinstance(exc, EmployeeLinkError) else "Choose a user from the list.", "error")
    return redirect(url_for("people_access.employee", person_id=person.id))
