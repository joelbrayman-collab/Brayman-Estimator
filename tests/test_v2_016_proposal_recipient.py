"""V2-016: a proposal goes to a saved customer contact chosen by the office; the issued link keeps its recipient. Synthetic data."""
from __future__ import annotations

from app import db
from app.models.proposal_acceptance import ProposalClientLink
from app.models.transactional_message import TEMPLATE_PROPOSAL_INVITATION, TransactionalMessage
from app.services import proposal_acceptance as PA
from app.services.company_admin import add_contact
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.test_brayman_v1_interim_contract import app, client  # noqa: F401
from tests.test_proposal_client_acceptance import _version


def _ready(client):
    ensure_office_user(); db.session.commit(); login_office_user(client)
    project, version = _version("EST-V2-016P")
    client.post(f"/estimates/{version.estimate_id}/versions/{version.id}/sign-off", follow_redirects=True)
    proposal = PA.Proposal.query.filter_by(estimate_version_id=version.id).one()
    return project, proposal


def test_proposal_goes_to_the_chosen_contact_and_the_picker_is_on_the_page(app, client):
    project, proposal = _ready(client)
    pat = add_contact(project.organization_id, project.client_id, name="Pat Site", role_title="Site contact", email="pat.site@example.invalid")
    add_contact(project.organization_id, project.client_id, name="No Email")
    db.session.commit()
    page = client.get(f"/proposals/{proposal.id}").get_data(as_text=True)
    assert "data-send-to-contact" in page and "Pat Site" in page and "No Email" not in page
    r = client.post(f"/proposals/{proposal.id}/send-to-client", follow_redirects=True,
                    data={"client_name": "Typed", "client_email": "typed@example.invalid", "recipient_contact_id": str(pat.id), "valid_days": "14"})
    assert "Proposal sent to Pat Site" in r.get_data(as_text=True)
    assert TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).one().to_email == "pat.site@example.invalid"
    link = ProposalClientLink.query.one()
    assert (link.sent_to_name, link.sent_to_email) == ("Pat Site", "pat.site@example.invalid")
    # contact edits later do not rewrite the issued link
    from app.models.company_admin import ClientContact
    row = db.session.get(ClientContact, pat.id); row.email = "later@example.invalid"; row.name = "Renamed"; db.session.commit()
    db.session.expire_all()
    link = ProposalClientLink.query.one()
    assert (link.sent_to_name, link.sent_to_email) == ("Pat Site", "pat.site@example.invalid")


def test_a_contact_that_is_not_this_customers_is_refused_and_nothing_is_sent(app, client):
    from app.models import Client
    project, proposal = _ready(client)
    other = Client(organization_id=project.organization_id, name="Someone Else's Customer"); db.session.add(other); db.session.flush()
    stranger = add_contact(project.organization_id, other.id, name="Stranger", email="stranger@example.invalid"); db.session.commit()
    r = client.post(f"/proposals/{proposal.id}/send-to-client", follow_redirects=True,
                    data={"client_name": "Typed", "client_email": "typed@example.invalid", "recipient_contact_id": str(stranger.id), "valid_days": "14"})
    assert "not available for this customer" in r.get_data(as_text=True)
    assert ProposalClientLink.query.count() == 0 and TransactionalMessage.query.filter_by(template_id=TEMPLATE_PROPOSAL_INVITATION).count() == 0
