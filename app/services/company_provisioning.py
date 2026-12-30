"""V2-001: the platform owner creates a second company (and its first administrator) without developer or database work.

Only the Instance Owner of the instance-owning company (ORG-001) may do this. A new company starts ACTIVE with its own
administrator (who becomes that company's Instance Owner) and one chosen trade as its primary. Nobody types or sees a
password: the administrator gets a one-time set-your-password link. A person who already has a sign-in is never attached
to a second company here. Everything is scoped by company id from the first row.
"""
from __future__ import annotations

import re
import secrets
from typing import Optional

from app import db
from app.models.organization import Organization
from app.models.user import User, UserMembership
from app.services import trade_profiles
from app.services.auth import hash_password, normalize_email
from app.services.instance_authority import is_instance_owner, set_instance_owner
from app.services.organizations import DEFAULT_ORGANIZATION_ID

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ProvisioningError(Exception):
    """A plain-language refusal the screen can show as it is."""


def can_provision(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", True) and is_instance_owner(user, DEFAULT_ORGANIZATION_ID))


def _next_id() -> str:
    top = 1
    for (oid,) in db.session.query(Organization.id).all():
        m = re.fullmatch(r"ORG-(\d+)", oid or "")
        if m:
            top = max(top, int(m.group(1)))
    return f"ORG-{top + 1:03d}"


def provision_company(actor, *, legal_name, display_name, admin_email, admin_name, trade_key,
                      region: Optional[str] = None, currency: str = "CAD", tax_jurisdiction: Optional[str] = None,
                      address: Optional[str] = None, additional_trades=()) -> dict:
    if not can_provision(actor):
        raise ProvisioningError("Only the platform owner can create a company.")
    legal_name, display_name, admin_name = (" ".join((v or "").split()) for v in (legal_name, display_name, admin_name))
    email = normalize_email(admin_email)
    if not legal_name:
        raise ProvisioningError("Enter the company's legal name.")
    if not admin_name:
        raise ProvisioningError("Enter the administrator's name.")
    if not _EMAIL.match(email):
        raise ProvisioningError("Enter the administrator's email address.")
    if (currency or "").upper() not in ("CAD", "USD"):
        raise ProvisioningError("Choose Canadian or US dollars.")
    if User.query.filter_by(email=email).first() is not None:
        raise ProvisioningError("That email already has a sign-in. Use a different one for this company's administrator.")
    if Organization.query.filter(db.func.lower(Organization.legal_name) == legal_name.lower()).first() is not None:
        raise ProvisioningError("A company with that legal name already exists.")
    trade_profiles.seed_starter_profiles()
    extras = tuple(dict.fromkeys(k for k in additional_trades if k != trade_key))
    try:
        trade_profiles._profile(trade_key)
        for key in extras:
            trade_profiles._profile(key)
    except trade_profiles.TradeProfileError:
        raise ProvisioningError("Choose one of the trades in the list.")
    org = Organization(id=_next_id(), legal_name=legal_name[:255], display_name=(display_name or legal_name)[:255],
                       primary_address=(address or None), default_region=(region or None), currency=currency.upper(),
                       tax_jurisdiction=tax_jurisdiction or "Ontario (HST 13%)", is_active=True)
    db.session.add(org)
    admin = User(email=email, display_name=admin_name[:150], password_hash=hash_password(secrets.token_urlsafe(48)),
                 is_active=True)  # a password nobody knows; the administrator sets their own from the link
    db.session.add(admin)
    db.session.flush()
    membership = UserMembership(user_id=admin.id, organization_id=org.id, is_active=True)
    db.session.add(membership)
    db.session.flush()
    set_instance_owner(org.id, membership.id, actor)
    trade_profiles.enable_trade(org.id, trade_key, user_id=getattr(actor, "id", None), primary=True)
    for key in extras:
        trade_profiles.enable_trade(org.id, key, user_id=getattr(actor, "id", None))
    db.session.commit()
    from app.services.password_reset import issue_link_without_email
    path, expires = issue_link_without_email(admin)
    return {"organization": org, "admin": admin, "set_password_path": path, "expires_at": expires}


def update_company_details(actor, organization_id: str, *, address: Optional[str], region: Optional[str]) -> Organization:
    """Add or correct a company's address and region after it was created (the setup step "Confirm your company details")."""
    if not can_provision(actor):
        raise ProvisioningError("Only the platform owner can change a company's details.")
    org = db.session.get(Organization, organization_id)
    if org is None:
        raise ProvisioningError("Company not found.")
    address, region = (" ".join((v or "").split()) for v in (address, region))
    if not address or not region:
        raise ProvisioningError("Enter both the address and the region.")
    org.primary_address, org.default_region = address[:255], region[:100]
    db.session.commit()
    return org


def companies():
    return Organization.query.order_by(Organization.id).all()


def setup_progress(organization_id: str) -> list:
    """The guided checklist for a new company's administrator: what is done and what to do next, from the company's own data."""
    from app.models import Client
    from app.models.company_admin import ClientLocation
    from app.models.user import UserMembership as UM
    org = db.session.get(Organization, organization_id)
    if org is None:
        raise ProvisioningError("Company not found.")
    trade = trade_profiles.primary_profile(organization_id)
    people = UM.query.filter_by(organization_id=organization_id, is_active=True).count()
    from app.models.brand_profile import OrganizationBrandProfile
    branded = OrganizationBrandProfile.query.filter_by(organization_id=organization_id).count() > 1  # saved by the owner after the starting version
    customers = Client.query.filter_by(organization_id=organization_id).count()
    places = ClientLocation.query.filter_by(organization_id=organization_id, is_active=True, is_service=True).count()  # a billing-only address is not where work happens
    steps = [
        ("company", "Confirm your company details", bool(org.primary_address and org.default_region),
         "Add the company address and region.", "/getting-started"),
        ("brand", "Your name, logo and colours", branded, "Save how customers see your company on proposals and documents.", "/settings/brand-profile"),
        ("trade", "Your trade", trade is not None, "Choose the trade this company works in.", "/getting-started"),
        ("team", "Add your team", people > 1, "Invite the people who will use the platform.", "/settings/people"),
        ("customer", "Add your first customer", customers > 0, "Add a customer to quote or send someone to.", "/clients"),
        ("address", "Add the customer's service address", places > 0, "A place where the work happens (a billing-only address does not count).", "/clients"),
    ]
    return [{"key": k, "title": t, "done": bool(d), "hint": h, "href": href} for k, t, d, h, href in steps]
