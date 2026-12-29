"""The saved estimate versus the project pricing preview: explained where the numbers prove it, flagged where they do not. Synthetic only."""
from __future__ import annotations

from decimal import Decimal as D

import pytest
from lxml import html

from app import db
from app.models import Client, Project
from app.services import create_estimate
from app.services.estimate_builder import add_manual_line, create_section, update_version_pricing
from app.services import estimate_economics as EE
from tests.auth_fixtures import login_office_user
from tests.test_accounting_quickbooks import ORG, OFFICE, app, people  # noqa: F401
from tests.test_customer_estimate_approval import env  # noqa: F401,F811

pytestmark = pytest.mark.no_office_auth


def _version(people, *, cost=10000, markup=0, overhead=0, profit=0, number="EST-P92"):
    client = Client(name="Preview (synthetic)", email="p@example.invalid", organization_id=ORG)
    db.session.add(client)
    db.session.flush()
    project = Project(name="Preview job", client_id=client.id, organization_id=ORG, status="Active", address="1 Test Lane")
    db.session.add(project)
    db.session.commit()
    estimate = create_estimate(project_id=project.id, estimate_number=number, title="Deck", organization_id=ORG)
    version = estimate.current_version
    section = create_section(version, name="Work")
    add_manual_line(section, line_type="Custom", description="Framing", quantity=1, unit="ls", unit_cost=cost, markup_percent=markup)
    update_version_pricing(version, overhead_percent=overhead, profit_percent=profit, tax_percent=13)
    return estimate, version


def _page(app, estimate, version):
    c = app.test_client()
    login_office_user(c, OFFICE[0], OFFICE[1])
    r = c.get(f"/estimates/{estimate.id}/versions/{version.id}")
    assert r.status_code == 200, r.status_code
    return html.fromstring(r.data), r.data.decode()


def test_twenty_percent_margin_on_ten_thousand_cost_is_explained_as_margin_not_markup_and_the_saved_figure_is_named(app, people):
    estimate, version = _version(people)
    EE.set_project_pricing(version, actor="t", margin_percent=D("20"), reason="synthetic")
    db.session.commit()
    gap = EE.preview_gap(version)
    assert gap["cause"] == "margin" and gap["saved"] == D("10000.00") and gap["preview"] == D("12500.00")
    tree, text = _page(app, estimate, version)
    (note,) = tree.xpath("//*[@data-pricing-gap='margin']")
    words = " ".join(note.text_content().split())
    assert "Saved $10,000.00 before HST; preview $12,500.00." in words
    assert "not a markup on cost" in words and "cost ÷ (1 − 20%) = $12,500.00" in words
    assert "approve the costing and apply pricing" in words
    assert "$12,500.00" in text  # the Project pricing panel's selling price is still shown beside it


def test_a_difference_that_is_not_the_margin_formula_is_flagged_but_never_explained_as_margin(app, people):
    # a line that already carries its own profit (embedded) and a target margin: the numbers are not "cost only", so no cause is claimed
    estimate, version = _version(people, markup=10, number="EST-P92B")
    EE.set_project_pricing(version, actor="t", margin_percent=D("20"), reason="synthetic")
    db.session.commit()
    gap = EE.preview_gap(version)
    assert gap is not None and gap["cause"] == "differs"
    tree, _ = _page(app, estimate, version)
    (note,) = tree.xpath("//*[@data-pricing-gap='differs']")
    words = " ".join(note.text_content().split())
    assert "These two figures are different" in words and "target gross margin" not in words and "not a markup" not in words
    assert f"Saved ${gap['saved']:,.2f}" in words and f"preview ${gap['preview']:,.2f}" in words


def test_priced_mixed_embedded_profit_job_shows_no_note_and_after_a_cost_change_the_warning_and_a_difference_note_both_show(env):
    from tests.test_customer_estimate_approval import env as _env  # noqa: F401
    from tests.test_v2_review79 import _job
    from tests.test_v2_review83 import _change_price
    from app.presentation.contractor_copy import WORKING_COSTING_CHANGED
    from app.services import guided_estimating as G

    app, c, users, project, version = _job(env, "Synthetic preview92 mixed")
    version = G.current_version(G.get_guided(ORG, project.id))
    assert EE.economics(version)["applied"] and EE.preview_gap(version) is None  # embedded and added profit, priced: figures agree
    url = f"/estimates/{version.estimate_id}/versions/{version.id}"
    page = c["owner"].get(url, status=200)
    assert "data-pricing-gap" not in page
    _change_price(c, project)
    version = G.current_version(G.get_guided(ORG, project.id))
    page = c["owner"].get(f"/estimates/{version.estimate_id}/versions/{version.id}", status=200)
    gap = EE.preview_gap(version)
    assert gap is not None and gap["cause"] == "differs"  # embedded profit is never described as a plain margin
    assert 'data-pricing-gap="differs"' in page and "target gross margin, which is a share" not in page
    assert WORKING_COSTING_CHANGED in " ".join(page.split())  # the genuine mismatch warning is kept
