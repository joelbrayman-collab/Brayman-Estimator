"""V2-095 warranty register and handover for a finished job.

A warranty has a kind, a term in months from a start date (normally completion) and a computed expiry. A callback is logged
against a warranty (or, openly, outside any) and may open a service call for the job's customer and site, so warranty work is
dispatched, timed and costed like any other call without a new project. Expired warranties refuse a callback unless the office
says it is being honoured anyway."""
from __future__ import annotations

import calendar
from datetime import date
from typing import List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.project import Project
from app.models.warranty import KIND_LABELS, WARRANTY_KINDS, ProjectWarranty, WarrantyCallback
from app.services import service_work_orders as sw
from app.services.local_time import local_today
from app.services.service_work_orders import ServiceError, _actor

SOON_DAYS = 60


def project_or_error(org, project_id) -> Project:
    p = db.session.get(Project, int(project_id)) if str(project_id or "").isdigit() else None
    if p is None or p.organization_id != org:
        raise ServiceError("Not found.")
    return p


def add_months(day: date, months: int) -> date:
    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return date(y, m, min(day.day, calendar.monthrange(y, m)[1]))


def status_of(w: ProjectWarranty, today: Optional[date] = None) -> str:
    today = today or local_today()
    if today < w.starts_on:
        return "UPCOMING"
    if w.expires_on < today:
        return "EXPIRED"
    return "EXPIRES_SOON" if (w.expires_on - today).days <= SOON_DAYS else "ACTIVE"


STATUS_WORDS = {"UPCOMING": "Starts later", "ACTIVE": "In force", "EXPIRES_SOON": "Expires soon", "EXPIRED": "Expired"}


def add_warranty(org, project_id, *, user, kind, description, term_months, starts_on, provider="", terms="",
                 submission_token=None) -> ProjectWarranty:
    _actor(user)
    token = ((submission_token or "").strip()[:64]) or None
    if token:
        earlier = ProjectWarranty.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    project = project_or_error(org, project_id)
    if kind not in WARRANTY_KINDS:
        raise ServiceError("Choose what kind of warranty it is.")
    text = " ".join((description or "").split())
    if not text:
        raise ServiceError("Say what is covered.")
    try:
        months = int(str(term_months).strip())
    except ValueError:
        raise ServiceError("Enter the term in whole months.")
    if months < 1 or months > 600:
        raise ServiceError("The term must be between 1 and 600 months.")
    if not isinstance(starts_on, date):
        raise ServiceError("Enter the start date as year-month-day.")
    row = ProjectWarranty(organization_id=org, project_id=project.id, kind=kind, description=text[:300],
                          provider=" ".join((provider or "").split())[:160] or None, term_months=months, starts_on=starts_on,
                          expires_on=add_months(starts_on, months), terms=(terms or "").strip()[:4000],
                          submission_token=token, created_by_name=_actor(user))
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        earlier = ProjectWarranty.query.filter_by(organization_id=org, submission_token=token).first() if token else None
        if earlier is None:
            raise
        earlier.replayed = True
        return earlier
    return row


def warranties(org, project_id) -> List[ProjectWarranty]:
    return (ProjectWarranty.query.filter_by(organization_id=org, project_id=int(project_id))
            .order_by(ProjectWarranty.expires_on, ProjectWarranty.id).all())


def callbacks(org, project_id) -> List[WarrantyCallback]:
    return (WarrantyCallback.query.filter_by(organization_id=org, project_id=int(project_id))
            .order_by(WarrantyCallback.id.desc()).all())


def log_callback(org, project_id, *, user, description, warranty_id=None, reported_on=None, open_service_call=True,
                 honour_expired=False, submission_token=None) -> WarrantyCallback:
    _actor(user)
    token = ((submission_token or "").strip()[:64]) or None
    if token:
        earlier = WarrantyCallback.query.filter_by(organization_id=org, submission_token=token).first()
        if earlier is not None:
            earlier.replayed = True
            return earlier
    project = project_or_error(org, project_id)
    text = " ".join((description or "").split())
    if not text:
        raise ServiceError("Say what the customer reported.")
    warranty = None
    if warranty_id not in (None, ""):
        warranty = db.session.get(ProjectWarranty, int(warranty_id)) if str(warranty_id).isdigit() else None
        if warranty is None or warranty.organization_id != org or warranty.project_id != project.id:
            raise ServiceError("Choose a warranty on this job.")
    day = reported_on or local_today()
    outside = warranty is None or day > warranty.expires_on or day < warranty.starts_on
    if warranty is not None and day > warranty.expires_on and not honour_expired:
        raise ServiceError(f"That warranty ended on {warranty.expires_on}. Tick 'honour it anyway' to log the callback.")
    cb = WarrantyCallback(organization_id=org, project_id=project.id, warranty_id=warranty.id if warranty else None,
                          reported_on=day, description=text[:500], outside_warranty=outside, status="OPEN",
                          submission_token=token, created_by_name=_actor(user))
    db.session.add(cb)
    db.session.flush()
    if open_service_call:
        if not project.client_id or not project.client_location_id:
            db.session.rollback()
            raise ServiceError("Choose the job's customer site first, so the call knows where to go.")
        order = sw.create(org, user=user, client_id=project.client_id, location_id=project.client_location_id,
                          summary=f"Warranty: {text[:240]}", details=f"Warranty callback on {project.name}. " +
                          (f"Covered by: {warranty.description}." if warranty and not outside else "Outside the written warranty."),
                          submission_token=f"warranty-cb-{cb.id}")
        cb.work_order_id = order.id
    db.session.commit()
    return cb


def resolve_callback(org, project_id, callback_id, *, user, resolution) -> WarrantyCallback:
    _actor(user)
    cb = db.session.get(WarrantyCallback, int(callback_id)) if str(callback_id or "").isdigit() else None
    if cb is None or cb.organization_id != org or cb.project_id != int(project_id):
        raise ServiceError("Not found.")
    if cb.status == "RESOLVED":
        raise ServiceError("That callback is already resolved.")
    note = " ".join((resolution or "").split())
    if not note:
        raise ServiceError("Say what was done.")
    cb.status, cb.resolved_on, cb.resolution = "RESOLVED", local_today(), note[:500]
    db.session.commit()
    return cb


def _site_label(project) -> str:
    from app.models.company_admin import ClientLocation

    loc = db.session.get(ClientLocation, project.client_location_id) if project.client_location_id else None
    return loc.label if loc is not None else ""


def handover(org, project_id) -> dict:
    """Everything the customer is handed at closeout: the job, the open items still outstanding, and each warranty."""
    from app.models.punch_list import PUNCH_LIST_STATUS_OPEN, ProjectPunchListItem
    from app.models.organization import Organization

    project = project_or_error(org, project_id)
    company = db.session.get(Organization, org)
    open_punch = ProjectPunchListItem.query.filter_by(organization_id=org, project_id=project.id,
                                                      status=PUNCH_LIST_STATUS_OPEN).count()
    return {"company": (company.display_name or company.legal_name or "").strip(), "project": project,
            "customer": project.client.name if getattr(project, "client", None) else "",
            "site": (_site_label(project)),
            "closed": project.operating_state == "CLOSED", "open_punch": open_punch,
            "warranties": [(w, status_of(w)) for w in warranties(org, project.id)]}


def handover_pdf(org, project_id) -> bytes:
    from app.services import service_documents as docs

    return docs.render_handover_pdf(handover(org, project_id))


# ---------------------------------------------------------------------------------------------------------------------
# Captured delivery: the handover summary, and expiry reminders. Everything goes through the one email pipeline, so with the
# local/test transport or an allow-list it is CAPTURED, never sent. No schema change: what was already sent is read back from
# the captured message rows, so a reminder goes out once per warranty.
def _customer_email(project) -> str:
    client = getattr(project, "client", None)
    return ((getattr(client, "email", None) or "").strip()) if client is not None else ""


def send_handover(org, project_id, *, user, to: str = ""):
    from app.models.transactional_message import TEMPLATE_WARRANTY_HANDOVER
    from app.services import transactional_email as tx

    _actor(user)
    h = handover(org, project_id)
    project = h["project"]
    email = (to or "").strip() or _customer_email(project)
    if not email:
        raise ServiceError("There is no email address for the customer. Add one on the customer, or download the PDF.")
    if not h["closed"]:
        raise ServiceError("Close the project before sending the handover.")
    message = tx.send_transactional_message(
        TEMPLATE_WARRANTY_HANDOVER, email,
        {"company_name": h["company"], "site": h["site"], "open_punch": str(h["open_punch"]), "organization_id": org},
        related_type="WARRANTY_HANDOVER", related_id=project.id,
        attachments=(tx.EmailAttachment(filename=f"handover-{project.id}.pdf", content=handover_pdf(org, project.id)),))
    db.session.commit()
    return message


def handover_deliveries(project_id):
    from app.models.transactional_message import TransactionalMessage

    return (TransactionalMessage.query.filter_by(related_type="WARRANTY_HANDOVER", related_id=str(project_id))
            .order_by(TransactionalMessage.id.desc()).all())


def expiring(org, *, today: Optional[date] = None, within_days: int = SOON_DAYS):
    """Warranties in this company that end within the window and have not yet ended, soonest first, across all projects."""
    today = today or local_today()
    rows = (ProjectWarranty.query.filter_by(organization_id=org).order_by(ProjectWarranty.expires_on).all())
    return [w for w in rows if w.starts_on <= today and 0 <= (w.expires_on - today).days <= within_days]


def reminder_status(w: ProjectWarranty) -> Optional[str]:
    from app.models.transactional_message import TransactionalMessage

    row = TransactionalMessage.query.filter_by(related_type="WARRANTY_EXPIRY", related_id=str(w.id)).first()
    return row.status if row else None


def reminder_sent(w: ProjectWarranty) -> bool:
    # Any recorded attempt suppresses replay, independently of the delivery result.
    return reminder_status(w) is not None


def send_expiry_reminders(org, *, user, today: Optional[date] = None, within_days: int = SOON_DAYS) -> dict:
    """One captured reminder per expiring warranty (never twice). Warranties whose customer has no email are reported, not
    skipped silently."""
    from app.models.organization import Organization
    from app.models.transactional_message import TEMPLATE_WARRANTY_EXPIRY
    from app.services import transactional_email as tx

    _actor(user)
    company = db.session.get(Organization, org)
    name = (company.display_name or company.legal_name or "").strip()
    sent, already, no_email = [], [], []
    for w in expiring(org, today=today, within_days=within_days):
        if reminder_sent(w):
            already.append(w)
            continue
        email = _customer_email(db.session.get(Project, w.project_id))
        if not email:
            no_email.append(w)
            continue
        try:
            tx.send_transactional_message(
                TEMPLATE_WARRANTY_EXPIRY, email,
                {"company_name": name, "description": w.description, "expires_on": w.expires_on.isoformat(),
                 "organization_id": org}, related_type="WARRANTY_EXPIRY", related_id=w.id)
        except tx.TransactionalEmailError:
            no_email.append(w)
            continue
        sent.append(w)
    db.session.commit()
    return {"sent": sent, "already": already, "no_email": no_email}
