"""V2 P1 (V2-101): require two-factor sign-in for administrators and owners.

Off unless V2_ENFORCE_ADMIN_MFA is set, so no existing deployment changes behaviour. When on, a person who administers
any company they belong to must (1) enrol an authenticator, then (2) enter a code at every sign-in. Until the second
step is done the session can reach only the code page, the enrolment page and sign-out."""
from __future__ import annotations

import os

from flask import redirect, request, session, url_for
from flask_login import current_user

SESSION_PENDING = "mfa_pending_user_id"
SESSION_OK = "mfa_ok_user_id"
ALLOWED_ENDPOINTS = {"auth.login_mfa", "auth.mfa_enrol", "auth.logout", "static", "session_status.status",
                     "session_status.keepalive", "favicon"}


def flag_on() -> bool:
    return (os.environ.get("V2_ENFORCE_ADMIN_MFA") or "").strip().lower() in ("1", "true", "yes", "on")


def required_for(user) -> bool:
    """True when enforcement is on and the person administers any company they are an active member of."""
    if not flag_on() or user is None or not getattr(user, "is_authenticated", True):
        return False
    from app.models.user import UserMembership
    from app.services.documents.access import is_people_admin

    rows = UserMembership.query.filter_by(user_id=user.id, is_active=True).all()
    return any(is_people_admin(user, m.organization_id) for m in rows)


def passed(user) -> bool:
    return session.get(SESSION_OK) == user.id


def mark_passed(user) -> None:
    session[SESSION_OK] = user.id
    session.pop(SESSION_PENDING, None)


def clear() -> None:
    session.pop(SESSION_OK, None)
    session.pop(SESSION_PENDING, None)


def gate():
    """before_request: an authenticated administrator who has not passed the second step is sent to finish it."""
    if not flag_on() or not getattr(current_user, "is_authenticated", False):
        return None
    if request.endpoint in ALLOWED_ENDPOINTS or passed(current_user):
        return None
    if not required_for(current_user):
        return None
    from app.services import admin_mfa

    if admin_mfa.is_enrolled(current_user.id):
        session[SESSION_PENDING] = current_user.id
        return redirect(url_for("auth.login_mfa", next=request.full_path.rstrip("?")))
    return redirect(url_for("auth.mfa_enrol"))
