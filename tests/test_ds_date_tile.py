"""Regression guard for Design Standard V1 shared calendar date icon component (.ds-date-tile)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app import create_app, db
from app.models import Client, Project
from app.models.schedule import SCHEDULE_STATUS_ACTIVE, WorkScheduleItem
from app.models.work_structure import ProjectWorkElement
from app.services.organizations import DEFAULT_ORGANIZATION_ID, ensure_default_organization


@pytest.fixture
def app():
    application = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "SECRET_KEY": "test-secret-ds-date-tile",
            "WTF_CSRF_ENABLED": False,
        }
    )
    with application.app_context():
        db.create_all()
        ensure_default_organization()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def test_company_home_and_project_home_render_approved_calendar_date_tiles(app, client):
    # Empty Company Home must still render the approved calendar date icon for Today/Tomorrow.
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'class="ds-date-tile ds-date-tile--warm ' in body
    assert 'data-ds-date-tile="' in body
    assert '<span class="ds-date-tile-month">' in body
    assert '<span class="ds-date-tile-day">' in body

    # Populated schedule renders today (is-today) and upcoming (is-upcoming) date tiles.
    with app.app_context():
        today = date.today()
        c = Client(name="Date Tile Client", organization_id=DEFAULT_ORGANIZATION_ID)
        db.session.add(c)
        db.session.flush()
        p = Project(
            name="Date Tile Project",
            client_id=c.id,
            organization_id=DEFAULT_ORGANIZATION_ID,
            status="Active",
        )
        db.session.add(p)
        db.session.flush()
        we = ProjectWorkElement(
            organization_id=DEFAULT_ORGANIZATION_ID,
            project_id=p.id,
            display_name="Foundation Pour",
            sort_order=1,
            status="ACTIVE",
        )
        db.session.add(we)
        db.session.flush()
        db.session.add(
            WorkScheduleItem(
                organization_id=DEFAULT_ORGANIZATION_ID,
                project_id=p.id,
                project_work_element_id=we.id,
                scheduled_start=today,
                scheduled_end=today + timedelta(days=2),
                status=SCHEDULE_STATUS_ACTIVE,
                created_by_display_name="Test User",
            )
        )
        db.session.commit()
        pid = p.id

    resp2 = client.get("/")
    assert resp2.status_code == 200
    body2 = resp2.get_data(as_text=True)
    assert f'datetime="{today.isoformat()}"' in body2
    assert "ds-date-tile--warm" in body2
    assert 'data-ds-date-tile="upcoming"' in body2

    # Project Home renders neutral variant date tile with today status + calendar icon link.
    resp3 = client.get(f"/projects/{pid}")
    assert resp3.status_code == 200
    body3 = resp3.get_data(as_text=True)
    assert "ds-date-tile--neutral" in body3
    assert 'data-ds-date-tile="today"' in body3
    assert f'datetime="{today.isoformat()}"' in body3
    assert "bi-calendar3" in body3
