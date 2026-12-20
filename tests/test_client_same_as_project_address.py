"""Customer form: "Same as the project address" button (Joel, 20 Dec 2026). Synthetic data only."""

from __future__ import annotations

import pytest

from app import db
from app.models import Project
from app.models.project import ProjectLocation
from tests.documents_support import STAFF, app, make_world, signed_in  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _page(app, with_location=True):
    world = make_world()
    project = world["project"]
    client_id = project.client_id
    if with_location:
        db.session.add(ProjectLocation(project_id=project.id, organization_id=project.organization_id,
                                       street="3415 Roger Stevens Road", municipality="North Gower",
                                       province_state="Ontario", postal_zip="K0A 2T0", country="Canada"))
        db.session.commit()
    staff = signed_in(app, STAFF)
    return staff.get(f"/clients/{client_id}").get_data(as_text=True), project


def test_button_offers_the_project_address(app):
    page, project = _page(app)
    assert "data-same-as-project" in page
    assert "Same as the project address" in page
    assert 'data-street_address="3415 Roger Stevens Road"' in page
    assert 'data-city="North Gower"' in page and 'data-postal_code="K0A 2T0"' in page
    assert 'data-province_state="Ontario"' in page and 'data-country="Canada"' in page


def test_no_button_when_the_project_has_no_address(app):
    world = make_world()
    project = world["project"]
    project.address = ""
    db.session.commit()
    staff = signed_in(app, STAFF)
    page = staff.get(f"/clients/{project.client_id}").get_data(as_text=True)
    assert "data-same-as-project" not in page


def test_new_customer_form_has_no_button(app):
    make_world()
    staff = signed_in(app, STAFF)
    assert "data-same-as-project" not in staff.get("/clients/new").get_data(as_text=True)
