"""V2-016: an invoice is billed to a saved customer contact while it is a draft; once sent it keeps who it was billed to.
Synthetic data only."""
from __future__ import annotations

import pytest

from app import db
from app.models import Client
from app.models.organization import Organization
from app.services import accounting as acc
from app.services import customer_payments as cp
from app.services.company_admin import add_contact
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_accounting_quickbooks import app, job, people  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def test_bill_to_a_contact_then_locked_once_sent(app, people, job):
    ben = people["ben"]
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="30")
    bill = add_contact(ORG, inv.client_id, name="Bill Payer", role_title="Billing", email="bill@example.invalid")
    other = add_contact(ORG, inv.client_id, name="Pat Site", email="pat@example.invalid"); db.session.commit()
    cp.set_bill_to(ORG, inv, user=ben, contact_id=bill.id)
    assert (inv.billed_to_name, inv.billed_to_email) == ("Bill Payer", "bill@example.invalid")
    cp.set_bill_to(ORG, inv, user=ben, contact_id=other.id)           # a draft can still change
    assert inv.billed_to_email == "pat@example.invalid"
    cp.set_bill_to(ORG, inv, user=ben, contact_id="")                  # and be cleared
    assert inv.billed_to_name is None
    cp.set_bill_to(ORG, inv, user=ben, contact_id=bill.id)
    cp.mark_sent(ORG, inv, user=ben)
    with pytest.raises(acc.AccountingError, match="has been sent"):
        cp.set_bill_to(ORG, inv, user=ben, contact_id=other.id)
    # later contact edits never rewrite the sent invoice
    from app.models.company_admin import ClientContact
    row = db.session.get(ClientContact, bill.id); row.name = "Renamed"; row.email = "new@example.invalid"; db.session.commit()
    db.session.expire_all()
    assert (inv.billed_to_name, inv.billed_to_email) == ("Bill Payer", "bill@example.invalid")


def test_another_customers_or_companys_contact_cannot_be_billed(app, people, job):
    ben = people["ben"]
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="10")
    db.session.add(Organization(id="ORG-BILL-2", legal_name="Other Co", display_name="Other Co", is_active=True)); db.session.flush()
    c2 = Client(organization_id="ORG-BILL-2", name="Foreign"); sib = Client(organization_id=ORG, name="Sibling Customer")
    db.session.add_all([c2, sib]); db.session.flush()
    foreign = add_contact("ORG-BILL-2", c2.id, name="Foreign Person", email="f@example.invalid")
    sibling = add_contact(ORG, sib.id, name="Sibling Person", email="s@example.invalid"); db.session.commit()
    for bad in (foreign.id, sibling.id, 424242):
        with pytest.raises(acc.AccountingError, match="not available for this customer"):
            cp.set_bill_to(ORG, inv, user=ben, contact_id=bad)
    assert inv.billed_to_name is None
    with pytest.raises(acc.AccountingError, match="Not found"):
        cp.set_bill_to("ORG-BILL-2", inv, user=ben, contact_id=foreign.id)


def test_the_invoice_page_shows_the_picker_for_a_draft_and_the_fixed_name_after(app, people, job):
    from tests.auth_fixtures import login_office_user
    ben = people["ben"]
    inv = acc.create_invoice(ORG, job["project"], user=ben, proposal_id=job["proposal"].id, kind="DEPOSIT", percent="10")
    bill = add_contact(ORG, inv.client_id, name="Bill Payer", email="bill@example.invalid"); db.session.commit()
    c = app.test_client(); login_office_user(c, email="ben.office@example.invalid", password="office-test-password")
    page = c.get(f"/accounting/invoices/{inv.id}").get_data(as_text=True)
    assert "data-bill-to-contact" in page and "Bill Payer" in page
    r = c.post(f"/accounting/invoices/{inv.id}/bill-to", data={"contact_id": str(bill.id)}, follow_redirects=True).get_data(as_text=True)
    assert "Billed to Bill Payer" in r
    stale = c.post(f"/accounting/invoices/{inv.id}/sent", follow_redirects=True)
    assert b"Bill to has changed" in stale.data and inv.status == "DRAFT"
    stale = c.post(f"/accounting/invoices/{inv.id}/bill-to", data={"contact_id": ""}, follow_redirects=True)
    assert b"Bill to has changed" in stale.data and inv.billed_to_name == "Bill Payer"
    from lxml import html
    form = html.fromstring(r).xpath('//form[contains(@action,"/sent")]')[0]
    c.post(f"/accounting/invoices/{inv.id}/sent", data=dict(form.fields))
    after = c.get(f"/accounting/invoices/{inv.id}").get_data(as_text=True)
    assert "data-bill-to-contact" not in after and "Bill Payer" in after


def test_the_bill_to_migration_is_the_single_head_and_only_adds_two_nullable_columns(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from tests.test_supplier_po_cancel_delivered import _config

    url = f"sqlite:///{tmp_path/'bill.db'}"
    cfg = _config(tmp_path / "bill.db")
    script = ScriptDirectory.from_config(cfg)
    _s = script
    assert len(_s.get_heads()) == 1 and "m2e5f8b1c4d6" in {r.revision for r in _s.walk_revisions()}  # single head, M2 still in the chain
    assert script.get_revision("l1d4e7a0b3c5").down_revision == "k0c3d6f9a2b4"
    from app import create_app
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": url})
    with application.app_context():
        engine = db.engine
        command.upgrade(cfg, "k0c3d6f9a2b4")
        before = {c["name"] for c in sa.inspect(engine).get_columns("customer_invoices")}
        command.upgrade(cfg, "l1d4e7a0b3c5")
        after = {c["name"]: c for c in sa.inspect(engine).get_columns("customer_invoices")}
        assert set(after) - before == {"billed_to_name", "billed_to_email"}
        assert all(after[n]["nullable"] for n in ("billed_to_name", "billed_to_email"))
        command.upgrade(cfg, "l1d4e7a0b3c5")  # re-running is a no-op
