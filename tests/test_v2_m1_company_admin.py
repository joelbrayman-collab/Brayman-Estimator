"""V2 M1: company lifecycle, customer contacts and locations (register V2-003, V2-004)."""
import pytest

from app import db
from tests.test_change_order_review_workflow import app  # noqa: F401  (shared app fixture)
from app.models.client import Client
from app.models.company_admin import ClientContact, ClientLocation, OrganizationLifecycleEvent
from app.models.organization import Organization
from app.services import company_admin as ca
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization


def _org(org_id):
    org = db.session.get(Organization, org_id)
    if org is None:
        org = Organization(id=org_id, legal_name=org_id + " Ltd", display_name=org_id)
        db.session.add(org)
        db.session.commit()
    return org


def _client(org_id, name="Cust"):
    c = Client(organization_id=org_id, name=name)
    db.session.add(c)
    db.session.commit()
    return c


@pytest.fixture
def world(app):
    ensure_default_organization()
    _org("ORG-V2A")
    return _client(DEFAULT_ORGANIZATION_ID, "Brayman customer"), _client("ORG-V2A", "Other customer")


# ---- lifecycle
def test_existing_company_is_active_by_default(app):
    org = ensure_default_organization()
    assert org.lifecycle_status == "ACTIVE" and org.is_active is True and ca.is_operational(org.id)


def test_suspend_archive_reinstate_keep_everything_and_leave_a_trail(world):
    brayman_client, other_client = world
    ca.set_lifecycle("ORG-V2A", "SUSPENDED", reason="non-payment", user_id=None)
    org = db.session.get(Organization, "ORG-V2A")
    assert org.lifecycle_status == "SUSPENDED" and org.is_active is False and not ca.is_operational("ORG-V2A")
    ca.set_lifecycle("ORG-V2A", "ARCHIVED")
    ca.set_lifecycle("ORG-V2A", "ACTIVE", reason="reinstated")
    db.session.commit()
    assert db.session.get(Organization, "ORG-V2A").is_active is True
    assert db.session.get(Client, other_client.id) is not None  # nothing deleted
    trail = OrganizationLifecycleEvent.query.filter_by(organization_id="ORG-V2A").order_by(OrganizationLifecycleEvent.id).all()
    assert [(e.from_status, e.to_status) for e in trail] == [("ACTIVE", "SUSPENDED"), ("SUSPENDED", "ARCHIVED"), ("ARCHIVED", "ACTIVE")]
    assert trail[0].reason == "non-payment"


def test_same_status_is_a_no_op_and_unknown_values_are_refused(world):
    ca.set_lifecycle("ORG-V2A", "ACTIVE")
    assert OrganizationLifecycleEvent.query.count() == 0
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.set_lifecycle("ORG-V2A", "DELETED")
    assert e.value.code == "UNKNOWN_STATUS"
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.set_lifecycle("ORG-NOPE", "SUSPENDED")
    assert e.value.code == "UNKNOWN_COMPANY"


def test_the_instance_owning_company_cannot_be_suspended_or_archived(world):
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.set_lifecycle(DEFAULT_ORGANIZATION_ID, "SUSPENDED", instance_owner_org_id=DEFAULT_ORGANIZATION_ID)
    assert e.value.code == "INSTANCE_OWNER_PROTECTED"
    assert db.session.get(Organization, DEFAULT_ORGANIZATION_ID).is_active is True


# ---- contacts
def test_first_contact_is_primary_and_only_one_primary_at_a_time(world):
    client, _ = world
    a = ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name="Ann")
    b = ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name="Bob", is_primary=True)
    c = ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name="Cy")
    db.session.commit()
    rows = {r.name: r.is_primary for r in ClientContact.query.filter_by(client_id=client.id)}
    assert rows == {"Ann": False, "Bob": True, "Cy": False}
    assert [x.name for x in ca.contacts_for(DEFAULT_ORGANIZATION_ID, client.id)][0] == "Bob"


def test_deactivating_the_primary_promotes_the_oldest_active_contact(world):
    client, _ = world
    a = ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name="Ann")
    b = ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name="Bob")
    ca.deactivate_contact(DEFAULT_ORGANIZATION_ID, a.id)
    db.session.commit()
    assert db.session.get(ClientContact, b.id).is_primary is True
    assert [c.name for c in ca.contacts_for(DEFAULT_ORGANIZATION_ID, client.id)] == ["Bob"]
    assert len(ca.contacts_for(DEFAULT_ORGANIZATION_ID, client.id, include_inactive=True)) == 2
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.set_primary_contact(DEFAULT_ORGANIZATION_ID, a.id)
    assert e.value.code == "CONTACT_INACTIVE"


def test_a_company_cannot_touch_another_companys_customer_contacts_or_locations(world):
    mine, theirs = world
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.add_contact(DEFAULT_ORGANIZATION_ID, theirs.id, name="Spy")
    assert e.value.code == "UNKNOWN_CLIENT"
    with pytest.raises(ca.CompanyAdminError):
        ca.add_location(DEFAULT_ORGANIZATION_ID, theirs.id, label="Spy site")
    with pytest.raises(ca.CompanyAdminError):
        ca.contacts_for(DEFAULT_ORGANIZATION_ID, theirs.id)
    other = ca.add_contact("ORG-V2A", theirs.id, name="Real")
    with pytest.raises(ca.CompanyAdminError) as e:
        ca.set_primary_contact(DEFAULT_ORGANIZATION_ID, other.id)
    assert e.value.code == "UNKNOWN_CONTACT"
    with pytest.raises(ca.CompanyAdminError):
        ca.deactivate_contact(DEFAULT_ORGANIZATION_ID, other.id)


def test_name_is_required(world):
    client, _ = world
    for bad in ("", "   "):
        with pytest.raises(ca.CompanyAdminError) as e:
            ca.add_contact(DEFAULT_ORGANIZATION_ID, client.id, name=bad)
        assert e.value.code == "NAME_REQUIRED"
        with pytest.raises(ca.CompanyAdminError) as e:
            ca.add_location(DEFAULT_ORGANIZATION_ID, client.id, label=bad)
        assert e.value.code == "LABEL_REQUIRED"


# ---- locations
def test_a_customer_can_have_several_locations_and_the_customer_record_is_untouched(world):
    client, _ = world
    client.address = "1 Main St"
    db.session.commit()
    ca.add_location(DEFAULT_ORGANIZATION_ID, client.id, label="Head office", is_billing=True, city="Ottawa")
    site = ca.add_location(DEFAULT_ORGANIZATION_ID, client.id, label="Rental unit 2", is_service=True,
                           access_notes="Key under mat")
    db.session.commit()
    assert [l.label for l in ca.locations_for(DEFAULT_ORGANIZATION_ID, client.id)] == ["Head office", "Rental unit 2"]
    ca.deactivate_location(DEFAULT_ORGANIZATION_ID, site.id)
    db.session.commit()
    assert [l.label for l in ca.locations_for(DEFAULT_ORGANIZATION_ID, client.id)] == ["Head office"]
    assert len(ca.locations_for(DEFAULT_ORGANIZATION_ID, client.id, include_inactive=True)) == 2
    assert db.session.get(Client, client.id).address == "1 Main St"
