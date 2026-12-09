"""Project home (Joel, 9 Dec 2026): Project documents button, Back to project on the documents page, the two health
bars, and the sidebar that stays open. Synthetic data only."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from app.services import project_health as ph
from tests.documents_support import STAFF, app, make_world, signed_in  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def test_home_has_documents_button_and_health_bars(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    page = staff.get(f"/projects/{world['project'].id}").get_data(as_text=True)
    assert "data-project-documents-button" in page
    assert "data-project-health" in page


def test_documents_page_has_back_to_project(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    page = staff.get(f"/projects/{pid}/documents").get_data(as_text=True)
    assert "data-documents-back-to-project" in page
    assert f'href="/projects/{pid}"' in page


def test_health_status_bands(monkeypatch):
    def run(budget, actual, gm=None, est=None):
        monkeypatch.setattr(ph, "assemble_monitor_v1", lambda p, o: {
            "current_authorized_estimated_cost": Decimal(budget), "actual_direct_cost_to_date": actual and Decimal(actual),
            "actual_to_date_gm": gm, "estimated_gm": est})
        return ph.assemble_project_health(object(), "org")
    assert run("1000", "500")["status"] == ph.GREEN
    assert run("1000", "850")["status"] == ph.YELLOW
    assert run("1000", "1000")["status"] == ph.YELLOW
    assert run("1000", "1001")["status"] == ph.RED
    assert run("1000", "400", Decimal("0.10"), Decimal("0.19"))["status"] == ph.YELLOW
    none = run("1000", None)
    assert none["status"] == ph.NONE and none["used_pct"] == 0
    assert run("1000", "2500")["bar_pct"] == 100


def test_sidebar_has_no_forced_collapse():
    js = (Path(__file__).resolve().parents[1] / "app/static/js/shell.js").read_text()
    assert "min-width: 901px" not in js


def test_home_shows_glance_and_never_fails(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    page = staff.get(f"/projects/{world['project'].id}")
    assert page.status_code == 200
    text = page.get_data(as_text=True)
    assert "data-glance-money" in text and "data-glance-changes" in text and "data-glance-week" in text


def test_uncovered_spend():
    from app.services.project_overview import uncovered_spend
    assert uncovered_spend({"budget": Decimal("100"), "actual": Decimal("130")}) == Decimal("30")
    assert uncovered_spend({"budget": Decimal("100"), "actual": Decimal("90")}) == Decimal("0")
    assert uncovered_spend({"budget": None, "actual": None}) is None
