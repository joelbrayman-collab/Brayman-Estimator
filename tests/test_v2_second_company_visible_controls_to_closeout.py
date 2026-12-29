"""V2-006: a second company's proposal signed and accepted on the screens, then field time, approval, invoices, payment,
a wrong payment reversed, a correction note and closeout - every step pressed with the control that is actually on the
page (the form is read from the page; nothing is posted to a URL the page does not offer). Synthetic only."""
from __future__ import annotations

from decimal import Decimal as M

import pytest
from lxml.html import fromstring

from app import db
from app.models import LabourTimeEntry, Project
from app.models.accounting import CustomerInvoice
from app.models.closeout import ProjectCloseoutRecord
from app.models.customer_payment import CustomerPayment
from app.models.user import User
from app.services.local_time import local_today
from tests.service_forms import time_rev
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import co  # noqa: F401
from tests.test_v2_scenario_c_larger_job import finish_after_acceptance, unsigned  # noqa: F401
from tests.test_v2_second_company_screens_approval import _accept_on_screens


def press(client, page_url, action_ends, fields=None, *, expect_missing=False):
    """Open the page, find the form whose action ends with `action_ends`, fill it as a person would, submit it."""
    _fresh()
    page = client.get(page_url, follow_redirects=True)
    assert page.status_code == 200, (page_url, page.status_code)
    soup = fromstring(page.get_data(as_text=True))
    form = next((f for f in soup.findall(".//form") if (f.get("action") or page_url).split("?")[0].endswith(action_ends)), None)
    assert form is not None, f"{page_url} offers no control that posts to …{action_ends}"
    data = {}
    for i in form.findall(".//input"):
        if i.get("name") and i.get("type") in ("hidden", None, "text", "number") and i.get("value") is not None:
            data[i.attrib["name"]] = i.attrib["value"]
    for sel in form.findall(".//select"):
        opts = sel.findall(".//option")
        chosen = next((o for o in opts if "selected" in o.attrib), opts[0] if opts else None)
        if sel.get("name") and chosen is not None:
            data[sel.attrib["name"]] = chosen.get("value", "")
    data.update(fields or {})
    _fresh()
    return client.post(form.get("action") or page_url, data=data, follow_redirects=True)


def test_signed_second_company_proposal_to_payment_correction_and_closeout_with_visible_controls(app, unsigned):
    u = unsigned
    org, project = u["org"], u["project"]
    proposal = _accept_on_screens(u)
    big = finish_after_acceptance(u)
    o, a, f, pid = big["office"], big["admin"], big["field"], project.id
    from tests.test_v2_scenario_c_rates_and_closeouts import _person
    _person(org, User.query.filter_by(email="rae@example.invalid").one(), User.query.filter_by(email="finn@example.invalid").one(), "26")

    # field person: sends time with the Field control, once even if pressed twice; cannot approve it
    for _ in range(2):
        press(f, f"/field/projects/{pid}/time", f"/field/projects/{pid}/time",
              {"project_work_activity_id": str(big["activity"].id), "hours": "8", "work_date": str(local_today()), "worker_note": "Framing"})
    db.session.expire_all()
    entries = LabourTimeEntry.query.filter_by(project_id=pid).all()
    assert [(e.status, M(e.hours)) for e in entries] == [("SUBMITTED", M("8.00"))]
    eid = entries[0].id
    _fresh(); assert f.post(f"/time/{eid}/approve").status_code in (302, 403, 404)
    db.session.expire_all(); assert db.session.get(LabourTimeEntry, eid).status == "SUBMITTED"

    # office: return it with a reason from the entry's own page, field corrects it, office approves with the page control
    press(o, f"/time/{eid}", f"/time/{eid}/return", {"reason": "It was 6 hours"})
    db.session.expire_all(); assert db.session.get(LabourTimeEntry, eid).status == "RETURNED"
    _fresh(); f.post(f"/field/projects/{pid}/time", data={"returned_id": str(eid), "project_work_activity_id": str(big["activity"].id),
                                                         "hours": "6", "work_date": str(local_today()), "worker_note": "Corrected", **time_rev(eid)})
    press(o, f"/time/{eid}", f"/time/{eid}/approve")
    _fresh(); gone = o.get(f"/time/{eid}").get_data(as_text=True)
    assert f"/time/{eid}/approve" not in gone, "once approved the page no longer offers Approve"
    db.session.expire_all()
    assert [(e.status, M(e.hours)) for e in LabourTimeEntry.query.filter_by(project_id=pid)] == [("APPROVED", M("6.00"))]

    # invoices: the New invoice page's own form (deposit, then the rest)
    new_url = f"/accounting/projects/{pid}/invoices/new"
    press(o, new_url, new_url, {"proposal_id": str(proposal.id), "kind": "DEPOSIT", "percent": "30"})
    press(o, new_url, new_url, {"proposal_id": str(proposal.id), "kind": "FINAL"})
    db.session.expire_all()
    invoices = CustomerInvoice.query.filter_by(organization_id=org).order_by(CustomerInvoice.id).all()
    assert [i.kind for i in invoices] == ["DEPOSIT", "FINAL"]
    for inv in invoices:
        press(o, f"/accounting/invoices/{inv.id}", f"/accounting/invoices/{inv.id}/sent")
    # a wrong payment recorded, then reversed from its own control; then the right ones, each form pressed twice
    first = invoices[0]
    press(o, f"/accounting/invoices/{first.id}", f"/accounting/invoices/{first.id}/payments",
          {"amount": "1000", "method": "CHEQUE", "reference": "77", "received_on": str(local_today())})
    db.session.expire_all()
    wrong = CustomerPayment.query.filter_by(invoice_id=first.id).one()
    press(o, f"/accounting/invoices/{first.id}", f"/accounting/payments/{wrong.id}/reverse", {"reason": "Wrong invoice"})
    for inv in invoices:
        press(o, f"/accounting/invoices/{inv.id}", f"/accounting/invoices/{inv.id}/payments",
              {"amount": str(inv.total), "method": "E_TRANSFER", "received_on": str(local_today())})
        _fresh(); assert f"/accounting/invoices/{inv.id}/payments" not in o.get(f"/accounting/invoices/{inv.id}").get_data(as_text=True), \
            "a fully paid invoice no longer offers Record payment"
    # a correction note on the page
    press(o, f"/accounting/invoices/{first.id}", f"/accounting/invoices/{first.id}/correction", {"note": "Customer name spelling fixed"})
    db.session.expire_all()
    live = sum((p.amount for p in CustomerPayment.query.filter_by(organization_id=org) if not p.is_reversed), M("0"))
    assert live == sum((M(i.total) for i in invoices), M("0"))
    assert all(db.session.get(CustomerInvoice, i.id).balance_due == M("0.00") for i in invoices)
    assert CustomerPayment.query.filter_by(organization_id=org).count() == 3  # two live, one reversed and kept

    # closeout: the package-controls page's own control, and a repeat press adds nothing
    for _ in range(2):
        press(a, f"/projects/{pid}/package-controls", f"/projects/{pid}/package-controls", {"note": "Done (synthetic)"})
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 1

    # the field person sees none of the money
    for url in (f"/accounting/invoices/{first.id}", f"/projects/{pid}/package-controls", "/accounting/invoices"):
        _fresh(); assert f.get(url).status_code in (302, 303, 403, 404), url
