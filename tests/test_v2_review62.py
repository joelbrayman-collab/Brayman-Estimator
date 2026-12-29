"""V2-006 review62: the estimate decision traced to the detailed estimate, the P&L and the approval, for a job whose profit is
partly EMBEDDED (labour at the rate, materials at the margin) and partly ADDED (a subcontract marked up). Synthetic only."""
from __future__ import annotations

from decimal import Decimal as D

import pytest

from app import db
from app.services import guided_estimating as G
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_customer_estimate_approval import _link, _mail, _sign, env  # noqa: F401
from tests.test_internal_financial_summary import _approve_form

MIXED = (  # (work, kind, description, quantity, unit cost, responsibility)
    ("work_siding", "labour", "Install siding (synthetic)", "100", None),
    ("work_soffit_fascia", "material", "Soffit panels (synthetic)", "10", "200"),
    ("Access", "equipment", "Lift and staging (synthetic)", "1", "3000"),
)


def _mixed_unsigned_job(c, users, name, markup="10"):
    from tests.test_guided_tasks import _project, _template
    from app.models.proposal import ProposalTemplate
    from app.services.estimate_costing import approve_all_costing
    from app.services.estimate_economics import set_company_pricing_rules
    from app.services.pricing_engine import apply_resolved_pricing_to_version

    if ProposalTemplate.query.filter_by(name="Synthetic standard").first() is None:
        _template()
    set_company_pricing_rules({"equipment_markup": markup}, actor=users["owner"].email, reason="Equipment markup (synthetic)", organization_id=ORG)
    d = c["owner"]
    project = _project(d, name)
    for work, *_r in MIXED:
        data = {"action": "add_work", "work": [work]} if work.startswith("work_") else {"action": "add_work", "custom_name": work}
        d.post(f"/projects/{project.id}/guided/scope", data=data)
    guided = G.get_guided(ORG, project.id)
    rows = list(guided.top_stages)
    for row, (work, kind, *_r) in zip(rows, MIXED):
        resp = "INTERNAL"
        d.post(f"/projects/{project.id}/guided/scope", data={"action": "responsibility", "row_id": str(row.id), "responsibility": resp})
    db.session.expire_all()
    guided = G.get_guided(ORG, project.id)
    for row, (_w, kind, description, quantity, unit_cost) in zip(list(guided.top_stages), MIXED):
        data = {"kind": kind, "description": description, "quantity": quantity}
        if unit_cost:
            data.update(unit="ls", unit_cost=unit_cost)
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/add_cost", data=data)
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/routing")
        d.post(f"/projects/{project.id}/guided/stages/{row.id}/complete_next")
    db.session.expire_all()
    version = G.current_version(G.get_guided(ORG, project.id))
    approve_all_costing(version, actor=users["owner"].email, user_id=users["owner"].id)
    db.session.expire_all()
    version = G.current_version(G.get_guided(ORG, project.id))
    apply_resolved_pricing_to_version(version, actor=users["owner"].email)
    db.session.commit()
    db.session.expire_all()
    return project, G.current_version(G.get_guided(ORG, project.id))


def _url(version):
    return f"/estimates/{version.estimate_id}/versions/{version.id}"


def _send(c, version, to):
    return c["owner"].post(_url(version) + "/email-for-approval", data={"reviewer_email": to})


def _mails(app, suffix):
    import glob
    import os
    return sorted(glob.glob(os.path.join(app.config["MAIL_CAPTURE_ROOT"], f"*-{suffix}.txt")))


def test_mixed_embedded_and_added_profit_ties_from_the_estimate_to_the_pl_the_approval_and_the_proposal(env):
    from app.models.estimate_approval_request import EstimateApprovalRequest
    from app.models.proposal import Proposal
    from app.services import internal_financial_summary as IFS
    from app.services.estimate_approval import approval_summary
    from app.services.estimate_economics import economics

    app, c, users = env
    project, version = _mixed_unsigned_job(c, users, "Synthetic mixed profit tie job")
    staff = users["staff"]
    app.config["OUTGOING_DOCUMENT_CC"] = "ben.synthetic@example.test, joel.synthetic@example.test"
    # the figures, worked out by hand: labour 100 h at $80 = 8,000.00 (no profit layered on); material 10 x 200 = 2,000.00 at a
    # 15% margin = 2,352.94 (profit EMBEDDED in the price: 352.94); equipment 3,000.00 plus a 10% markup = 3,300.00 (profit ADDED: 300.00)
    e = economics(version)
    assert (e["direct_cost"], e["selling_price"], e["gross_profit"]) == (D("13000.00"), D("13652.94"), D("652.94"))
    assert (e["tax"], e["customer_total"]) == (D("1774.88"), D("15427.82"))
    bd = e["pricing_breakdown"]
    assert bd["sell"]["material"] - bd["cost"]["material"] == D("352.94")
    assert bd["sell"]["equipment"] - bd["cost"]["equipment"] == D("300.00")
    assert bd["sell"]["labour"] == bd["cost"]["labour"] == D("8000.00")
    # the P&L's revenue, its materials-with-margin and equipment-with-markup are those same figures; it withholds the crew
    # profit rather than showing $0 because no crew cost is recorded
    totals = IFS.totals(IFS.data_for(version))
    assert totals["revenue"] == D("13652.94") and totals["materials_with_margin"] == D("2352.94")
    assert totals["profit"] is None and totals["cost"] is None
    assert dict(totals["packages"])["Access"] == D("3300.00")
    summary = approval_summary(version)
    assert (summary["direct_cost"], summary["selling_price"], summary["customer_total"]) == ("13000.00", "13652.94", "15427.82")
    # the decision: sent, the reviewer approves, the estimate is signed off and the proposal carries those figures
    _send(c, version, staff.email)
    row = EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one()
    assert row.status == "SENT"
    _sign(c, _link(_mail(app)[0]), name=staff.display_name)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    row = EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one()
    assert row.status == "APPROVED" and version.signed_off_at is not None and version.is_locked
    proposal = Proposal.query.filter_by(estimate_version_id=version.id).one()
    assert (D(str(proposal.subtotal)), D(str(proposal.tax_amount)), D(str(proposal.total))) == (D("13652.94"), D("1774.88"), D("15427.82"))
    after = economics(version)
    assert (after["selling_price"], after["gross_profit"], after["customer_total"]) == (D("13652.94"), D("652.94"), D("15427.82"))
    assert len(_mails(app, "PROPOSAL_AWAITING_APPROVAL")) == 2  # one alert each for Ben and Joel, never more


def test_wrong_roles_are_refused_and_a_pressed_twice_send_makes_one_request_and_one_email(env):
    from app.models.estimate_approval_request import EstimateApprovalRequest

    app, c, users = env
    project, version = _mixed_unsigned_job(c, users, "Synthetic mixed profit role job")
    staff = users["staff"]
    app.config["OUTGOING_DOCUMENT_CC"] = "ben.synthetic@example.test, joel.synthetic@example.test"
    url = _url(version)
    sent_before = len(_mail(app))
    c["crew"].post(url + "/email-for-approval", data={"reviewer_email": staff.email}, status=403)  # field person
    c["public"].post(url + "/email-for-approval", data={"reviewer_email": staff.email}, status=302)  # signed out
    c["staff"].post(url + "/email-for-approval", data={"reviewer_email": users["owner"].email})  # office without economics
    assert EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).count() == 0
    assert len(_mail(app)) == sent_before
    _send(c, version, staff.email)
    _send(c, version, staff.email)  # the second press
    assert any("already out for approval" in m for m in c["owner"].flashes())
    assert EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).count() == 1
    assert len(_mail(app)) == sent_before + 1
    # an approval pressed twice is one sign-off, one proposal, one alert
    from app.models.proposal import Proposal
    link = _link(_mail(app)[0])
    _sign(c, link, name=staff.display_name)
    db.session.expire_all()
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 1
    assert len(_mails(app, "PROPOSAL_AWAITING_APPROVAL")) == 2  # one alert each for Ben and Joel, never more
    # a send of the already-approved estimate from a stale page is refused and changes nothing
    _send(c, version, staff.email)
    assert any("already approved" in m for m in c["owner"].flashes())
    assert EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).count() == 1


def test_an_estimate_changed_after_it_was_sent_is_not_signed_off_on_the_old_approval(env):
    from app.models.estimate_approval_request import EstimateApprovalRequest
    from app.models.proposal import Proposal

    app, c, users = env
    project, version = _mixed_unsigned_job(c, users, "Synthetic mixed profit stale job")
    staff = users["staff"]
    app.config["OUTGOING_DOCUMENT_CC"] = "ben.synthetic@example.test, joel.synthetic@example.test"
    _send(c, version, staff.email)
    link = _link(_mail(app)[0])
    # while it is out, the office changes the equipment (more cost) and finishes the pricing again
    guided = G.get_guided(ORG, project.id)
    row = list(guided.top_stages)[2]
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/reopen", data={"reason": "Change after send"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/add_cost", data={
        "kind": "equipment", "description": "Extra lift day (synthetic)", "quantity": "1", "unit": "ls", "unit_cost": "1000"})
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/routing")
    c["owner"].post(f"/projects/{project.id}/guided/stages/{row.id}/complete_next")
    db.session.expire_all()
    # the reviewer, holding the old link, can no longer sign: the link was closed when the price changed (review83)
    stale = c["public"].http.post(link + "/sign", data={"consent_accepted": "yes", "confirmed_signer_name": staff.display_name})
    assert stale.status_code in (403, 404, 410) and "Nothing was signed" in stale.get_data(as_text=True)
    db.session.expire_all()
    version = db.session.get(type(version), version.id)
    req = EstimateApprovalRequest.query.filter_by(estimate_version_id=version.id).one()
    assert req.status == "CANCELLED" and req.proposal_id is None
    assert version.signed_off_at is None and not version.is_locked  # nothing locked at a price nobody approved
    assert Proposal.query.filter_by(estimate_version_id=version.id).count() == 0
    assert len(_mails(app, "PROPOSAL_AWAITING_APPROVAL")) == 0
    page = c["owner"].get(_url(version), status=200)
    assert "data-estimate-changed-after-sent" in page and "data-estimate-awaiting-approval" not in page


# ---------------------------------------------------------------------------- a custom reminder time alongside the automation
from tests.test_magnificent_seven import Person, _at, _fresh  # noqa: E402
from tests.test_magnificent_seven import env as ops_env  # noqa: E402,F401
from app.services.local_time import local_today  # noqa: E402


def _settings(ben, start, latest, *, enabled="1", crew="1", owner="1"):
    day = str(local_today().weekday())
    return ben.post("/operations/reminders", data={
        "action": "settings", "reminders_enabled": enabled, "crew_reminders": crew, "owner_summary": owner,
        "reminder_time": start, "latest_time": latest, "working_days": [day]})


def test_a_custom_reminder_time_runs_beside_the_cron_and_never_sends_twice(ops_env, monkeypatch):
    from app.models.field_operations import OperationsReminder
    from app.services.reminders import send_due, window

    app, facts = ops_env
    ben = Person(app, "ben")
    # a bad custom window is refused in plain words and changes nothing
    assert "latest time must be after" in ben.flash_after("/operations/reminders", {
        "action": "settings", "reminders_enabled": "1", "crew_reminders": "1", "owner_summary": "1",
        "reminder_time": "11:30", "latest_time": "11:00", "working_days": [str(local_today().weekday())]})
    assert window(ORG)["settings"].reminder_time == "16:30"
    assert "enter a time like 16:30" in ben.flash_after("/operations/reminders", {
        "action": "settings", "reminders_enabled": "1", "reminder_time": "soon", "latest_time": "11:00",
        "working_days": [str(local_today().weekday())]})
    # the company's own custom window: 11:00 to 11:30
    _settings(ben, "11:00", "11:30")
    assert window(ORG)["settings"].reminder_time == "11:00"
    # texts: Liam chose reminder texts and the provider accepts them
    from app.services.text_messages import save_contact

    save_contact(facts["liam"], mobile_phone="613-555-0142", opt_in=True, organization_id=ORG)
    Person(app, "liam").post("/field/reminders/preference", data={"sms": "1"})
    sent = []
    app.config["TEXT_TRANSPORT"] = lambda phone, body: sent.append(body) or f"SM-{len(sent)}"
    _at(monkeypatch, 10, 55)
    early = send_due()
    assert early["not_due"] >= 1 and OperationsReminder.query.count() == 0 and not sent
    _at(monkeypatch, 11, 5)
    first = send_due()
    made = OperationsReminder.query.count()
    assert made == first["crew"] + first["owner"] and made >= 2
    texts_after_first = len(sent)
    # the cron every 15 minutes, twice at once, and the Office pressing nothing: no new row, no new text
    for hour, minute in ((11, 5), (11, 20), (11, 20), (11, 29)):
        _at(monkeypatch, hour, minute)
        again = send_due()
        assert again["crew"] == again["owner"] == again["texts"] == 0 and again["already"] >= 2
    assert OperationsReminder.query.count() == made and len(sent) == texts_after_first
    # the owner moves the custom time LATER the same day: the day's reminder was already made, so nothing is sent again
    _at(monkeypatch, 11, 40)
    _settings(ben, "15:00", "16:00")
    _at(monkeypatch, 15, 10)
    later = send_due()
    assert later["crew"] == later["owner"] == 0 and OperationsReminder.query.count() == made and len(sent) == texts_after_first
    # a company with reminders switched off sends nothing at its custom time
    _settings(ben, "15:00", "16:00", enabled="0")
    OperationsReminder.query.delete()
    db.session.commit()
    off = send_due()
    assert off["not_due"] >= 1 and OperationsReminder.query.count() == 0 and len(sent) == texts_after_first


from tests.test_co_signing_followup import _age, sent_co  # noqa: E402,F401
from tests.test_change_order_review_workflow import app, client  # noqa: E402,F401


def test_a_custom_follow_up_interval_and_the_automatic_retry_never_send_the_same_customer_twice(app, sent_co):
    """The customer reminder for an unsigned change order has a custom interval (CO_SIGNING_REMINDER_DAYS, off until set) and
    an automatic retry when the last email was not delivered. Both can be due at the same moment, and the sweeper (the end
    of day reminders too) runs often: the customer still gets one email per sweep window, never two, and never after signing."""
    import glob
    import os

    from app.models.signing import EVENT_RESENT
    from app.services import co_signing_followup as COF
    from app.services.reminders import send_due

    co, req = sent_co
    root = app.config["MAIL_CAPTURE_ROOT"]

    def customer_mails():
        return [f for f in glob.glob(os.path.join(root, "*.txt")) if "bart@example.com" in open(f, encoding="utf-8").read()]

    def resent():
        db.session.expire_all()
        return len([e for e in req.events if e.event_type == EVENT_RESENT])

    _age(req, 5)
    assert COF.send_due_reminders()["off"] is True and resent() == 0  # off until a custom interval is chosen
    app.config["CO_SIGNING_REMINDER_DAYS"] = 2
    base = len(customer_mails())
    # three sweeps at once, each with the end-of-day reminders beside it: ONE reminder
    for _ in range(3):
        send_due()
        COF.send_due_reminders()
    assert resent() == 1 and len(customer_mails()) == base + 1
    # the owner changes the custom interval to 1 day: not due again straight away
    app.config["CO_SIGNING_REMINDER_DAYS"] = 1
    COF.send_due_reminders()
    assert resent() == 1 and len(customer_mails()) == base + 1
    # a later day, with the last email undelivered AND the interval due: still one send per sweep, not two
    _age(req, 3)
    first = COF.send_due_reminders()
    second = COF.send_due_reminders()
    assert first["sent"] + first["failed"] == 1 and second["sent"] == second["failed"] == 0
    assert resent() == 2
