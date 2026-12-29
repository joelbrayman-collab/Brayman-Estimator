"""V2-017: a project is linked to one of its customer's saved sites and the link persists. Synthetic data only."""
from __future__ import annotations

import pytest

from app import db
from app.models import Client, Project
from app.models.company_admin import ClientLocation
from app.services.organizations import DEFAULT_ORGANIZATION_ID as ORG
from tests.test_v2_016_customer_contacts_sites import _fresh, world, app  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _site(client_id, label, street, org=ORG):
    row = ClientLocation(organization_id=org, client_id=client_id, label=label, street_address=street, city="Guelph",
                         province_state="ON", is_service=True)
    db.session.add(row)
    db.session.commit()
    return row


def _project(client_id, name="Synthetic job", org=ORG):
    p = Project(organization_id=org, name=name, client_id=client_id, address="1 Printed Rd")
    db.session.add(p)
    db.session.commit()
    return p


def test_start_a_project_here_creates_a_project_linked_to_that_site(world):
    ca, a = world["ca"], world["a"]
    warehouse = _site(a, "Warehouse", "10 Dock St")
    _fresh()
    page = ca.get(f"/projects/new?client_id={a}&site_id={warehouse.id}").data.decode()
    assert 'name="site_id"' in page and f'value="{warehouse.id}"' in page
    _fresh()
    r = ca.post("/projects/new", data={"name": "Dock repair", "client_id": str(a), "address": "10 Dock St, Guelph",
                                          "site_id": str(warehouse.id), "status": "Lead"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.get_data(as_text=True)[:300]
    db.session.expire_all()
    project = Project.query.filter_by(name="Dock repair", organization_id=ORG).one()
    assert project.client_location_id == warehouse.id
    _fresh()
    assert "Warehouse" in ca.get(f"/projects/{project.id}").data.decode()


def test_a_site_of_another_customer_or_company_is_never_linked(world):
    ca, a, b = world["ca"], world["a"], world["b"]
    other_client = Client(organization_id=ORG, name="Other Homes (A2)")
    db.session.add(other_client)
    db.session.commit()
    foreign = _site(other_client.id, "Their yard", "9 Elm")
    from app.models import Organization
    org_b = Client.query.get(b).organization_id
    theirs = _site(b, "B site", "1 B St", org=org_b)
    project = _project(a)
    for bad in (foreign.id, theirs.id, "abc"):
        _fresh()
        r = ca.post(f"/projects/{project.id}/site", data={"site_id": str(bad)}, follow_redirects=True)
        assert b"Choose one of this customer" in r.data
        db.session.expire_all()
        assert db.session.get(Project, project.id).client_location_id is None
    # The other company cannot reach this project at all.
    _fresh()
    assert world["cb"].post(f"/projects/{project.id}/site", data={"site_id": ""}).status_code == 404
    assert world["cb"].get(f"/projects/{project.id}/site").status_code == 404


def test_choose_change_and_clear_the_site_and_the_printed_address_never_moves(world):
    ca, a = world["ca"], world["a"]
    one, two = _site(a, "Office", "1 Main"), _site(a, "Warehouse", "2 Dock")
    project = _project(a)
    for site, label in ((one, "Office"), (two, "Warehouse")):
        _fresh()
        r = ca.post(f"/projects/{project.id}/site", data={"site_id": str(site.id)}, follow_redirects=True)
        assert f"This job is at {label}.".encode() in r.data
        db.session.expire_all()
        assert db.session.get(Project, project.id).client_location_id == site.id
    _fresh()
    page = ca.get(f"/projects/{project.id}/site").data.decode()
    assert "Office" in page and "Warehouse" in page and "data-project-site-select" in page
    _fresh()
    ca.post(f"/projects/{project.id}/site", data={"site_id": ""})
    db.session.expire_all()
    p = db.session.get(Project, project.id)
    assert p.client_location_id is None and p.address == "1 Printed Rd"


def test_correcting_the_client_clears_the_site_link(world):
    ca, a = world["ca"], world["a"]
    site = _site(a, "Warehouse", "2 Dock")
    other = Client(organization_id=ORG, name="Right Client")
    db.session.add(other)
    db.session.commit()
    project = _project(a)
    project.client_location_id = site.id
    db.session.commit()
    _fresh()
    ca.post(f"/projects/{project.id}/client", data={"client_id": str(other.id)}, follow_redirects=True)
    db.session.expire_all()
    p = db.session.get(Project, project.id)
    assert p.client_id == other.id and p.client_location_id is None


def test_the_migration_adds_one_nullable_column_and_is_rerunnable(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.script import ScriptDirectory
    from tests.test_supplier_po_cancel_delivered import _config

    cfg = _config(tmp_path / "site.db")
    assert ScriptDirectory.from_config(cfg).get_revision("m2e5f8b1c4d6").down_revision == "l1d4e7a0b3c5"
    from app import create_app
    application = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'site.db'}"})
    with application.app_context():
        engine = db.engine
        command.upgrade(cfg, "l1d4e7a0b3c5")
        before = {c["name"] for c in sa.inspect(engine).get_columns("projects")}
        command.upgrade(cfg, "m2e5f8b1c4d6")
        after = {c["name"]: c for c in sa.inspect(engine).get_columns("projects")}
        assert set(after) - before == {"client_location_id"} and after["client_location_id"]["nullable"]
        command.upgrade(cfg, "m2e5f8b1c4d6")


def test_the_recipient_and_job_site_lesson_is_in_contractor_module_17(app):
    from app.training.content import modules, uat_cases

    c17 = next(m for m in modules() if m.key == "c17")
    lesson = next(l for l in c17.lessons if l.key == "c17-recipients-and-job-site")
    text = " ".join(s.do + s.expect + s.where for s in lesson.steps)
    for needle in ("Send to", "Bill to", "Saved site", "locked"):
        assert needle in text
    assert any(c.key == "uat-c17-recipients-site" and c.module_key == "c17" for c in uat_cases())


def test_billing_only_site_cannot_start_or_receive_a_project_from_a_stale_form(world):
    ca, a = world["ca"], world["a"]
    site = _site(a, "Billing desk", "42 Test St")
    project = _project(a)
    sid, pid = site.id, project.id
    site.is_billing, site.is_service = True, False
    db.session.commit()
    _fresh()
    assert b'data-project-site-id' not in ca.get(f"/projects/new?client_id={a}&site_id={sid}").data
    _fresh()
    assert b"Billing desk" not in ca.get(f"/projects/{pid}/site").data
    _fresh()
    data = {"site_id": str(sid), "client_id": str(a), "name": "Stale site", "status": "Lead", "address": "42 Test St"}
    assert b"billing only" in ca.post("/projects/new", data=data).data
    _fresh()
    ca.post(f"/projects/{pid}/site", data={"site_id": str(sid)})
    db.session.expire_all()
    assert db.session.get(Project, pid).client_location_id is None
    assert Project.query.filter_by(name="Stale site", organization_id=ORG).count() == 0
    db.session.get(ClientLocation, sid).is_service = True
    db.session.commit()
    _fresh()
    assert ca.post("/projects/new", data=data).status_code in (302, 303)
    assert Project.query.filter_by(name="Stale site", organization_id=ORG).one().client_location_id == sid


@pytest.mark.parametrize("removed", [False, True])
def test_unavailable_current_site_stays_linked_until_explicitly_cleared(world, removed):
    ca, a = world["ca"], world["a"]
    site = _site(a, "Former site", "1 Test St")
    project = _project(a)
    sid, pid = site.id, project.id
    project.client_location_id = sid
    site.is_active, site.is_billing, site.is_service = not removed, True, False
    db.session.commit()
    url = f"/projects/{pid}/site"
    _fresh()
    assert b'<option value="keep" selected>' in ca.get(url).data
    for data in ({"site_id": "keep"}, {}, {"site_id": str(sid)}):
        _fresh()
        ca.post(url, data=data)
        db.session.expire_all()
        assert db.session.get(Project, pid).client_location_id == sid
    _fresh()
    ca.post(url, data={"site_id": ""})
    db.session.expire_all()
    assert db.session.get(Project, pid).client_location_id is None
