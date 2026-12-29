"""Stairs calculator: Create New Project → Cancel must restore measurements and units (regression STAIRS621)."""

from __future__ import annotations

import threading

import playwright.sync_api as playwright
import pytest
from werkzeug.serving import make_server

from app import create_app, db
from app.services.organizations import ensure_default_organization
from tests.auth_fixtures import DEFAULT_OFFICE_EMAIL, DEFAULT_OFFICE_PASSWORD, ensure_office_user
from tests.browser_process import HERMETIC_CHROME_ARGS


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("stairs_carry") / "stairs.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SECRET_KEY": "stairs-carry",
            "WTF_CSRF_ENABLED": False,
        }
    )
    with app.app_context():
        db.create_all()
        ensure_default_organization()
        ensure_office_user()
        db.session.commit()
    httpd = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def _login(page, base):
    page.goto(f"{base}/login")
    page.fill("input[name=email]", DEFAULT_OFFICE_EMAIL)
    page.fill("input[name=password]", DEFAULT_OFFICE_PASSWORD)
    if page.locator('#opening-v1-skip').is_visible():
        page.locator('#opening-v1-skip').click()
    page.locator("form:has([name=password]) [type=submit]").first.click()
    page.wait_for_load_state()


@pytest.mark.parametrize("width", [390, 1440])
def test_stairs_cancel_restores_measurements(server, width):
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(args=HERMETIC_CHROME_ARGS)
        for unit, rise, run, expected in (
            ("Imperial", "108", "168", "7.20 in"),
            ("Metric", "2743", "4267", "182.9 mm"),
        ):
            context = browser.new_context(viewport={"width": width, "height": 840})
            context.route("**/*", lambda route: route.continue_()
                          if route.request.url.startswith(server + "/") else route.abort())
            page = context.new_page()
            _login(page, server)
            page.goto(f"{server}/calculators/stairs")
            stairs = page.locator("[data-stair-calculator]")
            stairs.get_by_role("button", name=unit, exact=True).click()
            page.locator("#total-rise").fill(rise)
            page.locator("#available-run").fill(run)
            result = stairs.locator(".tool-calculator-results")
            playwright.expect(result).to_contain_text(expected)
            layout = result.inner_text()
            page.locator("[data-new-project-button]").click()
            page.locator("a[data-carry-cancel]").click()
            playwright.expect(stairs.locator(".tool-calculator-unit .active")).to_have_text(unit)
            playwright.expect(page.locator("#total-rise")).to_have_value(rise)
            playwright.expect(page.locator("#available-run")).to_have_value(run)
            playwright.expect(result).to_have_text(layout, use_inner_text=True)
            context.close()
        browser.close()
