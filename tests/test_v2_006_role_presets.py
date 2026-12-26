"""V2-006 / Scenario E: role presets are named bundles of the existing controls, owner/System-Administrator only,
company-scoped, never on yourself or an administrator. Synthetic data only."""
from __future__ import annotations

import pytest

from app import db
from app.models.people_access_event import PeopleAccessEvent
from app.models.user import UserMembership, UserMembershipAccessDomainGrant
from app.services.access_domains import (
    ACCESS_DOMAIN_COMPANY_MANAGEMENT, ACCESS_DOMAIN_PROJECT_PERFORMANCE, membership_is_field_only,
)
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_v2_016_customer_contacts_sites import _fresh, world, app  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _member(name="Pat Crew"):
    from tests.auth_fixtures import create_membership, create_user

    user = create_user(email=f"{name.split()[0].lower()}.preset@example.invalid", password="Synthetic-preset-2",
                       display_name=name, is_active=True)
    create_membership(user, organization_id=ORG)
    db.session.commit()
    return UserMembership.query.filter_by(user_id=user.id, organization_id=ORG).one()


def _domains(m):
    db.session.expire_all()
    return {g.domain_key for g in UserMembershipAccessDomainGrant.query.filter_by(user_membership_id=m.id) if g.domain_key != "FIELD_ONLY"}


def test_each_preset_sets_exactly_its_controls_and_moves_cleanly_between_presets(world):
    ca, m = world["ca"], _member()
    expect = {"COMPANY_MANAGER": ({ACCESS_DOMAIN_COMPANY_MANAGEMENT, ACCESS_DOMAIN_PROJECT_PERFORMANCE}, False),
              "PROJECT_MANAGER": ({ACCESS_DOMAIN_PROJECT_PERFORMANCE}, False),
              "FIELD_CREW": (set(), True), "OFFICE": (set(), False), "FIELD_CREW ": (set(), True)}
    for key, (domains, field_only) in expect.items():
        _fresh()
        r = ca.post(f"/settings/people/{m.id}/role", data={"preset": key.strip()}, follow_redirects=True)
        assert r.status_code == 200 and b"Role set to" in r.data
        db.session.expire_all()
        assert _domains(m) == domains and membership_is_field_only(db.session.get(UserMembership, m.id)) is field_only
    from app.services.people_access import preset_of
    assert preset_of(db.session.get(UserMembership, m.id)) == "FIELD_CREW"
    actions = [e.action for e in PeopleAccessEvent.query.filter_by(membership_id=m.id)]
    assert "ACCESS_GIVEN" in actions and "ACCESS_REMOVED" in actions and "FIELD_ONLY_MARKED" in actions
    assert "FIELD_ONLY_CLEARED" in actions  # every step lands in the person's history


def test_a_field_crew_preset_removes_office_controls_and_the_page_shows_the_role(world):
    ca, m = world["ca"], _member("Sam Foreman")
    _fresh(); ca.post(f"/settings/people/{m.id}/role", data={"preset": "COMPANY_MANAGER"})
    _fresh(); ca.post(f"/settings/people/{m.id}/role", data={"preset": "FIELD_CREW"})
    assert _domains(m) == set()
    _fresh()
    page = ca.get(f"/settings/people/{m.id}").data.decode()
    assert 'data-role-preset="FIELD_CREW"' in page and "Field crew" in page


def test_unknown_self_and_administrator_targets_are_refused_and_change_nothing(world):
    ca, m = world["ca"], _member("Ann Office")
    _fresh(); r = ca.post(f"/settings/people/{m.id}/role", data={"preset": "SUPERUSER"}, follow_redirects=True)
    assert b"Choose one of the listed roles." in r.data and _domains(m) == set()
    own = UserMembership.query.filter_by(organization_id=ORG).order_by(UserMembership.id).first()
    _fresh(); r = ca.post(f"/settings/people/{own.id}/role", data={"preset": "FIELD_CREW"}, follow_redirects=True)
    assert not membership_is_field_only(db.session.get(UserMembership, own.id))


def test_another_company_cannot_apply_a_role_to_this_companys_person(world):
    cb, m = world["cb"], _member("Zed Office")
    _fresh(); assert cb.post(f"/settings/people/{m.id}/role", data={"preset": "FIELD_CREW"}).status_code == 404
    assert _domains(m) == set() and not membership_is_field_only(db.session.get(UserMembership, m.id))


def test_a_non_administrator_cannot_set_roles(world, app):
    from app.services.people_access import PeopleAccessError, apply_role_preset
    m, other = _member("Lee Office"), _member("Kim Office")
    with pytest.raises(PeopleAccessError):
        apply_role_preset(organization_id=ORG, membership_id=m.id, actor=other.user, preset_key="PROJECT_MANAGER")
    assert _domains(m) == set()
