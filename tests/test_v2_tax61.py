"""V2-006 C/F on the synthetic seed: credits with proposals at different HST rates and with one proposal fully paid, rounding to the cent,
reversal and reissue; an invoice never shows negative HST or a negative total, and the job's invoices add up to what the customer agreed."""
import sys
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from lxml import html as lxml_html

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from tests.test_v2_credit58 import _approve, _line, _order  # noqa: E402
from tests.test_v2_credit60 import _pay_in_full  # noqa: E402
from tests.test_v2_fieldseed53 import _go, _signed_in  # noqa: E402
from tests.test_v2_net59 import _bill, _text  # noqa: E402


def _second_proposal(org, pid, number, unit_cost, tax_percent):
    from app import db
    from app.models.proposal import ProposalTemplate
    from app.services import create_estimate
    from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
    from app.services.proposals import create_proposal, update_proposal_status
    from tests.proposal_issue_support import make_issuable

    estimate = create_estimate(project_id=pid, estimate_number=number, title="Second", organization_id=org)
    version = estimate.current_version
    add_manual_line(create_section(version, name="Second"), line_type="Custom", description="Second job", quantity=1, unit="ls",
                    unit_cost=unit_cost, markup_percent=0)
    update_version_pricing(version, overhead_percent=10, profit_percent=10, tax_percent=tax_percent)
    make_issuable(version)
    template = ProposalTemplate.query.filter_by(organization_id=org).first()
    proposal = create_proposal(estimate=estimate, version=version, template=template, title=f"{number} proposal", status="Draft",
                               valid_until=date(2099, 12, 31), organization_id=org)
    update_proposal_status(proposal, "Accepted")
    # the proposal's own HST rate, set directly for this synthetic case (the company default stamps 13 %)
    pre_tax = (D(str(proposal.total)) - D(str(proposal.tax_amount)))
    proposal.tax_percent = D(str(tax_percent))
    proposal.tax_amount = (pre_tax * proposal.tax_percent / 100).quantize(D("0.01"))
    proposal.total = pre_tax + proposal.tax_amount
    db.session.commit()
    return proposal


def test_two_proposals_at_different_rates_one_fully_paid_credit_rounding_reversal_and_reissue(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.project import Project
    from app.services import accounting as acct

    out = seed.build(str(tmp_path / "t61a.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        org = db.session.get(Project, pid).organization_id
        second = _second_proposal(org, pid, "EST-SYN-0003", 8234.57, 5)
        c1, r1 = acct._proposal_subtotal_and_tax(next(p for p in acct.accepted_proposals(org, pid) if p.id == out["gc_proposal_id"]))
        c2, r2 = acct._proposal_subtotal_and_tax(second)
        assert (r1, r2) == (D("13"), D("5")) and c2 != c2.quantize(D("1"))
        t1 = D(str(next(p for p in acct.accepted_proposals(org, pid) if p.id == out["gc_proposal_id"]).tax_amount))
        t2 = D(str(second.tax_amount))
        o, _ = _signed_in(app, *seed.OFFICE)

        def make(proposal_id, **kw):
            return _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
                "proposal_id": str(proposal_id), "kind": "PROGRESS", "percent": "", "amount": "", "change_order_id": "", "description": "", **kw})

        # the first proposal is billed in full, sent and paid before any credit exists
        make(out["gc_proposal_id"], amount=f"{c1:.2f}")
        inv1 = CustomerInvoice.query.filter_by(project_id=pid, proposal_id=out["gc_proposal_id"]).one()
        assert (inv1.subtotal, inv1.tax_amount) == (c1, t1)
        _go(o, "post", f"/accounting/invoices/{inv1.id}/sent", follow_redirects=True)
        _pay_in_full(o, inv1)
        # then a 500.00 credit, HST 13 %, is approved: the first proposal is not touched, nothing is over the limit
        credit = _order(o, pid, "Credit trim")
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        db.session.expire_all()
        assert db.session.get(CustomerInvoice, inv1.id).status == "PAID" and acct.billed_over_contract(org, pid) == D("0")
        # the second proposal cannot be billed with no amount (ambiguous credit), and not past what is left after the credit
        assert "more than one accepted proposal" in _text(make(second.id, kind="FINAL"))
        room = c2 - D("500.00")
        assert "after its approved credit" in _text(make(second.id, amount=f"{c2:.2f}"))
        assert CustomerInvoice.query.filter_by(project_id=pid).count() == 1
        # a part of it at its own 5 % rate, rounded to the cent
        part = (room / 3).quantize(D("0.01"))
        make(second.id, amount=f"{part:.2f}")
        a = CustomerInvoice.query.filter_by(project_id=pid, proposal_id=second.id).one()
        assert a.tax_percent == D("5") and a.tax_amount == (part * D("0.05")).quantize(D("0.01"), rounding="ROUND_HALF_UP") and a.total > 0
        # reversal and reissue: void the part (nothing paid), make it again, once even when pressed twice
        _go(o, "post", f"/accounting/invoices/{a.id}/void", data={"reason": "Wrong amount"}, follow_redirects=True)
        db.session.expire_all()
        assert db.session.get(CustomerInvoice, a.id).status == "VOID" and acct.billed_over_contract(org, pid) == D("0")
        make(second.id, amount=f"{part:.2f}")
        make(second.id, amount=f"{part:.2f}")
        live2 = CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.proposal_id == second.id,
                                             CustomerInvoice.status != "VOID").all()
        assert len(live2) == 1
        # the rest, the last invoice of the job, carries the HST that is left so the whole job adds up to the cent
        rest = room - live2[0].subtotal
        make(second.id, amount=f"{rest:.2f}")
        live = CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.status != "VOID").all()
        assert len(live) == 3 and all(i.total > 0 and i.tax_amount >= 0 and i.subtotal > 0 for i in live)
        assert sum(i.subtotal for i in live) == c1 + c2 - D("500.00")
        assert sum(i.tax_amount for i in live) == t1 + t2 - D("65.00")
        assert sum(i.total for i in live) == c1 + c2 - D("500.00") + t1 + t2 - D("65.00")
        assert acct.billed_over_contract(org, pid) == D("0")
        # nothing more can be billed, and a repeat of the last press makes nothing
        assert "after its approved credit ($0.00 before HST)" in _text(make(second.id, amount="0.01"))
        make(second.id, amount=f"{rest:.2f}")
        assert CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.status != "VOID").count() == 3
    finally:
        db.session.remove()
        ctx.pop()


def test_an_invoice_that_would_show_negative_hst_is_refused_and_remaking_the_earlier_one_puts_it_right(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice

    out = seed.build(str(tmp_path / "t61b.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        o, _ = _signed_in(app, *seed.OFFICE)
        # a 70 % deposit, then a 2,000.00 credit whose HST is 25 % (-500.00): what is left to bill carries 1,529.41 + 1,000.00... less
        _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
            "proposal_id": str(out["gc_proposal_id"]), "kind": "DEPOSIT", "percent": "70", "amount": "", "change_order_id": "", "description": ""})
        dep = CustomerInvoice.query.filter_by(project_id=pid, kind="DEPOSIT").one()
        assert (dep.subtotal, dep.tax_amount) == (D("8235.30"), D("1070.59"))
        credit = _order(o, pid, "Large credit", tax="25")
        _line(o, credit.id, "Drop the cabinets", "credit", "2000")
        _approve(o, credit.id)
        # the final would be 1,529.41 with 1,529.41 - 500.00 - 1,070.59 = -41.18 of HST: refused, nothing made
        text = _text(_bill(o, pid, out))
        assert "negative HST" in text and "Nothing was made." in text
        assert CustomerInvoice.query.filter_by(project_id=pid, kind="FINAL").count() == 0
        # recovery: void the deposit and make it again after the credit: 70 % of 9,764.71, and the final is then whole and positive
        _go(o, "post", f"/accounting/invoices/{dep.id}/void", data={"reason": "Credit approved"}, follow_redirects=True)
        _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
            "proposal_id": str(out["gc_proposal_id"]), "kind": "DEPOSIT", "percent": "70", "amount": "", "change_order_id": "", "description": ""})
        _bill(o, pid, out)
        db.session.expire_all()
        live = CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.status != "VOID").all()
        assert len(live) == 2 and all(i.total > 0 and i.tax_amount > 0 for i in live)
        assert sum(i.subtotal for i in live) == D("9764.71") and sum(i.tax_amount for i in live) == D("1029.41")
    finally:
        db.session.remove()
        ctx.pop()


def test_the_last_invoice_of_a_two_proposal_job_is_refused_when_its_hst_would_be_negative_and_can_be_made_whole(tmp_path):
    import v2_field_test_seed as seed
    from app import db
    from app.models.accounting import CustomerInvoice
    from app.models.project import Project
    from app.services import accounting as acct

    out = seed.build(str(tmp_path / "t61c.db"))
    app = out["app"]
    ctx = app.app_context()
    ctx.push()
    try:
        pid = out["gc_project_id"]
        org = db.session.get(Project, pid).organization_id
        second = _second_proposal(org, pid, "EST-SYN-0004", 1234.57, "5")  # a small proposal at 5 %
        c1 = acct._proposal_subtotal_and_tax(next(p for p in acct.accepted_proposals(org, pid) if p.id == out["gc_proposal_id"]))[0]
        c2 = acct._proposal_subtotal_and_tax(second)[0]
        t1 = D(str(next(p for p in acct.accepted_proposals(org, pid) if p.id == out["gc_proposal_id"]).tax_amount))
        t2 = D(str(second.tax_amount))
        o, _ = _signed_in(app, *seed.OFFICE)

        def make(proposal_id, **kw):
            return _go(o, "post", f"/accounting/projects/{pid}/invoices/new", follow_redirects=True, data={
                "proposal_id": str(proposal_id), "kind": "PROGRESS", "percent": "", "amount": "", "change_order_id": "", "description": "", **kw})

        make(out["gc_proposal_id"], amount=f"{c1:.2f}")
        credit = _order(o, pid, "Credit trim")  # 500.00 at 13 %: -65.00 HST, more than the 5 % proposal's HST can carry in pieces
        _line(o, credit.id, "Drop the trim", "credit", "500")
        _approve(o, credit.id)
        room = c2 - D("500.00")
        part = (room / 3).quantize(D("0.01"))
        make(second.id, amount=f"{part:.2f}")
        first_part = CustomerInvoice.query.filter_by(project_id=pid, proposal_id=second.id).one()
        before = CustomerInvoice.query.count()
        refused = _text(make(second.id, amount=f"{room - part:.2f}"))
        assert "negative HST" in refused and "Nothing was made." in refused
        assert CustomerInvoice.query.count() == before
        # recovery: void the part and make the whole of what is left in one invoice: its HST is what the job still owes, and positive
        _go(o, "post", f"/accounting/invoices/{first_part.id}/void", data={"reason": "Bill it whole"}, follow_redirects=True)
        make(second.id, amount=f"{room:.2f}")
        live = CustomerInvoice.query.filter(CustomerInvoice.project_id == pid, CustomerInvoice.status != "VOID").all()
        assert len(live) == 2 and all(i.total > 0 and i.tax_amount > 0 for i in live)
        assert sum(i.subtotal for i in live) == c1 + c2 - D("500.00")
        assert sum(i.tax_amount for i in live) == t1 + t2 - D("65.00")
    finally:
        db.session.remove()
        ctx.pop()
