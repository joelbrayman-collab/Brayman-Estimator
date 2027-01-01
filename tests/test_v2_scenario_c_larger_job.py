"""V2 Scenario C (automated, synthetic): a newly provisioned company runs a larger job with guided work packages: estimate
signed off and accepted, a change order on one package, mobile time posted by a field person (with a double tap and a
returned correction), invoices paid on the real screens, an exact margin tie-out, and a successful closeout. Wrong roles,
retries and another company are refused. Nothing is sent; all data is synthetic."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal as M

import pytest

from app import db
from app.models import Client, LabourTimeEntry, Project
from app.models.accounting import CustomerInvoice
from app.models.closeout import ProjectCloseoutRecord
from app.models.customer_payment import CustomerPayment
from app.models.user import User
from app.services import estimate_labour_hours as labour
from app.services import guided_estimating as G
from app.services import package_controls as PC
from app.services import selected_work as SW
from app.services import work_packages as WP
from app.services.estimate_builder import add_manual_line
from app.services.local_time import local_today
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.service_forms import time_rev
from tests.proposal_issue_support import approve_for_issue
from tests.test_change_order_review_workflow import app  # noqa: F401
from tests.test_v2_005_second_company_roles import _fresh
from tests.test_v2_scenario_c_company_construction import _post, co  # noqa: F401

pytestmark = pytest.mark.no_office_auth
ADMIN = "Rae Admin"


@pytest.fixture
def unsigned(app, co):
    return build_unsigned(co)


def build_unsigned(co):
    """Two guided packages (framing 40 h, finishing 20 h) with a template, ready to be signed off."""
    org = co["org"]
    customer = Client(name="Mill (synthetic)", organization_id=org)
    db.session.add(customer)
    db.session.commit()
    project = Project(name="Mill Annex (synthetic)", client_id=customer.id, organization_id=org, status="Estimating")
    db.session.add(project)
    db.session.commit()
    guided = SW.ensure_scope(org, project.id, actor=ADMIN)
    for name in ("Framing", "Finishing"):
        SW.add_work(guided, custom_name=name, actor=ADMIN)
    packages = {p.display_name: p for p in WP.packages(guided)}
    version = G.editable_version(guided)
    for name, cost, hours in (("Framing", 5000, 40), ("Finishing", 2000, 20)):
        section = G.section_for(packages[name], version, create=True)
        add_manual_line(section, line_type="Custom", description=f"{name} materials", quantity=1, unit="ls", unit_cost=M(cost))
        line = add_manual_line(section, line_type="Custom", description=f"Labour {name}", quantity=M(hours), unit=labour.LABOUR_UNIT,
                               unit_cost=M("75.00"), code=f"{labour.LABOUR_CODE_PREFIX}{packages[name].id}-1")
        line.crew_size = 2
    db.session.commit()
    approve_for_issue(version, actor=ADMIN)
    db.session.commit()
    for package in packages.values():
        G.complete_stage(guided, package, actor=ADMIN)
    from app.services.proposals import create_proposal_template
    create_proposal_template(organization_id=org, name="Template (synthetic)", is_active=True, is_default=True,
                             default_intro_text="Intro", default_payment_terms="As stated")
    return {**co, "project": project, "version": version, "packages": packages, "customer": customer, "guided": guided}


@pytest.fixture
def big(app, co):
    """The same job, signed off and accepted directly in the service layer, with the work structure seeded."""
    u = build_unsigned(co)
    return finish_after_acceptance(u, sign_off_and_accept=True)


def finish_after_acceptance(u, *, sign_off_and_accept=False):
    """Seed the work structure, schedule Finn on Framing and return the full job dict. With sign_off_and_accept the
    service layer signs and accepts; otherwise the caller has already done both on the real screens."""
    org, project, version, packages, customer = u["org"], u["project"], u["version"], u["packages"], u["customer"]
    if sign_off_and_accept:
        from app.services.proposal_acceptance import sign_off_estimate

        signer = User.query.filter_by(email="rae@example.invalid").one()  # a real person, so the filed summary has an author id
        proposal = sign_off_estimate(version, user=signer)
        proposal.status = "Accepted"
        db.session.commit()
    else:
        proposal = u["proposal"]
    from app.services.work_structure import seed_project_work_structure
    seed_project_work_structure(project_id=project.id, estimate_version_id=version.id, seeded_by=ADMIN, organization_id=org)
    from app.models import ProjectWorkActivity, ProjectWorkElement
    elements = {e.display_name: e for e in ProjectWorkElement.query.filter_by(project_id=project.id)}
    activity = ProjectWorkActivity.query.filter_by(project_work_element_id=elements["Framing"].id).first()
    from app.services.schedule import assign_user, create_schedule_item
    item = create_schedule_item(project_id=project.id, project_work_element_id=elements["Framing"].id,
                                scheduled_start=local_today(), scheduled_end=local_today() + timedelta(days=4), organization_id=org)
    finn = User.query.filter_by(email="finn@example.invalid").one()
    assign_user(item.id, worker_user_id=finn.id, organization_id=org)
    return {**u, "project": project, "proposal": proposal, "version": version, "packages": packages, "elements": elements,
            "activity": activity, "customer": customer}


def _hours(big, status=None):
    q = LabourTimeEntry.query.filter_by(project_id=big["project"].id)
    return [(e.status, M(e.hours)) for e in (q.filter_by(status=status) if status else q).order_by(LabourTimeEntry.id)]


def _send_time(big, hours, **extra):
    pid = big["project"].id
    return _post(big["field"], f"/field/projects/{pid}/time", project_work_activity_id=big["activity"].id, hours=hours,
                 work_date=str(local_today()), worker_note="Framing", **extra)


def test_larger_job_through_guided_packages_time_change_invoices_margin_and_closeout(app, big):
    o, a, f = big["office"], big["admin"], big["field"]
    pid, prop = big["project"].id, big["proposal"]
    from tests.test_v2_scenario_c_rates_and_closeouts import _person
    rate = _person(big["org"], User.query.filter_by(email="rae@example.invalid").one(),
                   User.query.filter_by(email="finn@example.invalid").one(), "26")  # the worker's own dated cost profile
    assert rate == {2026: M("31.25"), 2027: M("31.20")}[local_today().year]
    # mobile time: a double tap on a slow phone is one entry, not two
    assert _send_time(big, "8").status_code == 302
    assert _send_time(big, "8").status_code == 302
    db.session.expire_all()
    assert _hours(big) == [("SUBMITTED", M("8.00"))], "the same time sent twice must be one entry"
    entry = LabourTimeEntry.query.filter_by(project_id=pid).one()
    # the field person cannot approve their own time; the office returns it with a reason and the field person corrects it
    assert _post(f, f"/time/{entry.id}/approve", **time_rev(entry.id)).status_code in (302, 403, 404)
    db.session.expire_all()
    assert db.session.get(LabourTimeEntry, entry.id).status == "SUBMITTED"
    assert _post(o, f"/time/{entry.id}/return", reason="", **time_rev(entry.id)).status_code == 302  # a reason is required
    db.session.expire_all()
    assert db.session.get(LabourTimeEntry, entry.id).status == "SUBMITTED"
    assert _post(o, f"/time/{entry.id}/return", reason="It was 6 hours", **time_rev(entry.id)).status_code == 302
    db.session.expire_all()
    assert db.session.get(LabourTimeEntry, entry.id).status == "RETURNED"
    assert _post(f, f"/field/projects/{pid}/time", returned_id=entry.id, project_work_activity_id=big["activity"].id, hours="6",
                 work_date=str(local_today()), worker_note="Corrected", **time_rev(entry.id)).status_code == 302
    assert _post(o, f"/time/{entry.id}/approve", **time_rev(entry.id)).status_code == 302
    assert _post(o, f"/time/{entry.id}/approve", **time_rev(entry.id)).status_code == 302  # approving twice changes nothing
    db.session.expire_all()
    assert _hours(big) == [("APPROVED", M("6.00"))]
    # a change order on the Finishing package (approved), then margin by package ties to the cent
    from app.project_controls.services import add_change_order_item, create_change_order, update_change_order_status
    chg = create_change_order(project=big["project"], title="Extra trim (synthetic)", markup_percent=0, tax_percent=13,
                              organization_id=big["org"])
    add_change_order_item(chg, description="Trim", quantity=1, unit="ls", unit_price="1200.00", organization_id=big["org"],
                          guided_stage_id=big["elements"]["Finishing"].guided_stage_id)
    update_change_order_status(chg, "Approved", organization_id=big["org"])
    project = db.session.get(Project, pid)
    report = PC.package_cost_report(project)
    rows = {r["package"].display_name: r for r in report["rows"]}
    framing, finishing = rows["Framing"], rows["Finishing"]
    assert framing["estimate_hours"] == M("40.00") and framing["actual_hours"] == M("6.00") and framing["actual_labour"] == 6 * rate
    assert finishing["change"] == M("1200.00") and framing["change"] == M("0.00")
    for r in report["rows"]:
        assert r["margin"] == r["revenue"] - r["forecast"] and r["revenue"] == r["estimate_sell"] + r["change"]
    t = report["totals"]
    assert t["revenue"] == sum((r["revenue"] for r in report["rows"]), M("0")) and t["margin"] == t["revenue"] - t["forecast"]
    # invoices on the real screens: deposit, progress, final (what is left), change order; every dollar paid
    def make(**d):
        assert _post(o, f"/accounting/projects/{pid}/invoices/new", **d).status_code in (200, 302)
        db.session.expire_all()

    make(proposal_id=prop.id, kind="DEPOSIT", percent="30")
    make(proposal_id=prop.id, kind="PROGRESS", percent="40")
    make(proposal_id=prop.id, kind="FINAL")
    make(change_order_id=chg.id)
    invoices = CustomerInvoice.query.filter_by(organization_id=big["org"]).order_by(CustomerInvoice.id).all()
    assert [i.kind for i in invoices] == ["DEPOSIT", "PROGRESS", "FINAL", "CHANGE_ORDER"]
    contract = M(prop.total) - M(prop.tax_amount)
    assert sum((M(i.subtotal) for i in invoices[:3]), M("0")) == contract
    billed_total = sum((M(i.total) for i in invoices), M("0"))
    assert billed_total == M(prop.total) + M(chg.total)
    for inv in invoices:
        assert _post(o, f"/accounting/invoices/{inv.id}/sent").status_code == 302
    wrong = invoices[0]
    assert _post(o, f"/accounting/invoices/{wrong.id}/payments", amount="1000", method="CHEQUE", reference="77", received_on=str(local_today())).status_code == 302
    db.session.expire_all()
    pay = CustomerPayment.query.filter_by(invoice_id=wrong.id).one()
    assert _post(o, f"/accounting/payments/{pay.id}/reverse", reason="Wrong invoice").status_code == 302
    for inv in invoices:  # each is paid in full, once
        d = dict(amount=str(inv.total), method="E_TRANSFER", received_on=str(local_today()))
        assert _post(o, f"/accounting/invoices/{inv.id}/payments", **d).status_code == 302
        assert _post(o, f"/accounting/invoices/{inv.id}/payments", **d).status_code == 302  # the same form sent again
    db.session.expire_all()
    live = sum((p.amount for p in CustomerPayment.query.filter_by(organization_id=big["org"]) if not p.is_reversed), M("0"))
    assert live == billed_total, "money received equals everything billed"
    assert all(db.session.get(CustomerInvoice, i.id).balance_due == M("0.00") for i in invoices)
    assert CustomerPayment.query.filter_by(organization_id=big["org"]).count() == 5  # four live and the one reversed, kept
    # closeout succeeds once on the screen and a repeated press adds nothing
    _fresh(); page = a.get(f"/projects/{pid}/package-controls")
    assert page.status_code == 200
    assert _post(a, f"/projects/{pid}/package-controls", note="Done (synthetic)").status_code == 302
    db.session.expire_all()
    rec = ProjectCloseoutRecord.query.filter_by(project_id=pid).all()
    assert len(rec) == 1 and rec[0].organization_id == big["org"] and rec[0].recorded_by_name
    assert _post(a, f"/projects/{pid}/package-controls", note="Done (synthetic)").status_code == 302
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 1, "a repeated press must not add a second closeout"
    assert {p["name"]: p["projects"] for p in PC.calibration_proposals(big["org"])}["Framing"] == 1
    assert PC.calibration_proposals(ORG) == []
    # wrong roles and another company: refused, nothing changes
    for who in (f,):
        _post(who, f"/projects/{pid}/package-controls", note="x")
    from tests.auth_fixtures import login_office_user
    other = app.test_client(); _fresh(); login_office_user(other); _fresh()
    assert other.get(f"/projects/{pid}/package-controls").status_code == 404
    assert _post(other, f"/time/{entry.id}/approve", **time_rev(entry.id)).status_code in (302, 404)
    db.session.expire_all()
    assert ProjectCloseoutRecord.query.filter_by(project_id=pid).count() == 1
    assert CustomerInvoice.query.filter_by(organization_id=ORG).count() == 0
    assert LabourTimeEntry.query.filter_by(organization_id=ORG).count() == 0
