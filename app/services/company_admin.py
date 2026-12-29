"""V2 M1: company lifecycle, customer contacts and customer locations.

Rules: nothing is deleted (suspend/archive keep every record); a contact or location always belongs to the same company as
its customer (checked here, because a customer is the only thing that gives it a tenant); one primary contact per customer;
company lifecycle changes are written to an append-only event row.
"""
from typing import Optional

from app import db
from app.models.client import Client
from app.models.company_admin import (
    LIFECYCLE_ACTIVE,
    LIFECYCLE_ARCHIVED,
    LIFECYCLE_STATUSES,
    LIFECYCLE_SUSPENDED,
    ClientContact,
    ClientLocation,
    OrganizationLifecycleEvent,
)
from app.models.organization import Organization

_ALLOWED = {
    LIFECYCLE_ACTIVE: {LIFECYCLE_SUSPENDED, LIFECYCLE_ARCHIVED},
    LIFECYCLE_SUSPENDED: {LIFECYCLE_ACTIVE, LIFECYCLE_ARCHIVED},
    LIFECYCLE_ARCHIVED: {LIFECYCLE_ACTIVE},  # reinstating an archived company is allowed, deleting never is
}


class CompanyAdminError(Exception):
    def __init__(self, code: str, message: Optional[str] = None):
        super().__init__(message or code)
        self.code = code


def set_lifecycle(organization_id: str, to_status: str, *, reason: Optional[str] = None,
                  user_id: Optional[int] = None, instance_owner_org_id: Optional[str] = None) -> Organization:
    """Move a company between ACTIVE, SUSPENDED and ARCHIVED. The instance-owning company (passed by the caller) can never
    be suspended or archived, so the platform can always be administered."""
    if to_status not in LIFECYCLE_STATUSES:
        raise CompanyAdminError("UNKNOWN_STATUS", f"Unknown company status {to_status!r}")
    org = db.session.get(Organization, organization_id)
    if org is None:
        raise CompanyAdminError("UNKNOWN_COMPANY")
    current = org.lifecycle_status or LIFECYCLE_ACTIVE
    if current == to_status:
        return org
    if to_status not in _ALLOWED[current]:
        raise CompanyAdminError("TRANSITION_NOT_ALLOWED", f"{current} -> {to_status}")
    if to_status != LIFECYCLE_ACTIVE and instance_owner_org_id and organization_id == instance_owner_org_id:
        raise CompanyAdminError("INSTANCE_OWNER_PROTECTED", "The instance-owning company cannot be suspended or archived")
    org.lifecycle_status = to_status
    org.is_active = to_status == LIFECYCLE_ACTIVE
    db.session.add(OrganizationLifecycleEvent(organization_id=organization_id, from_status=current, to_status=to_status,
                                              reason=(reason or None), changed_by_user_id=user_id))
    db.session.flush()
    return org


def is_operational(organization_id: str) -> bool:
    org = db.session.get(Organization, organization_id)
    return bool(org and (org.lifecycle_status or LIFECYCLE_ACTIVE) == LIFECYCLE_ACTIVE)


def _client_in(organization_id: str, client_id: int) -> Client:
    client = db.session.get(Client, client_id)
    if client is None or client.organization_id != organization_id:
        # Same answer for "no such customer" and "another company's customer": nothing about other companies leaks.
        raise CompanyAdminError("UNKNOWN_CLIENT")
    return client


def add_contact(organization_id: str, client_id: int, *, name: str, role_title: Optional[str] = None,
                email: Optional[str] = None, phone: Optional[str] = None, is_primary: bool = False,
                notes: Optional[str] = None) -> ClientContact:
    name = (name or "").strip()
    if not name:
        raise CompanyAdminError("NAME_REQUIRED")
    _client_in(organization_id, client_id)
    first = ClientContact.query.filter_by(client_id=client_id, is_active=True).count() == 0
    contact = ClientContact(organization_id=organization_id, client_id=client_id, name=name, role_title=role_title,
                            email=(email or None), phone=(phone or None), notes=notes, is_primary=False)
    db.session.add(contact)
    db.session.flush()
    if is_primary or first:
        set_primary_contact(organization_id, contact.id)
    return contact


def set_primary_contact(organization_id: str, contact_id: int) -> ClientContact:
    contact = db.session.get(ClientContact, contact_id)
    if contact is None or contact.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_CONTACT")
    if not contact.is_active:
        raise CompanyAdminError("CONTACT_INACTIVE")
    for other in ClientContact.query.filter_by(client_id=contact.client_id).all():
        other.is_primary = other.id == contact.id
    db.session.flush()
    return contact


def deactivate_contact(organization_id: str, contact_id: int) -> ClientContact:
    contact = db.session.get(ClientContact, contact_id)
    if contact is None or contact.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_CONTACT")
    was_primary = contact.is_primary
    contact.is_active = False
    contact.is_primary = False
    if was_primary:
        nxt = (ClientContact.query.filter_by(client_id=contact.client_id, is_active=True)
               .order_by(ClientContact.id.asc()).first())
        if nxt is not None:
            nxt.is_primary = True
    db.session.flush()
    return contact


def contacts_for(organization_id: str, client_id: int, *, include_inactive: bool = False):
    _client_in(organization_id, client_id)
    q = ClientContact.query.filter_by(organization_id=organization_id, client_id=client_id)
    if not include_inactive:
        q = q.filter_by(is_active=True)
    return q.order_by(ClientContact.is_primary.desc(), ClientContact.id.asc()).all()


def add_location(organization_id: str, client_id: int, *, label: str, street_address: Optional[str] = None,
                 unit: Optional[str] = None, city: Optional[str] = None, province_state: Optional[str] = None,
                 postal_code: Optional[str] = None, country: Optional[str] = None, is_billing: bool = False,
                 is_service: bool = False, access_notes: Optional[str] = None) -> ClientLocation:
    label = (label or "").strip()
    if not label:
        raise CompanyAdminError("LABEL_REQUIRED")
    _client_in(organization_id, client_id)
    loc = ClientLocation(organization_id=organization_id, client_id=client_id, label=label, street_address=street_address,
                         unit=unit, city=city, province_state=province_state, postal_code=postal_code, country=country,
                         is_billing=is_billing, is_service=is_service, access_notes=access_notes)
    db.session.add(loc)
    db.session.flush()
    return loc


def address_line(location) -> str:
    """The whole address as one line, the way a person would write it on an envelope: street and unit, city, province or state,
    postal code. Used wherever a crew, supplier or customer has to find the place."""
    street = " ".join(x.strip() for x in (location.street_address, location.unit) if x and x.strip())
    return ", ".join(x for x in (street, (location.city or "").strip(), (location.province_state or "").strip(),
                                 (location.postal_code or "").strip()) if x)


SITE_FIELDS = ("label", "street_address", "unit", "city", "province_state", "postal_code", "access_notes")


def site_values(location) -> dict:
    return {f: (getattr(location, f) or "") for f in SITE_FIELDS}


def edit_location(organization_id: str, location_id: int, values: dict) -> ClientLocation:
    """Correct a site's name, address or access notes in place. Open quotes and calls at the site keep pointing at it, so the
    crew's phone, the supplier's delivery address and the next invoice all read the corrected address."""
    loc = db.session.get(ClientLocation, location_id)
    if loc is None or loc.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_LOCATION")
    label = (values.get("label") or "").strip()
    if not label:
        raise CompanyAdminError("LABEL_REQUIRED")
    loc.label = label[:120]
    for f in SITE_FIELDS[1:]:
        v = (values.get(f) or "").strip()
        setattr(loc, f, v or None)
    db.session.flush()
    return loc


SITE_USES = {"service": (False, True), "billing": (True, False), "both": (True, True)}   # use -> (is_billing, is_service)


def site_use(location) -> str:
    return {(False, True): "service", (True, False): "billing", (True, True): "both"}.get((bool(location.is_billing), bool(location.is_service)), "service")


def set_location_use(organization_id: str, location_id: int, use: str) -> ClientLocation:
    """Change what an address is used for. Refused (plainly) when it would take a service address away from work still in flight:
    an open quote or an unfinished call at that address."""
    if use not in SITE_USES:
        raise CompanyAdminError("UNKNOWN_USE")
    loc = db.session.get(ClientLocation, location_id)
    if loc is None or loc.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_LOCATION")
    billing, service = SITE_USES[use]
    if loc.is_service and not service:
        from app.models.quick_quote import QuickQuote
        from app.models.service_work_order import ServiceWorkOrder, SWO_CANCELLED, SWO_COMPLETED
        if (QuickQuote.query.filter(QuickQuote.organization_id == organization_id, QuickQuote.location_id == loc.id,
                                    QuickQuote.status.in_(("DRAFT", "SENT", "ACCEPTED"))).count()
                or ServiceWorkOrder.query.filter(ServiceWorkOrder.organization_id == organization_id, ServiceWorkOrder.location_id == loc.id,
                                                 ServiceWorkOrder.status.notin_((SWO_COMPLETED, SWO_CANCELLED))).count()):
            raise CompanyAdminError("SITE_IN_USE")
    loc.is_billing, loc.is_service = billing, service
    db.session.flush()
    return loc


def deactivate_location(organization_id: str, location_id: int) -> ClientLocation:
    loc = db.session.get(ClientLocation, location_id)
    if loc is None or loc.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_LOCATION")
    if loc.is_active and location_in_open_work(organization_id, loc.id):
        raise CompanyAdminError("SITE_IN_USE_REMOVE")
    loc.is_active = False
    db.session.flush()
    return loc


def location_in_open_work(organization_id: str, location_id: int) -> bool:
    """An open quote (draft, sent or accepted) or an unfinished service call is still using this address."""
    from app.models.quick_quote import QuickQuote
    from app.models.service_work_order import ServiceWorkOrder, SWO_CANCELLED, SWO_COMPLETED
    return bool(QuickQuote.query.filter(QuickQuote.organization_id == organization_id, QuickQuote.location_id == location_id,
                                        QuickQuote.status.in_(("DRAFT", "SENT", "ACCEPTED"))).count()
                or ServiceWorkOrder.query.filter(ServiceWorkOrder.organization_id == organization_id,
                                                 ServiceWorkOrder.location_id == location_id,
                                                 ServiceWorkOrder.status.notin_((SWO_COMPLETED, SWO_CANCELLED))).count())


def reactivate_location(organization_id: str, location_id: int) -> ClientLocation:
    loc = db.session.get(ClientLocation, location_id)
    if loc is None or loc.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_LOCATION")
    loc.is_active = True
    db.session.flush()
    return loc


def reactivate_contact(organization_id: str, contact_id: int) -> ClientContact:
    """Bring a removed contact back. It does not become the main contact again; whoever is main now stays main."""
    contact = db.session.get(ClientContact, contact_id)
    if contact is None or contact.organization_id != organization_id:
        raise CompanyAdminError("UNKNOWN_CONTACT")
    contact.is_active = True
    db.session.flush()
    return contact


def project_values_for_site(organization_id: str, client_id, site_id):
    """The project form's own field values for starting a job at one of the customer's saved sites (V2-017); {} when the
    site is not this customer's active site in this company (the form then simply opens empty)."""
    try:
        cid, sid = int(client_id), int(site_id)
    except (TypeError, ValueError):
        return {}
    loc = ClientLocation.query.filter_by(id=sid, client_id=cid, organization_id=organization_id, is_active=True).first()
    client = db.session.get(Client, cid)
    if loc is None or client is None or client.organization_id != organization_id or site_use(loc) == "billing":
        return {}
    street = " ".join(x for x in [loc.street_address, loc.unit] if x)
    return {"client_id": str(cid), "street": street, "municipality": loc.city or "", "province_state": loc.province_state or "",
            "postal_zip": loc.postal_code or "", "country": loc.country or "",
            "address": ", ".join(x for x in [street, loc.city, loc.province_state, loc.postal_code] if x),
            "site_id": str(loc.id), "site_label": loc.label, "site_access_notes": loc.access_notes or ""}


def locations_for(organization_id: str, client_id: int, *, include_inactive: bool = False):
    _client_in(organization_id, client_id)
    q = ClientLocation.query.filter_by(organization_id=organization_id, client_id=client_id)
    if not include_inactive:
        q = q.filter_by(is_active=True)
    return q.order_by(ClientLocation.id.asc()).all()


def select_project_site(organization_id: str, project, site_id):
    """Link a project to one of its own customer's active saved sites (V2-017), or clear the link when site_id is blank.
    The printed address is never changed here. A site of another customer or company is refused (CompanyAdminError)."""
    if project is None or project.organization_id != organization_id:
        raise CompanyAdminError("Project not found.")
    if site_id in (None, "", 0, "0"):
        project.client_location_id = None
        return None
    try:
        sid = int(site_id)
    except (TypeError, ValueError):
        raise CompanyAdminError("Choose one of this customer's saved sites.")
    loc = ClientLocation.query.filter_by(id=sid, client_id=project.client_id, organization_id=organization_id,
                                         is_active=True).first()
    if loc is None:
        raise CompanyAdminError("Choose one of this customer's saved sites.")
    if site_use(loc) == "billing":
        raise CompanyAdminError("This address is for billing only. Choose a work site or change its use in Contacts and sites.")
    project.client_location_id = loc.id
    return loc


def project_site(organization_id: str, project):
    """The saved site a project is linked to (None when none, or when it was since removed from the customer)."""
    if project is None or not getattr(project, "client_location_id", None):
        return None
    return ClientLocation.query.filter_by(id=project.client_location_id, organization_id=organization_id).first()
