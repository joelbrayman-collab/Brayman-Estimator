"""V2-005: every People & Access route that takes a person or employee id refuses another company's id (404) and
changes nothing. Generated from the real URL map so a new route cannot be forgotten. Synthetic data only."""
from __future__ import annotations

import re

import pytest

from app import db
from app.models.person import OrganizationPerson
from app.models.user import User, UserMembership
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_v2_016_customer_contacts_sites import _fresh, world, app  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _snapshot():
    db.session.expire_all()
    return (
        sorted((m.id, m.is_active, getattr(m, "field_only", None)) for m in UserMembership.query.all()),
        sorted((p.id, p.user_id, p.organization_id) for p in OrganizationPerson.query.all()),
        sorted((u.id, u.is_active, u.display_name) for u in User.query.all()),
    )


def test_company_b_admin_cannot_read_or_change_company_a_people_by_id(world, app):
    a_membership = UserMembership.query.filter_by(organization_id=ORG).first()
    person = OrganizationPerson(organization_id=ORG, full_name="Alder Employee (synthetic)", address="1 Synthetic St", mobile_number="555-0100", email_address="alder.emp@example.invalid", hourly_wage=20, created_by_user_id=a_membership.user_id, updated_by_user_id=a_membership.user_id)
    db.session.add(person)
    db.session.commit()
    cb = world["cb"]
    before = _snapshot()
    from app.routes.people_access import people_access_bp  # noqa: F401

    checked = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint.split(".")[0] != "people_access":
            continue
        if "membership_id" not in rule.arguments and "person_id" not in rule.arguments:
            continue
        url = re.sub(r"<int:membership_id>", str(a_membership.id), rule.rule)
        url = re.sub(r"<int:person_id>", str(person.id), url)
        for method in sorted(rule.methods & {"GET", "POST"}):
            _fresh()
            data = {"action": "appoint", "user_id": str(a_membership.user_id), "domain": "FINANCIAL", "email": "x@example.invalid"}
            r = cb.get(url) if method == "GET" else cb.post(url, data=data)
            assert r.status_code == 404, f"{method} {url} ({rule.endpoint}) returned {r.status_code}"
            checked.append((method, rule.endpoint))
    assert len(checked) >= 10, checked      # the sweep really covered the routes
    assert _snapshot() == before            # and nothing changed
