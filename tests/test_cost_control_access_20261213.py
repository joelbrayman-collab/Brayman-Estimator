"""Cost Control access (Design Standard V1, 13 Dec 2026): the Costs tab of Project Home and its figures are shown only to a person
the existing rules allow (Owner, System Administrator, or the PROJECT_PERFORMANCE grant). In the Practice (training) company
Cora Costs holds the grant and Olivia Office does not. Synthetic data only; no new permission rule."""

from __future__ import annotations

import pytest
from flask import g

from app import create_app, db
from app.models import Project
from app.services.financial_access import can_view_project_economics
from app.services.organizations import DEFAULT_ORGANIZATION_ID
from app.training import environment

pytestmark = pytest.mark.no_office_auth
PW = {k: f"Synthetic-{k}-training-1" for k in ("ben", "olivia", "kevin", "liam", "cora", "darcy", "pat")}


@pytest.fixture
def app():
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "SECRET_KEY": "t",
                              "WTF_CSRF_ENABLED": False, "TRAINING_ENVIRONMENT": True})
    with application.app_context():
        db.create_all()
        environment.build(application, PW)
        yield application
        db.session.remove()
        db.drop_all()


def _email(key):
    return next(e for k, _n, e, *_ in environment.OFFICE_PEOPLE if k == key)


def _project_page(app, key):
    g.pop("_login_user", None)
    client = app.test_client()
    assert client.post("/login", data={"email": _email(key), "password": PW[key]}).status_code == 302
    pid = Project.query.order_by(Project.id).first().id
    g.pop("_login_user", None)
    return client.get(f"/projects/{pid}")


@pytest.mark.parametrize("key,sees", [("cora", True), ("ben", True), ("olivia", False)])
def test_costs_tab_and_money_figures_follow_the_existing_rule(app, key, sees):
    r = _project_page(app, key)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert ('data-hub-tab="costs"' in html) is sees
    assert ('id="ts-money"' in html) is sees
    assert ("Original Estimated Direct Cost" in html) is sees


def test_cora_holds_the_grant_and_it_widens_nothing_else(app):
    from app.models import User
    from app.services.financial_access import can_view_employee_cost
    cora = User.query.filter_by(email=_email("cora")).one()
    olivia = User.query.filter_by(email=_email("olivia")).one()
    assert can_view_project_economics(cora, DEFAULT_ORGANIZATION_ID)
    assert not can_view_project_economics(olivia, DEFAULT_ORGANIZATION_ID)
    assert not can_view_employee_cost(cora, DEFAULT_ORGANIZATION_ID)
