"""Standalone office access to the preserved Employment vs Entrepreneurship page."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from app import create_app, db
from app.models.client import Client
from app.models.estimate import Estimate, EstimateLineItem
from app.models.project import Project
from app.navigation import MORE_SECTIONS, NAV_SECTIONS
from app.services.organizations import ensure_default_organization
from tests.auth_fixtures import ensure_office_user, login_office_user
from tests.browser_process import run_node_browser_test

ROOT = Path(__file__).resolve().parents[1]
# Outer limit for the Node browser run (3 Nov 2026): above the page server's 120 s start limit plus the walk, so the
# script's own failure, with the server's output, is reported rather than a bare timeout.
BROWSER_RUN_TIMEOUT = 300
PACKAGE = ROOT / "calculation-engines" / "employment-vs-entrepreneurship"
PAGE = (
    PACKAGE
    / "website-source"
    / "public"
    / "employment-vs-entrepreneurship"
    / "index.html"
)
TEST = PACKAGE / "website-source" / "tests" / "employment-calculator.test.mjs"
PRESERVED = {
    PAGE: "41f449de2a148a4f26b89cf52d6e878052a97d61e341f8a3fac8b5586e5fa295",
    TEST: "d2ae8e1acff5313e483ac39a4c13fdd59a7ac00d75ae564a426f6b6e8b10d4cd",
}


@pytest.fixture
def calculator_app():
    """A test app whose context is popped afterwards (6 Nov 2026: _app() pushed a context and never popped it, so
    the app outlived its test and every later test in the same worker ran inside it; its temporary folders were
    still in the temporary folder after a parallel run)."""
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-key",
        }
    )
    context = application.app_context()
    context.push()
    db.create_all()
    ensure_default_organization()
    yield application
    db.session.remove()
    context.pop()


def test_preserved_employment_files_match_the_recovered_archive():
    for path, digest in PRESERVED.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    page = PAGE.read_text()
    assert "function calc()" in page
    assert "CalibraytAI Employment vs. Entrepreneurship" in page
    assert "rectangular_prism" not in page


def test_employment_calculator_is_in_the_calculators_section():
    # Task-First UX (Joel's mandate, 31 Oct 2026): the calculators left the sidebar for More › Calculators (and open
    # from the work item on a project). Every calculator is still listed, in the same order, one click away.
    section = next(row for row in MORE_SECTIONS if row["title"] == "Calculators")
    titles = [item["title"] for item in section["links"]]
    assert titles == [
        "Concrete calculator",
        "Stair calculator",
        "ICF wall calculator",
        "Employment vs Entrepreneurship",
        "Wall framing calculator",
        "Footing calculator",
        "Roofing calculator",
        "Siding calculator",
        "Drywall calculator",
        "Flooring calculator",
    ]


def test_employment_calculator_requires_office_sign_in(calculator_app):
    application = calculator_app
    client = application.test_client()
    anonymous = client.get("/calculators/employment-vs-entrepreneurship")
    assert anonymous.status_code == 302
    assert "/login" in anonymous.headers["Location"]
    db.session.remove()
    db.drop_all()


def test_signed_in_contractor_opens_the_preserved_page_without_a_project(calculator_app):
    application = calculator_app
    client = application.test_client()
    ensure_office_user()
    login_office_user(client)
    before_lines = EstimateLineItem.query.count()
    before_projects = Project.query.count()
    before_clients = Client.query.count()
    before_estimates = Estimate.query.count()
    response = client.get("/calculators/employment-vs-entrepreneurship")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    # Preserve 1.1 alongside the office correction.
    assert hashlib.sha256(response.data).hexdigest() == "bd54de7ddecaa055ef36682e53a444fe93c00c7e9618e6d81b2853c17fa09422"
    prior = (PACKAGE / "v1.1.1" / "index.html").read_bytes()
    assert prior.split(b"<script>", 1)[1].split(b"</script>", 1)[0] == response.data.split(b"<script>", 1)[1].split(b"</script>", 1)[0]
    assert hashlib.sha256(prior).hexdigest() == "aec86d9c3923cf39dbe7e6eee8b00eb9a53912d5f41faee02afec2ab2a7fba00"
    assert hashlib.sha256((PACKAGE / "v1.1" / "index.html").read_bytes()).hexdigest() == "4c5388482d596a9f10309903a0b17e13298af5e974f985023378de1c3c0250c3"
    assert "Employment" in html
    assert "id='wage'" in html
    assert "Winter protection / heat" in html
    assert EstimateLineItem.query.count() == before_lines
    assert Project.query.count() == before_projects
    assert Client.query.count() == before_clients
    assert Estimate.query.count() == before_estimates
    refused = client.post("/calculators/employment-vs-entrepreneurship", data={})
    assert refused.status_code == 405
    db.session.remove()
    db.drop_all()


def test_recovered_employment_calculator_tests():
    node = shutil.which("node") or "/opt/homebrew/bin/node"
    engine = subprocess.run(
        [node, "--test", str(TEST)],
        cwd=PACKAGE,
        check=False,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert engine.returncode == 0, engine.stdout + engine.stderr
    browser = run_node_browser_test(
        [node, "--test", "--test-force-exit", str(PACKAGE / "tests" / "office-page-browser.mjs")],
        cwd=PACKAGE,
        timeout=BROWSER_RUN_TIMEOUT,
    )
    assert browser.returncode == 0, browser.stdout + browser.stderr
