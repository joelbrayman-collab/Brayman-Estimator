"""V2-016: the office picks a saved customer contact as the recipient of a change order or contract for signature.
Issued documents keep the recipient they were issued to; another company's contacts can never be chosen. Synthetic data."""
from __future__ import annotations

import pytest

from app import db
from app.models import Client
from app.models.company_admin import ClientContact
from app.models.organization import Organization
from app.models.signing import SigningParticipant, SigningRequest
from app.services.company_admin import add_contact
from app.services.recipients import RecipientError, contact_options, resolve_contact
from tests.test_calisign_esignature_client import (  # noqa: F401
    _approved_change_order, _contract, _project, _send_co, app, client)

pytestmark = pytest.mark.usefixtures("app")


def _contacts_for(project):
    org = project.organization_id
    site = add_contact(org, project.client_id, name="Pat Site", role_title="Site contact", email="pat.site@example.invalid")
    bill = add_contact(org, project.client_id, name="Bill Payer", role_title="Billing", email="bill@example.invalid", is_primary=True)
    none = add_contact(org, project.client_id, name="No Email", role_title="Neighbour")
    db.session.commit()
    return site, bill, none


def _signer(request):
    return SigningParticipant.query.filter_by(signing_request_id=request.id, sequence=1).one()


def test_only_active_contacts_with_an_email_are_offered_and_resolved(app):
    project = _project(name="Recipient picker project (synthetic)")
    site, bill, none = _contacts_for(project)
    offered = contact_options(project.organization_id, project.client_id)
    assert [o["name"] for o in offered] == ["Bill Payer", "Pat Site"] and offered[0]["main"]   # main first, no-email contact left out
    assert resolve_contact(project.organization_id, project.client_id, site.id) == ("Pat Site", "pat.site@example.invalid")
    assert resolve_contact(project.organization_id, project.client_id, "") is None
    for bad in (none.id, 99999, "abc"):
        with pytest.raises(RecipientError):
            resolve_contact(project.organization_id, project.client_id, bad)
    from app.services.company_admin import deactivate_contact
    deactivate_contact(project.organization_id, site.id); db.session.commit()
    with pytest.raises(RecipientError):
        resolve_contact(project.organization_id, project.client_id, site.id)


def test_change_order_goes_to_the_chosen_contact_and_the_issued_request_never_changes(app, client):
    project = _project(name="CO recipient project (synthetic)")
    site, bill, _ = _contacts_for(project)
    co = _approved_change_order(project, title="Pick a contact")
    page = client.get(f"/project-controls/change-orders/{co.id}").get_data(as_text=True)
    assert "data-send-to-contact" in page and "Pat Site" in page and "Bill Payer" in page
    r = client.post(f"/project-controls/change-orders/{co.id}/send-for-signature", follow_redirects=True,
                    data={"signer_name": "Typed Name", "signer_email": "typed@example.invalid", "signer_contact_id": str(site.id),
                          "expiry_days": "7", "countersign_required": "yes"})
    assert r.status_code == 200
    request = SigningRequest.query.filter_by(source_record_id=co.id, document_family="CHANGE_ORDER").one()
    who = _signer(request)
    assert (who.invited_name, who.invited_email) == ("Pat Site", "pat.site@example.invalid")
    # the issued request keeps its recipient when contacts change afterwards
    from app.services.company_admin import deactivate_contact, set_primary_contact
    set_primary_contact(project.organization_id, site.id); deactivate_contact(project.organization_id, bill.id)
    site_row = db.session.get(ClientContact, site.id); site_row.email = "changed@example.invalid"; db.session.commit()
    db.session.expire_all()
    who = _signer(db.session.get(SigningRequest, request.id))
    assert (who.invited_name, who.invited_email) == ("Pat Site", "pat.site@example.invalid")


def test_a_contact_of_another_customer_or_company_cannot_be_chosen(app, client):
    project = _project(name="Cross recipient project (synthetic)")
    _contacts_for(project)
    other_org = Organization(id="ORG-REC-2", legal_name="Other Co (synthetic)", display_name="Other Co", is_active=True)
    db.session.add(other_org); db.session.flush()
    foreign_client = Client(organization_id="ORG-REC-2", name="Foreign Customer")
    other_customer = Client(organization_id=project.organization_id, name="Another Customer Same Company")
    db.session.add_all([foreign_client, other_customer]); db.session.flush()
    foreign = add_contact("ORG-REC-2", foreign_client.id, name="Foreign Person", email="foreign@example.invalid")
    sibling = add_contact(project.organization_id, other_customer.id, name="Sibling Person", email="sibling@example.invalid")
    db.session.commit()
    co = _approved_change_order(project, title="Refuse foreign contact")
    for bad in (foreign, sibling):
        r = client.post(f"/project-controls/change-orders/{co.id}/send-for-signature", follow_redirects=True,
                        data={"signer_name": "Typed", "signer_email": "typed@example.invalid", "signer_contact_id": str(bad.id),
                              "expiry_days": "7", "countersign_required": "yes"})
        assert "not available for this customer" in r.get_data(as_text=True)
        assert SigningRequest.query.filter_by(source_record_id=co.id, document_family="CHANGE_ORDER").count() == 0


def test_typed_signer_still_works_with_no_contact_picked(app, client):
    project = _project(name="Typed recipient project (synthetic)")
    _contacts_for(project)
    co = _approved_change_order(project, title="Typed signer")
    assert _send_co(client, co).status_code == 200
    request = SigningRequest.query.filter_by(source_record_id=co.id, document_family="CHANGE_ORDER").one()
    assert _signer(request).invited_email == "robin.owner@example.invalid"


def test_contract_goes_to_the_chosen_contact(app, client):
    project, contract_id = _contract("EST-V2-016")
    site, bill, _ = _contacts_for(project)
    r = client.post(f"/projects/{project.id}/contract/{contract_id}/send-for-signature", follow_redirects=True,
                    data={"signer_name": "Typed", "signer_email": "typed@example.invalid", "signer_contact_id": str(bill.id),
                          "expiry_days": "7", "countersign_required": "yes"})
    assert r.status_code == 200
    request = SigningRequest.query.filter_by(source_record_id=contract_id, document_family="CONTRACT").one()
    assert (_signer(request).invited_name, _signer(request).invited_email) == ("Bill Payer", "bill@example.invalid")
