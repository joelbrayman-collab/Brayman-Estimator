"""V2 vendor297/299: removing a store person's only supplier sign-in stops every link still waiting to set their password, on the page
and on Save; another way in keeps its links; adding the person back and sending a new link works. Synthetic data only. Zero skips."""
from __future__ import annotations

from app import db
from app.models.supplier_portal import SupplierUserMembership
from app.models.user import User
from app.services.password_reset import send_set_password_link
from tests.test_supplier_hub import DARCY, _give_sign_in, _setup, _tomlinson, app, client  # noqa: F401,E402

NEW_PASSWORD = "A-Brand-New-Supplier-Pass-77"


def _credential(user):
    return send_set_password_link(user).path.split("#", 1)[1]


def _open(anon, credential):
    return anon.post("/reset-password", data={"step": "open", "credential": credential})


def _save(anon, credential, password=NEW_PASSWORD):
    return anon.post("/reset-password", data={"credential": credential, "password": password, "confirm_password": password})


def _setup_person(client):
    _p, _o, account = _setup()
    user = _give_sign_in(client, account)
    membership = SupplierUserMembership.query.filter_by(user_id=user.id, supplier_id=account.supplier_id).one()
    return user, membership, account


def test_the_original_invitation_stops_working_when_the_sole_membership_is_removed(app, client):
    user, membership, _a = _setup_person(client)
    before = user.password_hash
    credential = _credential(user)
    anon = app.test_client()
    # one invitation is still waiting; another page is already open on the password form
    assert b"Choose a password" in _open(anon, credential).data or b'name="password"' in _open(anon, credential).data
    client.post(f"/suppliers/memberships/{membership.id}/revoke")
    db.session.expire_all()
    assert db.session.get(SupplierUserMembership, membership.id).status == "REVOKED"
    # at open
    assert b'name="password"' not in _open(anon, credential).data
    # at submit, from the form that was already open
    r = _save(anon, credential)
    assert b'name="password"' not in r.data and r.status_code in (200, 400)
    db.session.expire_all()
    assert db.session.get(User, user.id).password_hash == before
    assert db.session.get(SupplierUserMembership, membership.id).status == "REVOKED"
    # the person cannot sign in to the Supplier Hub either
    assert app.test_client().post("/supplier/login", data={"email": DARCY[1], "password": NEW_PASSWORD}).status_code != 302


def test_an_explicit_re_add_and_a_new_link_work(app, client):
    user, membership, account = _setup_person(client)
    old = _credential(user)
    client.post(f"/suppliers/memberships/{membership.id}/revoke")
    client.post(f"/suppliers/{account.supplier_id}/users", data={"display_name": DARCY[0], "email": DARCY[1]})
    db.session.expire_all()
    assert db.session.get(SupplierUserMembership, membership.id).status == "ACTIVE"
    anon = app.test_client()
    assert b'name="password"' not in _open(anon, old).data          # the old link stays dead
    new = _credential(db.session.get(User, user.id))
    assert b'name="password"' in _open(anon, new).data
    _save(anon, new)
    db.session.expire_all()
    assert app.test_client().post("/supplier/login", data={"email": DARCY[1], "password": NEW_PASSWORD}).status_code == 302


def test_a_person_with_another_way_in_and_other_people_keep_their_links(app, client):
    user, membership, account = _setup_person(client)
    from app.services.supplier_catalogue import create_supplier, create_supplier_location, create_contractor_supplier_account
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    second = create_supplier(code="TEST-SECOND", legal_name="Second store (synthetic)", demo_synthetic=True)
    loc = create_supplier_location(supplier_id=second.id, code="MAIN", display_name="Second", demo_synthetic=True)
    create_contractor_supplier_account(organization_id=DEFAULT_ORGANIZATION_ID, supplier_id=second.id,
                                       supplier_location_id=loc.id, demo_synthetic=True)
    client.post(f"/suppliers/{second.id}/users", data={"display_name": DARCY[0], "email": DARCY[1]})
    other = User.query.filter_by(email=DARCY[1]).one()
    other_membership = SupplierUserMembership.query.filter_by(user_id=other.id, supplier_id=second.id).one()
    # a different person with a valid link
    client.post(f"/suppliers/{account.supplier_id}/users", data={"display_name": "Someone Else", "email": "else.store@example.invalid"})
    bystander = User.query.filter_by(email="else.store@example.invalid").one()
    bystander_link = _credential(bystander)
    link = _credential(other)
    client.post(f"/suppliers/memberships/{membership.id}/revoke")   # removes the first store only
    db.session.expire_all()
    assert db.session.get(SupplierUserMembership, other_membership.id).status == "ACTIVE"
    anon = app.test_client()
    assert b'name="password"' in _open(anon, link).data              # still has the second store, so the link lives
    assert b'name="password"' in _open(anon, bystander_link).data    # an unrelated person is untouched


def test_a_second_stores_setup_still_works_after_the_first_store_removed_the_person(app, client):
    """Vendor334: removing the first store's sign-in cancels the links waiting before it; the second store's later invitation, with its
    own new link, sets the password, and the removed first membership stays removed."""
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    from app.services.supplier_catalogue import create_contractor_supplier_account, create_supplier, create_supplier_location

    user, first, _account = _setup_person(client)
    old = _credential(user)
    client.post(f"/suppliers/memberships/{first.id}/revoke")
    second = create_supplier(code="TEST-STORE-B", legal_name="Store B (synthetic)", demo_synthetic=True)
    loc = create_supplier_location(supplier_id=second.id, code="MAIN", display_name="B", demo_synthetic=True)
    create_contractor_supplier_account(organization_id=DEFAULT_ORGANIZATION_ID, supplier_id=second.id,
                                       supplier_location_id=loc.id, demo_synthetic=True)
    client.post(f"/suppliers/{second.id}/users", data={"display_name": DARCY[0], "email": DARCY[1]})
    db.session.expire_all()
    anon = app.test_client()
    assert b'name="password"' not in _open(anon, old).data, "the first store's link stays dead"
    new = _credential(db.session.get(User, user.id))
    assert b'name="password"' in _open(anon, new).data
    _save(anon, new)
    db.session.expire_all()
    assert db.session.get(SupplierUserMembership, first.id).status == "REVOKED"
    assert SupplierUserMembership.query.filter_by(user_id=user.id, supplier_id=second.id, status="ACTIVE").count() == 1
    assert app.test_client().post("/supplier/login", data={"email": DARCY[1], "password": NEW_PASSWORD}).status_code == 302
