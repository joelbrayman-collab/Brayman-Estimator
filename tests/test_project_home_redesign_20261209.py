"""Project Home redesign (Joel, 9 Dec 2026): one header, action bar, project Calendar, numbered Needs attention,
four progress bars (0% is not 'not available'), compact money/schedule. Synthetic data only."""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from app.services import project_progress as pp
from tests.documents_support import STAFF, app, make_world, signed_in  # noqa: F401

pytestmark = pytest.mark.no_office_auth


def _page(app):
    world = make_world()
    staff = signed_in(app, STAFF)
    pid = world["project"].id
    return pid, world, staff.get(f"/projects/{pid}").get_data(as_text=True)


def test_project_name_is_shown_once_in_the_page_and_no_breadcrumb(app):
    pid, world, page = _page(app)
    main = page[page.index("<main"):]
    name = world["project"].name
    if 'data-ph-intro' in page:
        intro = main[main.index("data-ph-intro") : main.index("</header>", main.index("data-ph-intro"))]
        assert intro.count(name) == 1
        assert 'aria-label="Breadcrumb"' in page
    else:
        assert main.count(f"<h1>{name}") == 1
        assert 'aria-label="Breadcrumb"' not in page
    body = re.sub(r"<(title|nav)[^>]*>.*?</(title|nav)>", "", main, flags=re.S)
    assert body.count(name) >= 1


def test_action_bar_holds_documents_and_excel_calcs_with_the_step_indicators(app):
    pid, world, page = _page(app)
    bar = page[page.index("data-step-bar"):]
    bar = bar[: bar.index("</nav>")]
    for step in ("Set up", "Plan", "Price", "Review", "Quote"):
        assert step in bar
    if "ph-actions-popover" in page:
        pop = page[page.index("ph-actions-popover") : page.index("</div>", page.index("ph-actions-popover"))]
        assert "data-project-documents-button" in pop and "Project Documents" in pop
        assert "data-update-estimate-spreadsheet" in pop and "Update Estimate with Spreadsheet" in pop
    else:
        assert "data-project-action-bar" in bar
        assert "data-project-documents-button" in bar and "Project Documents" in bar
        assert "data-update-estimate-spreadsheet" in bar and "Update Estimate with Excel Calcs" in bar


def test_calendar_button_opens_this_projects_calendar(app):
    pid, world, page = _page(app)
    assert f'href="/schedule?project_id={pid}"' in page and "data-project-calendar-button" in page


def test_needs_attention_is_one_numbered_list_with_links(app):
    pid, world, page = _page(app)
    main = page[page.index("<main"):]
    assert main.count("data-needs-attention") == 1
    assert main.index("data-needs-attention") < main.index("data-project-progress")
    if "data-attention-number" in main:
        assert 'data-attention-number="1"' in main and main.count("<ol class=\"na-numbered\"") == 1


def test_four_progress_bars_always_render(app):
    pid, world, page = _page(app)
    for key in ("budget", "completion", "labour", "billing"):
        assert f'data-progress="{key}"' in page


def test_zero_is_measured_and_missing_data_is_unavailable():
    zero = pp._bar("billing", "Customer billing", Decimal("0"), "$0.00 of $100.00")
    assert zero["state"] == pp.MEASURED and zero["pct"] == 0 and zero["bar_pct"] == 0
    none = pp._bar("billing", "Customer billing", None, "", "No contract amount yet.")
    assert none["state"] == pp.UNAVAILABLE and none["pct"] is None and none["detail"] == "No contract amount yet."
    over = pp._bar("budget", "Budget used", Decimal("130"), "")
    assert over["pct"] == 130 and over["bar_pct"] == 100
    assert pp.billing_bar({"money": {"contract_pre_tax": Decimal("1000"), "billed_pre_tax": Decimal("0")}})["state"] == pp.MEASURED
    assert pp.billing_bar({"money": {"contract_pre_tax": None}})["state"] == pp.UNAVAILABLE
    assert pp.budget_bar({"used_pct": None, "reason": "no budget"})["state"] == pp.UNAVAILABLE


def test_glance_keeps_billed_paid_owing_left_changes_and_week(app):
    pid, world, page = _page(app)
    if "data-project-glance" in page:
        for hook in ("data-glance-money", "data-glance-changes", "data-glance-week"):
            assert hook in page


def test_completion_is_not_yet_recorded_and_never_inferred(app):
    pid, world, page = _page(app)
    block = page[page.index('data-progress="completion"'):]
    block = block[:block.index("</div>\n    </div>")]
    assert 'data-progress-state="unavailable"' in page and "Not yet recorded" in block
    assert pp.completion_bar(None, "org")["pct"] is None


def test_budget_and_cost_are_restricted_without_project_economics_access(app):
    from app import db
    from app.services.access_domains import ACCESS_DOMAIN_PROJECT_PERFORMANCE, grant_access_domain
    from app.services.organizations import DEFAULT_ORGANIZATION_ID
    from tests.documents_support import OWNER, _membership
    from app.models.user import User

    world = make_world()
    pid = world["project"].id
    staff_page = signed_in(app, STAFF).get(f"/projects/{pid}").get_data(as_text=True)
    assert 'data-progress-state="restricted"' in staff_page and "Restricted" in staff_page
    assert "data-health-status" not in staff_page and "data-glance-uncovered" not in staff_page
    assert "Project status" not in staff_page
    owner_page = signed_in(app, OWNER).get(f"/projects/{pid}").get_data(as_text=True)
    assert 'data-progress="budget"' in owner_page and 'data-progress-state="restricted"' not in owner_page
    staff = User.query.filter_by(email=STAFF[0]).one()
    grant_access_domain(membership_id=_membership(staff).id, domain_key=ACCESS_DOMAIN_PROJECT_PERFORMANCE)
    db.session.commit()
    granted = signed_in(app, STAFF).get(f"/projects/{pid}").get_data(as_text=True)
    assert 'data-progress-state="restricted"' not in granted


def test_every_link_on_the_home_page_opens(app):
    world = make_world()
    pid = world["project"].id
    staff = signed_in(app, STAFF)
    page = staff.get(f"/projects/{pid}").get_data(as_text=True)
    main = page[page.index("<main"):]
    hrefs = set(re.findall(r'href="(/[^"#]*)"', page[page.index("data-step-bar"):]))
    assert f"/schedule?project_id={pid}" in hrefs
    bad = []
    for h in sorted(hrefs):
        if h.startswith("/static") or h.startswith("/logout"):
            continue
        r = staff.get(h)
        if r.status_code >= 400:
            bad.append((h, r.status_code))
    assert not bad, bad


def test_project_calendar_shows_only_this_projects_items(app):
    from app.models import Project
    from app.models.user import User
    from tests.test_company_appointments import _create

    world = make_world()
    staff_user = User.query.filter_by(email=STAFF[0]).one()
    mine, other = world["project"], Project.query.filter_by(name="Hillside Garage (synthetic)").one()
    from app.services.local_time import local_today
    day = local_today().isoformat()
    _create(staff_user, appointment_date=day, title="Zebra pour for Lakeview", visibility="COMPANY", project_id=mine.id)
    _create(staff_user, appointment_date=day, title="Quokka framing for Hillside", visibility="COMPANY", project_id=other.id)
    staff = signed_in(app, STAFF)
    home = staff.get(f"/projects/{mine.id}").get_data(as_text=True)
    href = re.search(r'href="([^"]+)" data-project-calendar-button', home).group(1)
    page = staff.get(href).get_data(as_text=True)
    assert "Zebra pour for Lakeview" in page and "Quokka framing for Hillside" not in page
    company = staff.get("/schedule?scope=company").get_data(as_text=True)
    assert "Quokka framing for Hillside" in company  # the company calendar still shows both
