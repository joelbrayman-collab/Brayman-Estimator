"""Press an Office call-page button the way a browser does: read the form the page serves right now and post exactly what it carries.

The payment, void, send and reverse forms are served with a hidden invoice reference (and, for payment, void and send, a state basis).
`submit` copies those hidden fields from the served form and nothing else. When the page serves no such form (no live invoice, a void
with a payment standing, a reversal of a reversed payment) the post goes out as it is, with no reference, and the service refuses it.
Nothing is read from the database and nothing is filled in on the test's behalf.
"""
from lxml import html as _html


def served_fields(client, path):
    """The hidden fields the call page serves on the form whose action is `path` ({} when the page serves no such form)."""
    call = path.split("/")[2]
    page = client.get(f"/service/{call}")
    if page.status_code != 200:
        return {}
    for form in _html.fromstring(page.data).xpath("//form"):
        if (form.get("action") or "").split("?")[0] == path:
            return {el.get("name"): el.get("value") or "" for el in form.xpath(".//input[@type='hidden']")
                    if el.get("name") in ("invoice_id", "basis", "billing_basis", "closeout_basis")}
    return {}


def submit(client, path, data=None, **kwargs):
    return client.post(path, data={**(data or {}), **served_fields(client, path)}, **kwargs)


def current_state(order_id):
    """For older fixtures that act on a call without opening its page: the state the page would carry right now (status, cycle and
    price number), read from the service, so the press is as fresh as one made from a freshly opened page."""
    from app import db
    from app.models.service_work_order import ServiceWorkOrder
    from app.services import service_work_orders as sw

    db.session.expire_all()
    o = db.session.get(ServiceWorkOrder, int(order_id))
    from app.services import service_job as sj

    return {"seen_status": o.status, "seen_cycle": str(sw.cycle(o.organization_id, o.id)), "seen_pricing": str(sw.pricing_version(o.organization_id, o.id)),
            "billing_basis": sj.billing_basis(o.organization_id, o.id), "closeout_basis": sj.closeout_basis(o.organization_id, o.id)}


def confirm_args(order_id):
    s = current_state(order_id)
    return {"seen_cycle": int(s["seen_cycle"]), "seen_pricing": int(s["seen_pricing"])}


def co_rev(change_order_id):
    """For older fixtures that act on a change order without opening its page: the revision the page would carry right now."""
    from app import db
    from app.models import ChangeOrder
    from app.project_controls.services import change_order_revision

    db.session.expire_all()
    return {"seen_revision": change_order_revision(db.session.get(ChangeOrder, int(change_order_id)))}


def with_co_state(url, data):
    """A post as a page served a moment ago would make it: a change-order form carries the order's revision, and the invoice-a-change-order
    form carries what that page showed for the chosen order. Anything the caller already sent (a deliberately old page) is kept."""
    import re

    from app import db
    from app.models import ChangeOrder

    data = dict(data)
    m = re.search(r"/change-orders/(\d+)/(status|edit|items/new|items/\d+/(?:edit|delete))$", url)
    if m and "seen_revision" not in data:
        data.update(co_rev(m.group(1)))
    if url.endswith("/invoices/new") and data.get("change_order_id"):
        from app.services.accounting import change_order_invoice_basis

        key = f"seen_co_{data['change_order_id']}"
        if key not in data:
            db.session.expire_all()
            data[key] = change_order_invoice_basis(db.session.get(ChangeOrder, int(data["change_order_id"])))
    return data


def punch_rev(item_id):
    """The revision a page served right now would carry for one punch-list item."""
    from app import db
    from app.models.punch_list import ProjectPunchListItem
    from app.services.project_punch_list import punch_revision

    db.session.expire_all()
    return {"seen_revision": punch_revision(db.session.get(ProjectPunchListItem, int(item_id)))}


def close_state(project_id):
    """The basis a close page served right now would carry."""
    from app import db
    from app.models import Project
    from app.services.project_operating_lifecycle import close_basis

    db.session.expire_all()
    from app.services.project_operating_lifecycle import lifecycle_cycle

    return {"close_basis": close_basis(db.session.get(Project, int(project_id))), "seen_cycle": lifecycle_cycle(int(project_id))}


def lifecycle_state(project_id):
    """What a close or reopen page served right now carries: the newest close or reopen of the job."""
    from app import db
    from app.services.project_operating_lifecycle import lifecycle_cycle

    db.session.expire_all()
    return {"seen_cycle": lifecycle_cycle(int(project_id))}


def time_rev(entry_id):
    """What the page shows for one Time entry (the version a reviewer or the worker is looking at)."""
    from app import db
    from app.models.time_entry import LabourTimeEntry
    from app.services.time_entry import time_revision

    db.session.expire_all()
    return {"seen_revision": time_revision(db.session.get(LabourTimeEntry, int(entry_id)))}


def ledger_rev(user_id, org=None):
    """What the banked-hours page shows for one person (the newest ledger row)."""
    from app import db
    from app.services import banked_hours
    from app.services.organizations import DEFAULT_ORGANIZATION_ID

    db.session.expire_all()
    return {"seen_ledger": banked_hours.ledger_version(org or DEFAULT_ORGANIZATION_ID, int(user_id))}


def appt_rev(appointment_id):
    """The version of an appointment its page would carry (what a person opened)."""
    from app import db
    from app.models.appointment import CompanyAppointment
    from app.services.appointments import appointment_revision

    return {"seen_revision": appointment_revision(db.session.get(CompanyAppointment, appointment_id))}
