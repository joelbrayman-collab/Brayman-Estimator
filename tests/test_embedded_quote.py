from decimal import Decimal as D

import pytest
from app import db
from app.services import guided_estimating as G, internal_financial_summary as IFS
from app.services.estimate_costing import approve_all_costing
from app.services.estimate_economics import economics
from app.services.pricing_engine import apply_resolved_pricing_to_version, refresh_version_from_snapshot
from tests.test_guided_estimating import env, _build_new_home, _quote, _make_owner


@pytest.mark.parametrize("method", ["TRUE_GROSS_MARGIN", "LABOUR_AT_RATE_MATERIAL_MARGIN"])
def test_included_quote_does_not_stack(env, method):
    app, d, owner = env
    _make_owner(owner)
    if method == "LABOUR_AT_RATE_MATERIAL_MARGIN":
        from tests.test_internal_financial_summary import _brayman_pricing
        _brayman_pricing()
    project = _build_new_home(d)
    stage = d.stage(project, "roofing")
    line, quote = _quote(d, project, stage, reference="FIX-1", amount="22880", name="Synthetic Supply",
                         code="SYNFX", apply=False)
    version = G.current_version(stage.guided_estimate)
    version.pricing_method = method
    version.target_gross_margin = D("0.20")
    db.session.commit()
    path = f"/projects/{project.id}/scope-delivery/lines/{line.id}/suggested-cost/"
    values = dict(version_id=version.id, estimate_id=version.estimate_id, kind="labour",
                  includes_profit="yes", quote_id=quote.id)
    for raw in ["", "nan", "0", "-3", "99999", "20.001", "22880"]:
        d.post(path+"apply", data=dict(values, payable=raw))
        assert not line.pricing_treatment
    d.post(path+"apply", data=dict(values, payable="20,880.00"))
    db.session.expire_all()
    assert quote.amount == D("22880") and line.extended_cost == D("20880")
    assert line.sell_price == D("22880")
    e = economics(version)
    assert e["included_profit"] == e["gross_profit"] == D("2000")
    assert e["true_gross_margin_percent"] == D("8.74")
    assert e["selling_price"] == D("22880")
    assert "Profit included" in d.get(f"/projects/{project.id}/guided/stages/{stage.id}")
    report = IFS.build_data(version)
    assert IFS.totals(report)["profit"] == D("2000")
    assert IFS.render_pdf(report).startswith(b"%PDF")
    from tests.test_internal_financial_summary import _pdf_text
    pdf = " ".join(_pdf_text(IFS.render_pdf(report)))
    assert "$2,000.00" in pdf and "profit already included" in pdf.lower() and "on all costs" not in pdf
    assert "$2,000.00 gross profit" in d.get(f"/projects/{project.id}/guided/review-profit/{version.id}")
    approve_all_costing(version, actor="Synthetic contractor")
    snap = apply_resolved_pricing_to_version(version, actor="Synthetic contractor")
    assert snap.pre_tax_selling_price == D("22880")
    assert snap.direct_cost_basis == D("20880")
    refresh_version_from_snapshot(version)
    assert line.sell_price == D("22880") and version.subtotal == D("22880")
    from app.services.package_scenario import scenario_rows
    scenario = scenario_rows(version)
    assert scenario["revenue"] == D("22880") and scenario["profit"] == D("2000")


@pytest.mark.parametrize("method", ["TRUE_GROSS_MARGIN", "LABOUR_AT_RATE_MATERIAL_MARGIN"])
def test_mixed_and_undo(env, method):
    from app.services.estimates import clone_current_version
    from app.services.suggested_cost import revert_labour_suggestion, apply_labour_suggestion
    from app.services.package_scenario import scenario_rows
    from app.services.work_packages import participating_lines
    _, d, owner = env
    if method == "LABOUR_AT_RATE_MATERIAL_MARGIN":
        from tests.test_internal_financial_summary import _brayman_pricing
        _brayman_pricing()
    project = _build_new_home(d)
    stage = d.stage(project, "roofing")
    line, quote = _quote(d, project, stage, reference="SYN", amount="1200", name="Synthetic Supply",
                         code="SYNFX", apply=False)
    version = G.current_version(stage.guided_estimate)
    version.pricing_method = method
    version.target_gross_margin = D("0.20")
    version.pricing_rules_json = '{"subcontract_markup":"0.30"}'
    db.session.commit()
    other = d.stage(project, "windows_doors")
    d.action(project, other, "add_cost", {"kind":"material","description":"Test window","quantity":"1",
                                         "unit":"unit","unit_cost":"800"})
    d.action(project, other, "routing")
    apply_labour_suggestion(line.id, actor="Synthetic operator", version=version, includes_profit=True,
                            payable="1000", quote_id=quote.id)
    assert economics(version)["selling_price"] == D("2200")
    assert scenario_rows(version)["profit"] == D("400")
    assert IFS.totals(IFS.build_data(version))["profit"] == D("400")
    approve_all_costing(version, actor="Synthetic operator")
    snap = apply_resolved_pricing_to_version(version, actor="Synthetic operator")
    db.session.commit()
    assert snap.pre_tax_selling_price == D("2200") and line.sell_price == D("1200")
    assert snap.customer_total == D("2486.00")
    cloned = clone_current_version(version.estimate)
    copied = next(l for l in participating_lines(cloned) if l.code == line.code)
    assert copied.pricing_treatment == "RECONFIRM_QUOTE" and copied.unit_cost == D("1000")
    from app.services.estimate_costing import evaluate_costing
    assert "RECONFIRM_EMBEDDED_QUOTE" in evaluate_costing(cloned)["block_codes"]
    assert line.sell_price == D("1200")
    revert_labour_suggestion(line.id, actor="Synthetic operator", version=version)
    assert line.unit_cost == 0 and not line.pricing_treatment


def test_zero_target_review_and_approval(env):
    from tests.test_guided_tasks import _project, _template, _approve_form, ORG
    from app.services.suggested_cost import apply_labour_suggestion
    from app.models import Proposal

    _, d, owner = env
    _make_owner(owner)
    _template()
    project = _project(d)
    base = f"/projects/{project.id}/guided"
    d.post(base + "/scope", data={"action":"add_work", "work":["work_siding"]})
    guided = G.get_guided(ORG, project.id)
    stage = guided.top_stages[0]
    G.change_responsibility(guided, stage, "SUBCONTRACTED", actor="Synthetic operator")
    line, quote = _quote(d, project, stage, reference="SYN-Z", amount="22880", name="Synthetic Supply",
                         code="SYNZ", apply=False)
    version = G.current_version(guided)
    version.target_gross_margin = D("0")
    version.pricing_method = "TRUE_GROSS_MARGIN"
    apply_labour_suggestion(line.id, actor="Synthetic operator", version=version, includes_profit=True,
                            payable="20880", quote_id=quote.id)
    d.action(project, stage, "routing")
    d.action(project, stage, "complete_next")
    review = d.get(base + "/pricing")
    values = _approve_form(review)
    assert "at 0.00% margin" not in review and "Approval locks" not in review
    assert "Profit already included in quotes" in review
    assert "Difference as % of selling price" in review
    assert "Price above basis (%)" not in review
    sub = review.split('data-profit-row="sub"')[1].split("</tr>")[0]
    assert all(v in sub for v in ["$22,880.00", "$20,880.00", "$2,000.00", "8.74%"])
    assert D(values["expected_total"]) == D("25854.40")
    d.post(base + "/approve", data=values)
    db.session.expire_all()
    assert version.is_locked and version.total == D("25854.40")
    assert IFS.totals(IFS.data_for(version))["profit"] == D("2000")
    assert Proposal.query.filter_by(estimate_version_id=version.id).one().total == version.total


def test_subcontract_only_margin_preview_matches_approval_without_a_crew(env):
    from app.services.package_scenario import scenario_rows

    app, driver, owner = env
    _make_owner(owner)
    project = _build_new_home(driver)
    stage = driver.stage(project, "roofing")
    _quote(driver, project, stage, reference="MARGIN-1", amount="10000",
           name="Synthetic Supply", code="SYNM", apply=True)
    version = G.current_version(stage.guided_estimate)
    version.pricing_method = "TRUE_GROSS_MARGIN"
    version.target_gross_margin = D("0.20")
    db.session.commit()
    preview = scenario_rows(version)
    assert preview["revenue"] == economics(version)["selling_price"] == D("12500")
    assert preview["cost"] == D("10000")
    assert preview["profit"] == D("2500")
