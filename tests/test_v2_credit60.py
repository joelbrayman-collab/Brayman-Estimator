"""V2-006 C/F and D/E on the synthetic seed: a credit approved after billing or payment, or with two accepted proposals, never bills a
customer too much or closes the job silently, and can be put right (reverse, void, remake) with safe retries; a second company
sees none of it and changes none of it."""
import sys
from decimal import Decimal as D
from pathlib import Path

from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_v2_credit58 import _approve, _line, _order  # noqa: E402
from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402
from tests.test_v2_net59 import _bill, _text  # noqa: E402


def _pay_in_full(o, inv):
    page = lxml_html.fromstring(_go(o, "get", f"/accounting/invoices/{inv.id}").data)
    hidden = {i.get("name"): i.get("value") for i in page.xpath("//form[@data-record-payment]//input[@type='hidden']") if i.get("name") != "csrf_token"}
    _go(o, "post", f"/accounting/invoices/{inv.id}/payments", follow_redirects=True,
        data={**hidden, "amount": f"{inv.total:.2f}", "method": "E_TRANSFER", "reference": f"c60-{inv.id}"})


def test_a_credit_approved_after_billing_and_payment_cannot_close_the_job_silently_and_can_be_put_right(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.customer_payment import CustomerPayment
    from app.models.project import Project

    out = seed.build(str(tmp_path / "c60a.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        _bill(o, pid, out)  # the whole contract, before any credit exists
        inv = CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").one()
        assert (inv.subtotal, inv.total) == (D("11764.71"), D("13294.12"))
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv)
        db.session.expire_all()
        assert db.session.get(CustomerInvoice, inv.id).status == "PAID"
        # nothing is wrong yet: the job closes without a word
        # then the customer is promised 500.00 off, approved after everything was billed and paid
        credit = _order(o, pid, "Late credit")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        form = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
        warn = form.xpath("//*[@data-over-billed]")
        assert warn and warn[0].get("data-over-billed") == "500.00" and "more than its contract" in warn[0].text_content()
        # nothing more can be billed, and the job does not close without being told
        assert "($0.00 before HST)" in _text(_bill(o, pid, out, kind="PROGRESS", amount="1.00"))
        close_page = lxml_html.fromstring(_go(o, "get", f"/projects/{pid}/close").data)
        assert close_page.xpath("//*[@data-over-billed='500.00']") and close_page.xpath("//input[@name='confirm_over_billed']")
        refused = _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)})
        db.session.expire_all()
        assert refused.status_code == 400 and db.session.get(Project, pid).operating_state == "ACTIVE"
        assert "invoiced $500.00 (before HST) more than its contract" in lxml_html.fromstring(refused.data).text_content()
        # a deliberate, ticked close is allowed, is the same on reopen, and changes no money
        _go(o, "post", f"/projects/{pid}/close", data={"confirm_over_billed": "1", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED"
        _go(o, "post", f"/projects/{pid}/reopen", data=__import__("tests.service_forms", fromlist=["x"]).lifecycle_state(pid), follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "ACTIVE" and db.session.get(CustomerInvoice, inv.id).total == D("13294.12")
        # recovery: the paid invoice cannot be voided until the payment is reversed (said plainly), then void and remake
        assert "Reverse the payment first" in _text(_go(o, "post", f"/accounting/invoices/{inv.id}/void", data={"reason": "Credit approved late"}, follow_redirects=True))
        pay = CustomerPayment.query.filter_by(invoice_id=inv.id).one()
        _go(o, "post", f"/accounting/payments/{pay.id}/reverse", data={"reason": "Credit approved after payment"}, follow_redirects=True)
        _go(o, "post", f"/accounting/payments/{pay.id}/reverse", data={"reason": "Credit approved after payment"}, follow_redirects=True)  # a retry
        _go(o, "post", f"/accounting/invoices/{inv.id}/void", data={"reason": "Credit approved late"}, follow_redirects=True)
        _go(o, "post", f"/accounting/invoices/{inv.id}/void", data={"reason": "Credit approved late"}, follow_redirects=True)  # a retry
        db.session.expire_all()
        assert db.session.get(CustomerInvoice, inv.id).status == "VOID"
        assert CustomerPayment.query.filter_by(invoice_id=inv.id).count() == 1
        form = lxml_html.fromstring(_go(o, "get", f"/accounting/projects/{pid}/invoices/new").data)
        assert not form.xpath("//*[@data-over-billed]")
        _bill(o, pid, out)
        _bill(o, pid, out)  # a repeated press
        live = CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.status != "VOID").all()
        assert len(live) == 1 and (live[0].subtotal, live[0].tax_amount, live[0].total) == (D("11264.71"), D("1464.41"), D("12729.12"))
        _go(o, "post", f"/accounting/invoices/{live[0].id}/sent", follow_redirects=True)
        _pay_in_full(o, live[0])
        _go(o, "post", f"/projects/{pid}/close", data={**__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(Project, pid).operating_state == "CLOSED" and db.session.get(CustomerInvoice, live[0].id).status == "PAID"
    finally:
        db.session.remove()
        ctx.pop()


def test_with_two_accepted_proposals_a_credit_is_never_silently_ignored_and_the_job_cannot_be_overbilled(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.services import accounting as acct, create_estimate
    from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
    from app.services.proposals import create_proposal, create_proposal_template, update_proposal_status
    from tests.proposal_issue_support import make_issuable
    from datetime import date

    out = seed.build(str(tmp_path / "c60b.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        from app.models.project import Project

        pid = out["gc_project_id"]
        org = db.session.get(Project, pid).organization_id
        estimate = create_estimate(project_id=pid, estimate_number="EST-SYN-0002", title="Deck", organization_id=org)
        version = estimate.current_version
        add_manual_line(create_section(version, name="Deck"), line_type="Custom", description="Deck", quantity=1, unit="ls", unit_cost=4000, markup_percent=0)
        update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=13)
        make_issuable(version)
        from app.models.proposal import ProposalTemplate

        template = ProposalTemplate.query.filter_by(organization_id=org).first()
        second = create_proposal(estimate=estimate, version=version, template=template, title="Deck proposal", status="Draft",
                                 valid_until=date(2099, 12, 31), organization_id=org)
        update_proposal_status(second, "Accepted")
        proposals = acct.accepted_proposals(org, pid)
        assert len(proposals) == 2
        contracts = {p.id: acct._proposal_subtotal_and_tax(p)[0] for p in proposals}
        first_id, second_id = out["gc_proposal_id"], second.id
        o, _ = _signed_in(app, *seed.OFFICE)
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)

        def make(proposal_id, **kw):
            return _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
                "proposal_id": str(proposal_id), "kind": "FINAL", "percent": "", "amount": "", "change_order_id": "", "description": "", **kw})

        # a final with no amount would bill a proposal in full and ignore the credit: it is refused, nothing made, and says why
        refused = _text(make(first_id))
        assert "approved credit of $500.00 before HST and more than one accepted proposal" in refused and "Nothing was made." in refused
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 0
        # an amount that fits each proposal is allowed, and the first one is billed in full
        make(first_id, amount=f"{contracts[first_id]:.2f}")
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 1
        # the second cannot be billed in full any more: together the two may not pass the contracts less the credit
        total_room = contracts[first_id] + contracts[second_id] - D("500.00")
        left = total_room - contracts[first_id]
        too_much = _text(make(second_id, amount=f"{contracts[second_id]:.2f}"))
        assert f"after its approved credit (${left:,.2f} before HST)" in too_much
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 1
        # what is left after the credit goes through, and the job is then exactly at its limit (not over it)
        make(second_id, amount=f"{left:.2f}")
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 2
        assert acct.billed_over_contract(org, pid) == D("0")
        assert "after its approved credit ($0.00 before HST)" in _text(make(second_id, amount="0.01"))
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 2
    finally:
        db.session.remove()
        ctx.pop()


def test_a_second_company_cannot_see_use_or_be_counted_in_the_first_companys_credits_billing_or_closeout(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.customer_payment import CustomerPayment
    from app.models.project import Project
    from app.models.user import User, UserMembership
    from app.project_controls.models import ChangeOrder
    from app.services import accounting as acct
    from app.services import company_provisioning as cp
    from app.services import trade_profiles
    from app.services.instance_authority import set_instance_owner
    from app.services.password_reset import complete_password_reset, issue_link_without_email

    out = seed.build(str(tmp_path / "c60c.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        org1 = db.session.get(Project, pid).organization_id
        o, _ = _signed_in(app, *seed.OFFICE)
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        _bill(o, pid, out)
        inv = CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").one()
        _go(o, "post", f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv)
        pay = CustomerPayment.query.filter_by(invoice_id=inv.id).one()
        snapshot = lambda: (sorted((i.id, i.status, i.total, i.amount_paid) for i in CustomerInvoice.query.all()),
                            sorted((p.id, p.is_reversed, p.amount) for p in CustomerPayment.query.all()),
                            sorted((c.id, c.status, c.total) for c in ChangeOrder.query.all()),
                            db.session.get(Project, pid).operating_state)
        before = snapshot()
        # a second company, with its own administrator who can sign in
        owner = User.query.filter_by(email=seed.OFFICE[0]).one()
        set_instance_owner(org1, UserMembership.query.filter_by(user_id=owner.id, organization_id=org1).one().id, owner)
        trade_profiles.seed_starter_profiles()
        from app.models.trade_profile import TradeProfile

        made = cp.provision_company(owner, legal_name="Other Builders Ltd (synthetic)", display_name="Other Builders", admin_name="Olga Admin",
                                    admin_email="olga@example.invalid", trade_key=TradeProfile.query.order_by(TradeProfile.key).first().key)
        db.session.commit()
        org2 = made["organization"].id
        assert org2 != org1
        # the sums the first company relies on see nothing of its project from the second company
        assert acct.approved_credits(org2, pid) == (D("0"), D("0"), []) and acct.billed_over_contract(org2, pid) == D("0")
        assert acct.accepted_proposals(org2, pid) == [] and acct.approved_change_orders(org2, pid) == []
        link, _ = issue_link_without_email(made["admin"])
        complete_password_reset(link.split("#", 1)[1], "A-long-synthetic-pass-2026!", confirm_password="A-long-synthetic-pass-2026!")
        x, _ = _signed_in(app, "olga@example.invalid", "A-long-synthetic-pass-2026!")
        # every page and press of the first company's job, credit, invoice, payment and closeout is closed to the second company
        attempts = [("get", f"/accounting/projects/{pid}/invoices/new", None),
                    ("post", f"/accounting/projects/{pid}/invoices/new", {"proposal_id": str(out["gc_proposal_id"]), "kind": "FINAL"}),
                    ("get", f"/accounting/invoices/{inv.id}", None),
                    ("post", f"/accounting/invoices/{inv.id}/payments", {"amount": "1.00", "method": "CASH"}),
                    ("post", f"/accounting/payments/{pay.id}/reverse", {"reason": "other company"}),
                    ("post", f"/accounting/invoices/{inv.id}/void", {"reason": "other company"}),
                    ("get", f"/project-controls/change-orders/{credit.id}", None),
                    ("post", f"/project-controls/change-orders/{credit.id}/status", {"status": "Cancelled"}),
                    ("post", f"/project-controls/change-orders/{credit.id}/items/new", {"description": "x", "quantity": "1", "unit": "ea", "unit_price": "1", "entry_type": "charge"}),
                    ("get", f"/projects/{pid}/close", None),
                    ("post", f"/projects/{pid}/close", {"confirm_over_billed": "1", "confirm_open_punch": "1", **__import__("tests.service_forms", fromlist=["x"]).close_state(pid)}),
                    ("post", f"/projects/{pid}/reopen", {})]
        for method, url, data in attempts:
            r = _go(x, method, url, **({"data": data} if data is not None else {}))
            assert r.status_code in (302, 403, 404), (method, url, r.status_code)
            if r.status_code == 302:  # a redirect must not lead into the first company's records
                assert str(pid) not in r.headers.get("Location", "") or "/login" in r.headers.get("Location", "") or "/projects" in r.headers.get("Location", "")
        db.session.expire_all()
        assert snapshot() == before
        assert db.session.get(Project, pid).organization_id == org1
        # the first company's own pages never name the second
        text = _text(_go(o, "get", f"/accounting/projects/{pid}/invoices/new"))
        assert "Other Builders" not in text and "Olga" not in text
    finally:
        db.session.remove()
        ctx.pop()
