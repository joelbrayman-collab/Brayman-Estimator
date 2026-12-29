"""V2-076 / FC-017 tenant isolation on the supplier_office lookups that read a supplier, a sign-in or a delivery change by id:
a second company's Office gets 404 and nothing changes. Synthetic data only; text and mail captured, nothing sent."""

from __future__ import annotations

from datetime import timedelta

from app import db
from app.models.supplier_portal import SupplierDeliveryChange, SupplierUserMembership
from app.services.local_time import local_today
from tests.test_supplier_hub import SIGN, _concrete_order, _fresh_login_per_request, app, client  # noqa: F401


def _outsider(app):
    from app.models import Organization
    from app.models.user import UserMembership
    from tests.auth_fixtures import create_user

    org = Organization(id="ORG-SYN-DENY", legal_name="Denied Contractor Inc. (synthetic)", display_name="Denied")
    db.session.add(org)
    db.session.commit()
    user = create_user(email="denied@example.invalid", password="Synthetic-deny-1", display_name="Denied Office")
    db.session.add(UserMembership(user_id=user.id, organization_id=org.id, is_active=True))
    db.session.commit()
    http = app.test_client()
    assert http.post("/login", data={"email": "denied@example.invalid", "password": "Synthetic-deny-1"}).status_code == 302
    return http


def test_a_second_company_cannot_reach_another_companys_supplier_sign_ins_branding_or_delivery_changes(app, client):
    project, tomlinson, darcy, darcy_user, order = _concrete_order(app, client)
    pid, oid, sid = project.id, order.id, tomlinson.supplier_id
    new_date = (local_today() + timedelta(days=9)).isoformat()
    client.post(f"/projects/{pid}/orders/{oid}/delivery-change",
                data={**SIGN, "new_date": new_date, "reason": "Weather"})
    change = SupplierDeliveryChange.query.one()
    membership = SupplierUserMembership.query.filter_by(supplier_id=sid).first()
    before = (change.status, membership.status, SupplierUserMembership.query.count())
    other = _outsider(app)

    calls = [
        ("post", f"/suppliers/{sid}/users", {"display_name": "x", "email": "x@example.invalid"}),
        ("post", f"/suppliers/memberships/{membership.id}/send-link", {}),
        ("post", f"/suppliers/memberships/{membership.id}/revoke", {}),
        ("post", f"/suppliers/{sid}/branding", {"display_name": "Taken over", "primary_color": "#000000"}),
        ("get", f"/suppliers/{sid}/logo", None),
        ("post", f"/projects/{pid}/delivery-changes/{change.id}/answer", {**SIGN, "action": "accept"}),
        ("post", f"/projects/{pid}/delivery-changes/{change.id}/withdraw", {}),
    ]
    for verb, url, data in calls:
        response = other.get(url) if verb == "get" else other.post(url, data=data)
        assert response.status_code == 404, url
    db.session.expire_all()
    assert (db.session.get(SupplierDeliveryChange, change.id).status, db.session.get(SupplierUserMembership, membership.id).status,
            SupplierUserMembership.query.count()) == before


def test_adding_a_platform_supplier_accepts_only_an_offered_id_and_a_foreign_id_answers_like_a_missing_one(app, client):
    project, tomlinson, _darcy, _user, _order = _concrete_order(app, client)
    other = _outsider(app)
    from app.models.supplier_catalogue import ContractorSupplierAccount

    before = ContractorSupplierAccount.query.count()
    for picked in (str(tomlinson.supplier_id + 9999), "not-a-number"):
        r = other.post("/suppliers", data={"supplier_id": picked}, follow_redirects=True)
        assert b"Choose a supplier from the list" in r.data
    assert ContractorSupplierAccount.query.count() == before


def test_a_supplier_without_a_sign_in_cannot_be_sent_a_request_and_one_with_a_sign_in_gets_a_link_not_a_pdf(app, client, monkeypatch):
    """V2-076 delivery trace, captured locally: the Office send is refused until the supplier has a sign-in, and the notice that
    reaches the supplier is a link to the portal request with no attached PDF. Nothing is sent."""
    from app.models.supplier_portal import SupplierRequestShare
    from app.services import transactional_email
    from tests.test_deck_takeoff_workflow import _issue, _setup
    from tests.test_supplier_hub import _give_sign_in

    project, _other, account = _setup()
    _pdf, fields, _keys = _issue(client, project, account)
    url = f"/projects/{project.id}/deck-takeoff/requests/{fields['request_id']['/V']}/send-to-supplier"
    needed = {"needed_by": (local_today() + timedelta(days=10)).isoformat()}
    refused = client.post(url, data=needed, follow_redirects=True)
    assert b"has no supplier sign-in yet" in refused.data and SupplierRequestShare.query.count() == 0

    captured = []
    monkeypatch.setattr(transactional_email, "send_transactional_message",
                        lambda template, to, **kw: captured.append((template, to, kw)))
    _give_sign_in(client, account)
    captured.clear()
    sent = client.post(url, data=needed, follow_redirects=True)
    assert b"is in their Supplier Hub inbox now" in sent.data and SupplierRequestShare.query.count() == 1
    assert captured == []                                  # a quote request is an inbox item only: no email, no PDF, no text


def test_the_order_notice_to_the_supplier_is_an_email_link_to_the_portal_request_with_no_attached_pdf(app, client, monkeypatch):
    from app.services import transactional_email

    captured = []
    monkeypatch.setattr(transactional_email, "send_transactional_message",
                        lambda template, to, **kw: captured.append((template, to, kw)))
    _concrete_order(app, client)
    from tests.test_supplier_hub import DARCY

    orders = [c for c in captured if c[2].get("related_type") == "supplier_purchase_order" and c[1] == DARCY[1]]
    assert orders, "the supplier is told about the order"
    for _template, _to, kw in orders:
        assert not kw.get("attachments")                   # the order is a portal document: a link, never a PDF
        assert "/supplier/" in str(kw.get("variables", {}).get("link", ""))
