"""Shared polish foundation — presentation only."""

from app import create_app, db
from app.models import Client, Project
from app.navigation import NAV_ITEMS, NAV_SECTIONS
from app.services.organization_crew import create_crew
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization
from tests.auth_fixtures import ensure_office_user, login_office_user


def _app():
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-uat3-polish",
            "WTF_CSRF_ENABLED": False,
        }
    )
    return application


def test_brand_is_not_in_the_daily_menu():
    titles = [item["title"] for section in NAV_SECTIONS for item in section["links"]]
    endpoints = {item["endpoint"] for item in NAV_ITEMS}
    assert "Brand" not in titles
    assert "settings.brand_profile" not in endpoints
    # Task-First UX (31 Oct 2026): the Company group became the Admin gear (settings, people, crews, policies) and
    # More (help); Suppliers and Accounting are inside Purchasing and Time & Money. Brand is still not a menu item.
    from app.navigation import ADMIN_SECTIONS

    company = next(row for row in ADMIN_SECTIONS if row["title"] == "Company")
    assert [item["title"] for item in company["links"]][:3] == ["Company profile", "People & Access", "Crews"]
    assert "Brand" not in [item["title"] for row in ADMIN_SECTIONS for item in row["links"]]


def test_home_and_projects_keep_their_presentation():
    application = _app()
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        client_row = Client(
            name="Oak Client",
            company="Oak Co",
            organization_id=DEFAULT_ORGANIZATION_ID,
        )
        db.session.add(client_row)
        db.session.flush()
        db.session.add(
            Project(
                name="Oak House",
                client_id=client_row.id,
                organization_id=DEFAULT_ORGANIZATION_ID,
                status="Lead",
            )
        )
        db.session.commit()
        http = application.test_client()
        login_office_user(http)
        home = http.get("/").get_data(as_text=True)
        projects = http.get("/projects/").get_data(as_text=True)
        db.session.remove()
        db.drop_all()
    assert "home-greeting" in home
    assert "home-counts" in home
    assert "home-start" in home
    assert "home-calendar" in home
    assert "projects-row" in projects
    assert "projects-intro" in projects
    assert 'aria-label="Settings"' not in home
    assert "header-company" in home
    assert 'href="/settings/brand-profile"' in home


def test_clients_use_the_shared_header_and_register_table():
    application = _app()
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        db.session.add(
            Client(
                name="Maple Client",
                company="Maple Co",
                email="maple@example.com",
                phone="613-555-0101",
                organization_id=DEFAULT_ORGANIZATION_ID,
            )
        )
        db.session.commit()
        http = application.test_client()
        login_office_user(http)
        html = http.get("/clients/").get_data(as_text=True)
        db.session.remove()
        db.drop_all()
    if 'data-ds="1"' in html:
        assert 'class="ds-page-header"' in html
        assert '<h1 class="page-title">Clients</h1>' in html
    else:
        assert 'class="page-header"' in html
        assert '<h1 class="header-page-title">Clients</h1>' in html
    assert "People and companies you build jobs for." in html
    assert ("ch-btn-primary" in html or html.count("button-primary") == 1)
    assert 'href="/clients/new"' in html
    assert "register-table" in html
    assert "Maple Client" in html
    assert ">CRM<" not in html
    assert "data-table" not in html
    assert ">Open<" not in html


def test_crews_use_the_shared_register_without_an_action_column():
    application = _app()
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        crew = create_crew(name="Foundation crew", organization_id=DEFAULT_ORGANIZATION_ID)
        http = application.test_client()
        login_office_user(http)
        from app.models import Organization, UserMembership

        readonly = http.get("/settings/crews").get_data(as_text=True)
        assert "View only" in readonly and "Add crew" not in readonly
        org = db.session.get(Organization, DEFAULT_ORGANIZATION_ID)
        org.instance_owner_membership_id = UserMembership.query.filter_by(organization_id=org.id).one().id
        db.session.commit()
        html = http.get("/settings/crews").get_data(as_text=True)
        db.session.remove()
        db.drop_all()
    assert 'class="page-header"' in html
    assert html.count("button-primary") == 1
    assert "Add crew" in html
    assert "register-row" in html
    assert f'href="/settings/crews/{crew.id}"' in html
    assert "Foundation crew" in html
    assert "Active" in html
    assert ">Open<" not in html
    assert ">Settings<" not in html
    assert "data-table" not in html


def test_company_calendar_sits_in_the_compact_greeting_row():
    """Joel, 15 Oct 2026: Company Calendar beside the start of a project on Home. Joel, 27 Oct 2026 (Project
    Creation UX, compact Home): it now sits in the greeting row at the top — still once, above Attention (first, per
    the Magnificent Seven) and the one band of guided starts."""
    from pathlib import Path

    page = (Path(__file__).resolve().parents[1] / "app" / "templates" / "dashboard.html").read_text()
    top = page.index("data-home-top")
    calendar = page.index("home-calendar hc-calendar")
    strip = page.index("data-wizard-home")  # approved Company Home order: welcome, Get to Work, Your Priorities
    attention = page.index("data-needs-attention")
    assert page.count("home-calendar hc-calendar") == 1
    assert top < calendar < strip < attention
    assert page.index("</section>", top) < strip  # the greeting row is its own compact section
