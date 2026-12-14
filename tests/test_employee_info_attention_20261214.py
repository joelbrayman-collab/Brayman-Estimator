"""Employee form: email and address may be left blank, and Needs your Attention chases what is missing
(Joel, 14 Dec 2026). Name, mobile number and wage stay mandatory; the FG-038 default is unchanged."""

from __future__ import annotations

import pytest

from app.models.person import OrganizationPerson
from app.services.needs_attention import PROVIDERS, assemble
from app.services.organization_people import PersonAuthorityError, create_person
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_person_identity_fg038 import _make_owner, _member, _person_kwargs, app  # noqa: F401


def _quick(owner, **overrides):
    kwargs = _person_kwargs(address="", email_address="", **overrides)
    return create_person(actor=owner, require_contact=False, **kwargs)


def _items(viewer):
    return [i for i in assemble(ORG, viewer)["items"] if i["provider"] == "employee_info_needed"]


def test_blank_email_and_address_are_saved_empty_when_contact_is_optional(app):
    owner, _ = _make_owner()
    identity = _quick(owner)
    person = OrganizationPerson.query.get(identity.id)
    assert person.email_address == "" and person.address == ""
    assert person.mobile_number


def test_default_still_requires_address_and_email(app):
    owner, _ = _make_owner()
    with pytest.raises(PersonAuthorityError, match="Address is required"):
        create_person(actor=owner, **_person_kwargs(address=""))
    with pytest.raises(PersonAuthorityError, match="Email address is required"):
        create_person(actor=owner, **_person_kwargs(email_address=""))


def test_mobile_and_name_stay_mandatory_even_when_contact_is_optional(app):
    owner, _ = _make_owner()
    with pytest.raises(PersonAuthorityError, match="Mobile number is required"):
        _quick(owner, mobile_number=" ")
    with pytest.raises(PersonAuthorityError, match="Full name is required"):
        _quick(owner, full_name=" ")


def test_a_bad_email_is_still_refused_when_one_is_given(app):
    owner, _ = _make_owner()
    with pytest.raises(PersonAuthorityError, match="Email address is required"):
        create_person(actor=owner, require_contact=False, **_person_kwargs(email_address="not-an-email"))


def test_the_attention_list_names_what_each_active_employee_is_missing(app):
    owner, _ = _make_owner()
    identity = _quick(owner)
    items = _items(owner)
    assert len(items) == 1
    item = items[0]
    assert identity.full_name in item["what"]
    assert "email" in item["why"] and "address" in item["why"] and "cost profile" in item["why"]
    assert "mobile number" not in item["why"]
    assert f"/settings/people/employees/{identity.id}" in item["href"]
    assert any(p.key == "employee_info_needed" and p.scope == "owner_admin" for p in PROVIDERS)


def test_an_inactive_employee_is_not_listed(app):
    owner, _ = _make_owner()
    identity = _quick(owner)
    OrganizationPerson.query.get(identity.id).is_active = False
    from app import db
    db.session.commit()
    assert _items(owner) == []


def test_an_office_member_who_is_not_owner_or_admin_does_not_see_it(app):
    owner, _ = _make_owner()
    _quick(owner)
    staff, _m = _member(email="office.staff@example.invalid", password="Correct-Horse-9!", display_name="Office Staff")
    assert _items(staff) == []
